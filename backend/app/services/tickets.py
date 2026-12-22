"""Tickets Wi-Fi imprimables : PDF A4 (planche) et rouleau thermique 58 / 80 mm.

Le QR code d'un ticket ouvre la page de connexion du hotspot avec le code et le mot de passe
déjà remplis (connexion en un scan, une fois le téléphone relié au Wi-Fi). Il est dessiné en
vectoriel (net sur les imprimantes thermiques). Le logo est stocké en base (aucune URL distante
n'est téléchargée par le serveur).
"""
from __future__ import annotations

import base64
import binascii
import io
import re
from dataclasses import dataclass
from decimal import Decimal

from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfgen.canvas import Canvas
from sqlalchemy.orm import Session

from ..models import Plan, Router, Setting, Voucher
from .portal import human_bytes, human_duration, human_rate, login_url

LOGO_KEY = "ticket_logo"
MAX_LOGO_BYTES = 300_000
FORMATS = ("a4", "58", "80")
INK = HexColor("#0f172a")
MUTED = HexColor("#64748b")
LINE = HexColor("#cbd5e1")


@dataclass
class TicketStyle:
    title: str
    footer: str
    instructions: str
    show_qr: bool = True
    show_price: bool = True
    show_duration: bool = True
    show_speed: bool = True
    a4_columns: int = 4
    logo: bytes | None = None


def validate_logo(data_url: str) -> bytes:
    """Accepte uniquement une image PNG ou JPEG en data URL, de taille raisonnable."""
    m = re.fullmatch(r"data:image/(png|jpeg);base64,([A-Za-z0-9+/=\s]+)", data_url or "")
    if not m:
        raise ValueError("Logo : image PNG ou JPEG attendue")
    try:
        raw = base64.b64decode(m.group(2), validate=False)
    except (binascii.Error, ValueError) as e:
        raise ValueError("Logo illisible") from e
    if len(raw) > MAX_LOGO_BYTES:
        raise ValueError("Logo trop lourd (300 Ko maximum)")
    from PIL import Image

    try:
        with Image.open(io.BytesIO(raw)) as im:
            im.verify()
            if im.format not in ("PNG", "JPEG"):
                raise ValueError("Logo : image PNG ou JPEG attendue")
    except ValueError:
        raise
    except Exception as e:
        raise ValueError("Logo illisible") from e
    return raw


def get_logo(db: Session) -> bytes | None:
    row = db.get(Setting, LOGO_KEY)
    if not row or not row.value or not row.value.get("data"):
        return None
    try:
        return base64.b64decode(row.value["data"])
    except (binascii.Error, ValueError):
        return None


def set_logo(db: Session, data_url: str | None) -> None:
    row = db.get(Setting, LOGO_KEY)
    value = {"data": base64.b64encode(validate_logo(data_url)).decode(), "mime": data_url.split(";")[0][5:]} if data_url else {}
    if row is None:
        db.add(Setting(key=LOGO_KEY, value=value))
    else:
        row.value = value


def style_from_settings(db: Session, lang: str) -> TicketStyle:
    from .settings_store import get_setting

    t = get_setting(db, "tickets")
    company, portal, voucher = get_setting(db, "company"), get_setting(db, "portal"), get_setting(db, "voucher")
    footer = voucher.get("ticket_footer", "")
    if company.get("phone"):
        footer = f"{footer} · {company['phone']}" if footer else company["phone"]
    instr = t.get("instructions", {})
    return TicketStyle(
        title=t.get("title") or portal.get("title") or company.get("name", "Wi-Fi"),
        footer=footer,
        instructions=instr.get(lang) or instr.get("fr", ""),
        show_qr=bool(t.get("show_qr", True)),
        show_price=bool(t.get("show_price", True)),
        show_duration=bool(t.get("show_duration", True)),
        show_speed=bool(t.get("show_speed", True)),
        a4_columns=min(5, max(2, int(t.get("a4_columns", 4)))),
        logo=get_logo(db),
    )


def _price(v: Voucher, currency: str) -> str:
    if currency == "USD":
        return f"${Decimal(v.price_usd):,.2f}"
    return f"{Decimal(v.price_htg):,.0f} HTG".replace(",", " ")


def _details(p: Plan | None, st: TicketStyle) -> str:
    if not p:
        return ""
    parts = []
    if st.show_duration:
        parts.append(human_duration(p.validity_seconds))
        if p.data_limit_bytes:
            parts.append(human_bytes(p.data_limit_bytes))
    if st.show_speed and p.rate_down:
        parts.append(human_rate(p.rate_down))
    return " · ".join(x for x in parts if x)


def _qr(c: Canvas, data: str, x: float, y: float, size: float) -> None:
    w = QrCodeWidget(data, barLevel="M")
    x0, y0, x1, y1 = w.getBounds()
    d = Drawing(size, size, transform=[size / (x1 - x0), 0, 0, size / (y1 - y0), 0, 0])
    d.add(w)
    renderPDF.draw(d, c, x, y)


def _logo(c: Canvas, st: TicketStyle, x: float, y: float, max_w: float, max_h: float, center: bool = False) -> float:
    """Dessine le logo (bas à gauche en x, y). Retourne la largeur utilisée."""
    if not st.logo:
        return 0
    img = ImageReader(io.BytesIO(st.logo))
    iw, ih = img.getSize()
    scale = min(max_w / iw, max_h / ih)
    w, h = iw * scale, ih * scale
    c.drawImage(img, x + ((max_w - w) / 2 if center else 0), y, w, h, mask="auto")
    return w


def _fit(c: Canvas, text: str, font: str, size: float, max_w: float) -> float:
    """Réduit la taille de police pour que le texte tienne sur la largeur."""
    while size > 5 and c.stringWidth(text, font, size) > max_w:
        size -= 0.5
    return size


def _a4(c: Canvas, items: list[tuple[Voucher, Plan | None, Router | None]], st: TicketStyle, currency: str) -> None:
    pw, ph = A4
    margin, gap = 8 * mm, 3 * mm
    cols = st.a4_columns
    tw = (pw - 2 * margin - (cols - 1) * gap) / cols
    th = 40 * mm if st.instructions else 34 * mm
    rows = int((ph - 2 * margin + gap) // (th + gap))
    per_page = rows * cols
    for i, (v, p, r) in enumerate(items):
        if i and i % per_page == 0:
            c.showPage()
        k = i % per_page
        x = margin + (k % cols) * (tw + gap)
        y = ph - margin - (k // cols + 1) * th - (k // cols) * gap
        color = HexColor(p.color) if p and re.fullmatch(r"#[0-9a-fA-F]{6}", p.color or "") else HexColor("#4f46e5")
        c.setStrokeColor(LINE)
        c.setDash(2, 2)
        c.roundRect(x, y, tw, th, 3 * mm)
        c.setDash()
        c.setFillColor(color)
        c.roundRect(x, y + th - 2 * mm, tw, 2 * mm, 1 * mm, stroke=0, fill=1)
        pad = 2.5 * mm
        top = y + th - 2 * mm - pad
        lw = _logo(c, st, x + pad, top - 5 * mm, 12 * mm, 5 * mm)
        c.setFillColor(MUTED)
        c.setFont("Helvetica-Bold", 6.5)
        c.drawString(x + pad + (lw + 1.5 * mm if lw else 0), top - 3.5 * mm, st.title[:40].upper())
        if p:
            c.drawRightString(x + tw - pad, top - 3.5 * mm, p.name[:24])
        body_top = top - 7 * mm
        qx = x + pad
        qs = 17 * mm if st.show_qr else 0
        if st.show_qr and r:
            _qr(c, login_url(r, v.code, v.password), qx, body_top - qs, qs)
        tx = qx + (qs + 2.5 * mm if qs else 0)
        avail = x + tw - pad - tx
        c.setFillColor(INK)
        size = _fit(c, v.code, "Courier-Bold", 15, avail)
        c.setFont("Courier-Bold", size)
        c.drawString(tx, body_top - 5 * mm, v.code)
        line = body_top - 8.5 * mm
        if v.password != v.code:
            c.setFont("Courier", 7.5)
            c.drawString(tx, line, f"Mdp / Modpas : {v.password}")
            line -= 3.5 * mm
        c.setFillColor(MUTED)
        c.setFont("Helvetica", 6.5)
        c.drawString(tx, line, _details(p, st)[:60])
        if st.show_price:
            c.setFillColor(INK)
            c.setFont("Helvetica-Bold", 10)
            c.drawString(tx, line - 4.5 * mm, _price(v, currency))
        c.setFillColor(MUTED)
        if st.instructions:
            c.setFont("Helvetica", 5.5)
            for j, ln in enumerate(simpleSplit(st.instructions, "Helvetica", 5.5, tw - 2 * pad)[:2]):
                c.drawString(x + pad, y + 5.5 * mm - j * 2.4 * mm, ln)
        c.setFont("Helvetica", 5.5)
        c.drawCentredString(x + tw / 2, y + 1.3 * mm, st.footer[:70])


def _thermal(c: Canvas, items, st: TicketStyle, currency: str, width_mm: int) -> None:
    """Un ticket par page, hauteur ajustée au contenu (coupe automatique sur la plupart des imprimantes)."""
    pw = width_mm * mm
    pad = (5 if width_mm == 58 else 4) * mm
    inner = pw - 2 * pad
    qs = (30 if width_mm == 58 else 40) * mm
    for v, p, r in items:
        instr = simpleSplit(st.instructions, "Helvetica", 7.5, inner) if st.instructions else []
        blocks = [
            12 * mm if st.logo else 0, 6 * mm, 5 * mm,  # logo, titre, forfait
            11 * mm, 5 * mm if v.password != v.code else 0,  # code, mot de passe
            qs + 3 * mm if st.show_qr and r else 0,
            5 * mm, 7 * mm if st.show_price else 0,
            len(instr) * 3.4 * mm + (2 * mm if instr else 0), 6 * mm, 4 * mm,
        ]
        ph = sum(blocks) + 2 * pad
        c.setPageSize((pw, ph))
        c.setFillColor(white)
        c.rect(0, 0, pw, ph, stroke=0, fill=1)
        y = ph - pad
        if st.logo:
            _logo(c, st, pad, y - 10 * mm, inner, 10 * mm, center=True)
            y -= 12 * mm
        c.setFillColor(INK)
        c.setFont("Helvetica-Bold", _fit(c, st.title, "Helvetica-Bold", 11, inner))
        c.drawCentredString(pw / 2, y - 4.5 * mm, st.title)
        y -= 6 * mm
        if p:
            c.setFont("Helvetica", 9)
            c.drawCentredString(pw / 2, y - 4 * mm, p.name)
        y -= 5 * mm
        size = _fit(c, v.code, "Courier-Bold", 24 if width_mm == 80 else 20, inner)
        c.setFont("Courier-Bold", size)
        c.drawCentredString(pw / 2, y - 8 * mm, v.code)
        y -= 11 * mm
        if v.password != v.code:
            c.setFont("Courier", 10)
            c.drawCentredString(pw / 2, y - 4 * mm, f"Mdp / Modpas : {v.password}")
            y -= 5 * mm
        if st.show_qr and r:
            _qr(c, login_url(r, v.code, v.password), (pw - qs) / 2, y - qs - 1 * mm, qs)
            y -= qs + 3 * mm
        c.setFont("Helvetica", 8)
        c.drawCentredString(pw / 2, y - 4 * mm, _details(p, st))
        y -= 5 * mm
        if st.show_price:
            c.setFont("Helvetica-Bold", 14)
            c.drawCentredString(pw / 2, y - 5.5 * mm, _price(v, currency))
            y -= 7 * mm
        if instr:
            y -= 1 * mm
            c.setFont("Helvetica", 7.5)
            for ln in instr:
                c.drawString(pad, y - 3 * mm, ln)
                y -= 3.4 * mm
            y -= 1 * mm
        c.setFont("Helvetica", 7)
        c.setFillColor(MUTED)
        c.drawCentredString(pw / 2, y - 4 * mm, st.footer)
        y -= 6 * mm
        c.setStrokeColor(LINE)
        c.setDash(1, 2)
        c.line(0, pad / 2, pw, pad / 2)  # repère de coupe
        c.setDash()
        c.showPage()


def build_pdf(db: Session, vouchers: list[Voucher], fmt: str, currency: str, lang: str) -> bytes:
    if fmt not in FORMATS:
        raise ValueError("Format inconnu")
    st = style_from_settings(db, lang)
    plans = {p.id: p for p in db.query(Plan).all()}
    routers = {r.id: r for r in db.query(Router).all()}
    items = [(v, plans.get(v.plan_id), routers.get(v.router_id)) for v in vouchers]
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=A4, pageCompression=1)
    c.setTitle(f"{st.title} - tickets")
    c.setAuthor("HitProSpot")
    if fmt == "a4":
        _a4(c, items, st, currency)
    else:
        _thermal(c, items, st, currency, int(fmt))
    if not items:
        c.setFont("Helvetica", 10)
        c.drawString(20 * mm, A4[1] - 20 * mm, "Aucun ticket")
    c.save()
    return buf.getvalue()
