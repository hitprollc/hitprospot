"""Rapports comptables : recettes, commissions, rabais, dépenses et bénéfice ; exports Excel et PDF ;
relevé de compte des revendeurs.

Les périodes sont des dates locales (Haïti) : du `start` inclus au `end` inclus.
"""
from __future__ import annotations

import io
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import (Expense, Payment, PaymentStatus, Plan, Reseller, ResellerTransaction, Router, Sale)
from .settings_store import get_setting

TZ = ZoneInfo("America/Port-au-Prince")
CATEGORIES = ["starlink", "electricite", "materiel", "salaire", "loyer", "transport", "autre"]
D0 = Decimal("0")
MAX_DETAIL_ROWS = 50_000


def bounds(start: date, end: date) -> tuple[datetime, datetime]:
    """Dates locales → instants UTC [début, fin[ (UTC : comparaison correcte aussi sous SQLite)."""
    return (datetime.combine(start, time.min, TZ).astimezone(UTC),
            datetime.combine(end + timedelta(days=1), time.min, TZ).astimezone(UTC))


def _f(v) -> float:
    return float(v or 0)


def _sales_q(start: date, end: date, router_id: int | None, reseller_id: int | None = None):
    a, b = bounds(start, end)
    q = select(Sale).where(Sale.created_at >= a, Sale.created_at < b)
    if router_id:
        q = q.where(Sale.router_id == router_id)
    if reseller_id:
        q = q.where(Sale.reseller_id == reseller_id)
    return q


def _group(db: Session, base, key, names: dict | None = None) -> list[dict]:
    sub = base.subquery()
    col = getattr(sub.c, key)
    rows = db.execute(select(col, func.count(), func.coalesce(func.sum(sub.c.amount_htg), 0),
                             func.coalesce(func.sum(sub.c.amount_usd), 0), func.coalesce(func.sum(sub.c.commission_htg), 0))
                      .group_by(col)).all()
    out = [{"key": k, "name": (names or {}).get(k, str(k) if k is not None else "—"), "count": n, "htg": _f(h), "usd": _f(u),
            "commission_htg": _f(c)} for k, n, h, u, c in rows]
    return sorted(out, key=lambda r: (-r["htg"], -r["usd"]))


def report(db: Session, start: date, end: date, router_id: int | None = None) -> dict:
    base = _sales_q(start, end, router_id)
    sub = base.subquery()
    n, htg, usd, comm = db.execute(select(func.count(), func.coalesce(func.sum(sub.c.amount_htg), 0),
                                          func.coalesce(func.sum(sub.c.amount_usd), 0),
                                          func.coalesce(func.sum(sub.c.commission_htg), 0))).one()
    plans = {p.id: p.name for p in db.execute(select(Plan)).scalars()}
    routers = {r.id: r.name for r in db.execute(select(Router)).scalars()}
    resellers = {r.id: r.name for r in db.execute(select(Reseller)).scalars()}
    resellers[None] = "Direct"

    # rabais des codes promo (paiements confirmés dans la période)
    a, b = bounds(start, end)
    pq = select(Payment.currency, func.coalesce(func.sum(Payment.discount), 0)).where(
        Payment.status == PaymentStatus.paid, Payment.completed_at >= a, Payment.completed_at < b, Payment.discount > 0)
    if router_id:
        pq = pq.where(Payment.router_id == router_id)
    disc = {c: _f(v) for c, v in db.execute(pq.group_by(Payment.currency)).all()}

    eq = select(Expense).where(Expense.spent_on >= start, Expense.spent_on <= end)
    if router_id:
        eq = eq.where(Expense.router_id == router_id)
    expenses = db.execute(eq.order_by(Expense.spent_on, Expense.id)).scalars().all()
    by_cat: dict[str, dict] = defaultdict(lambda: {"htg": 0.0, "usd": 0.0, "count": 0})
    for e in expenses:
        c = by_cat[e.category]
        c["htg"] += _f(e.amount_htg)
        c["usd"] += _f(e.amount_usd)
        c["count"] += 1
    exp_htg = sum(c["htg"] for c in by_cat.values())
    exp_usd = sum(c["usd"] for c in by_cat.values())

    # recettes par jour (date locale)
    daily: dict[str, dict] = {}
    d = start
    while d <= end and len(daily) < 400:
        daily[d.isoformat()] = {"date": d.isoformat(), "count": 0, "htg": 0.0, "usd": 0.0}
        d += timedelta(days=1)
    for created, h, u in db.execute(select(sub.c.created_at, sub.c.amount_htg, sub.c.amount_usd)).all():
        created = created if created.tzinfo else created.replace(tzinfo=ZoneInfo("UTC"))
        k = created.astimezone(TZ).date().isoformat()
        if k in daily:
            daily[k]["count"] += 1
            daily[k]["htg"] += _f(h)
            daily[k]["usd"] += _f(u)

    rate = float(get_setting(db, "currency").get("usd_to_htg") or 0)
    net_htg = _f(htg) - _f(comm) - exp_htg
    net_usd = _f(usd) - exp_usd
    return {
        "start": start.isoformat(), "end": end.isoformat(), "router_id": router_id,
        "router": routers.get(router_id) if router_id else None,
        "usd_to_htg": rate,
        "sales": {"count": n, "htg": _f(htg), "usd": _f(usd)},
        "commissions_htg": _f(comm),
        "discounts": {"htg": disc.get("HTG", 0.0), "usd": disc.get("USD", 0.0)},
        "expenses": {"htg": exp_htg, "usd": exp_usd,
                     "by_category": [{"category": k, **v} for k, v in sorted(by_cat.items(), key=lambda kv: -kv[1]["htg"] - kv[1]["usd"] * rate)]},
        "net": {"htg": net_htg, "usd": net_usd, "total_htg": net_htg + net_usd * rate},
        "by_channel": _group(db, base, "channel"),
        "by_plan": _group(db, base, "plan_id", plans),
        "by_router": _group(db, base, "router_id", routers),
        "by_reseller": _group(db, base, "reseller_id", resellers),
        "daily": list(daily.values()),
        "expense_items": [{"id": e.id, "date": e.spent_on.isoformat(), "category": e.category, "description": e.description,
                           "htg": _f(e.amount_htg), "usd": _f(e.amount_usd), "router": routers.get(e.router_id, "")}
                          for e in expenses],
    }


# --- Relevé revendeur -----------------------------------------------------------------------
def statement(db: Session, reseller: Reseller, start: date, end: date) -> dict:
    a, b = bounds(start, end)
    before = db.execute(select(ResellerTransaction).where(ResellerTransaction.reseller_id == reseller.id,
                                                          ResellerTransaction.created_at < a)
                        .order_by(ResellerTransaction.id.desc()).limit(1)).scalar_one_or_none()
    txs = db.execute(select(ResellerTransaction).where(ResellerTransaction.reseller_id == reseller.id,
                                                       ResellerTransaction.created_at >= a, ResellerTransaction.created_at < b)
                     .order_by(ResellerTransaction.id)).scalars().all()
    by_kind: dict[str, dict] = defaultdict(lambda: {"count": 0, "amount_htg": 0.0, "commission_htg": 0.0})
    for t in txs:
        k = by_kind[t.kind]
        k["count"] += 1
        k["amount_htg"] += _f(t.amount_htg)
        k["commission_htg"] += _f(t.commission_htg)
    s = db.execute(select(func.count(), func.coalesce(func.sum(Sale.amount_htg), 0), func.coalesce(func.sum(Sale.commission_htg), 0))
                   .where(Sale.reseller_id == reseller.id, Sale.created_at >= a, Sale.created_at < b)).one()
    opening = {"wallet_htg": _f(before.wallet_after) if before else 0.0, "balance_htg": _f(before.balance_after) if before else 0.0}
    closing = {"wallet_htg": _f(txs[-1].wallet_after), "balance_htg": _f(txs[-1].balance_after)} if txs else dict(opening)
    return {
        "reseller": {"id": reseller.id, "name": reseller.name, "phone": reseller.phone, "zone": reseller.zone,
                     "billing_mode": reseller.billing_mode},
        "start": start.isoformat(), "end": end.isoformat(),
        "opening": opening, "closing": closing,
        "sales": {"count": s[0], "htg": _f(s[1]), "commission_htg": _f(s[2])},
        "by_kind": [{"kind": k, **v} for k, v in by_kind.items()],
        "transactions": [{"date": t.created_at.astimezone(TZ).strftime("%Y-%m-%d %H:%M") if t.created_at.tzinfo
                          else t.created_at.strftime("%Y-%m-%d %H:%M"), "kind": t.kind, "account": t.account,
                          "amount_htg": _f(t.amount_htg), "commission_htg": _f(t.commission_htg),
                          "wallet_after": _f(t.wallet_after), "balance_after": _f(t.balance_after), "note": t.note}
                         for t in txs],
    }


# --- Exports --------------------------------------------------------------------------------
LABELS = {
    "fr": {"title": "Rapport comptable", "period": "Période", "sales": "Ventes", "revenue": "Recettes",
           "commissions": "Commissions revendeurs", "discounts": "Rabais codes promo", "expenses": "Dépenses",
           "net": "Bénéfice", "net_total": "Bénéfice total (équivalent HTG)", "rate": "Taux USD→HTG",
           "by_day": "Par jour", "by_plan": "Par forfait", "by_router": "Par routeur", "by_reseller": "Par revendeur",
           "by_channel": "Par canal", "date": "Date", "name": "Nom", "count": "Nombre", "category": "Catégorie",
           "description": "Description", "router": "Routeur", "detail": "Détail des ventes", "statement": "Relevé de compte",
           "opening": "Solde d'ouverture", "closing": "Solde de clôture", "wallet": "Portefeuille", "balance": "Dû",
           "kind": "Opération", "amount": "Montant", "commission": "Commission", "note": "Note", "plan": "Forfait",
           "code": "Code", "summary": "Résumé"},
    "ht": {"title": "Rapò kontab", "period": "Peryòd", "sales": "Lavant", "revenue": "Lajan ki antre",
           "commissions": "Komisyon revandè", "discounts": "Rabè kòd pwomo", "expenses": "Depans",
           "net": "Benefis", "net_total": "Benefis total (an HTG)", "rate": "To USD→HTG",
           "by_day": "Pa jou", "by_plan": "Pa fòfè", "by_router": "Pa routè", "by_reseller": "Pa revandè",
           "by_channel": "Pa kanal", "date": "Dat", "name": "Non", "count": "Kantite", "category": "Kategori",
           "description": "Deskripsyon", "router": "Routè", "detail": "Detay lavant yo", "statement": "Relve kont",
           "opening": "Balans kòmansman", "closing": "Balans fen", "wallet": "Bous", "balance": "Dèt",
           "kind": "Operasyon", "amount": "Montan", "commission": "Komisyon", "note": "Nòt", "plan": "Fòfè",
           "code": "Kòd", "summary": "Rezime"},
    "en": {"title": "Accounting report", "period": "Period", "sales": "Sales", "revenue": "Revenue",
           "commissions": "Reseller commissions", "discounts": "Promo code discounts", "expenses": "Expenses",
           "net": "Profit", "net_total": "Total profit (HTG equivalent)", "rate": "USD→HTG rate",
           "by_day": "By day", "by_plan": "By plan", "by_router": "By router", "by_reseller": "By reseller",
           "by_channel": "By channel", "date": "Date", "name": "Name", "count": "Count", "category": "Category",
           "description": "Description", "router": "Router", "detail": "Sales detail", "statement": "Account statement",
           "opening": "Opening balance", "closing": "Closing balance", "wallet": "Wallet", "balance": "Owed",
           "kind": "Operation", "amount": "Amount", "commission": "Commission", "note": "Note", "plan": "Plan",
           "code": "Code", "summary": "Summary"},
}


def _L(lang: str) -> dict:
    return LABELS.get(lang, LABELS["fr"])


def _summary_rows(r: dict, L: dict) -> list[list]:
    return [
        [L["period"], f"{r['start']} → {r['end']}", ""],
        *([[L["router"], r["router"], ""]] if r.get("router") else []),
        ["", "HTG", "USD"],
        [f"{L['sales']} ({r['sales']['count']})", r["sales"]["htg"], r["sales"]["usd"]],
        [L["commissions"], -r["commissions_htg"], 0.0],
        [L["expenses"], -r["expenses"]["htg"], -r["expenses"]["usd"]],
        [L["net"], r["net"]["htg"], r["net"]["usd"]],
        [L["discounts"], r["discounts"]["htg"], r["discounts"]["usd"]],
        [L["rate"], r["usd_to_htg"], ""],
        [L["net_total"], r["net"]["total_htg"], ""],
    ]


def to_xlsx(db: Session, r: dict, lang: str = "fr") -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    L = _L(lang)
    wb = Workbook()
    bold, head_fill = Font(bold=True), PatternFill("solid", fgColor="E0E7FF")

    def sheet(title: str, header: list[str], rows: list[list], first: bool = False):
        ws = wb.active if first else wb.create_sheet()
        ws.title = title[:31]
        ws.append([f"HitProSpot · {L['title']} · {r['start']} → {r['end']}"])
        ws["A1"].font = Font(bold=True, size=12)
        ws.append([])
        if header:
            ws.append(header)
            for c in ws[ws.max_row]:
                c.font, c.fill = bold, head_fill
        for row in rows:
            ws.append(row)
        for i in range(1, max(len(header), max((len(x) for x in rows), default=1)) + 1):
            ws.column_dimensions[get_column_letter(i)].width = 14 if i > 1 else 32
        for row in ws.iter_rows(min_row=3):
            for c in row:
                if isinstance(c.value, float):
                    c.number_format = "#,##0.00"
        return ws

    sheet(L["summary"], [], _summary_rows(r, L), first=True)
    sheet(L["by_day"], [L["date"], L["count"], "HTG", "USD"], [[d["date"], d["count"], d["htg"], d["usd"]] for d in r["daily"]])
    for key, title in (("by_plan", L["by_plan"]), ("by_router", L["by_router"]), ("by_reseller", L["by_reseller"]),
                       ("by_channel", L["by_channel"])):
        sheet(title, [L["name"], L["count"], "HTG", "USD", L["commission"]],
              [[g["name"], g["count"], g["htg"], g["usd"], g["commission_htg"]] for g in r[key]])
    sheet(L["expenses"], [L["date"], L["category"], L["description"], L["router"], "HTG", "USD"],
          [[e["date"], e["category"], e["description"], e["router"], e["htg"], e["usd"]] for e in r["expense_items"]])
    # détail des ventes
    plans = {p.id: p.name for p in db.execute(select(Plan)).scalars()}
    routers = {x.id: x.name for x in db.execute(select(Router)).scalars()}
    resellers = {x.id: x.name for x in db.execute(select(Reseller)).scalars()}
    rows = []
    q = _sales_q(date.fromisoformat(r["start"]), date.fromisoformat(r["end"]), r.get("router_id"))
    for s in db.execute(q.order_by(Sale.id).limit(MAX_DETAIL_ROWS)).scalars():
        ts = s.created_at if s.created_at.tzinfo else s.created_at.replace(tzinfo=ZoneInfo("UTC"))
        rows.append([ts.astimezone(TZ).strftime("%Y-%m-%d %H:%M"), s.voucher.code if s.voucher else "",
                     plans.get(s.plan_id, ""), routers.get(s.router_id, ""), resellers.get(s.reseller_id, ""), s.channel,
                     _f(s.amount_htg), _f(s.amount_usd), _f(s.commission_htg)])
    sheet(L["detail"], [L["date"], L["code"], L["plan"], L["router"], L["by_reseller"], L["by_channel"], "HTG", "USD",
                        L["commission"]], rows)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _money(v: float, cur: str) -> str:
    return f"{v:,.2f} {cur}".replace(",", " ")


def _pdf_doc(title: str, company: str, period: str, blocks: list) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    ss = getSampleStyleSheet()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=15 * mm,
                            bottomMargin=15 * mm, title=title, author="HitProSpot")
    story = [Paragraph(f"<b>{company}</b> · {title}", ss["Title"]), Paragraph(period, ss["Normal"]), Spacer(1, 6 * mm)]
    for heading, header, rows, widths in blocks:
        if not rows:
            continue
        data = ([header] if header else []) + rows
        t = Table(data, colWidths=widths, repeatRows=1 if header else 0, hAlign="LEFT")
        style = [("FONTSIZE", (0, 0), (-1, -1), 8.5), ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
                 ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#e2e8f0")),
                 ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
        if header:
            style += [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e0e7ff")), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold")]
        t.setStyle(TableStyle(style))
        h = Paragraph(heading, ss["Heading3"])
        # titre jamais seul en bas de page (les longs tableaux se coupent normalement)
        story += [KeepTogether([h, t]) if len(data) <= 25 else h, *([] if len(data) <= 25 else [t]), Spacer(1, 5 * mm)]
    doc.build(story)
    return buf.getvalue()


def to_pdf(db: Session, r: dict, lang: str = "fr") -> bytes:
    from reportlab.lib.units import mm

    L = _L(lang)
    company = get_setting(db, "company").get("name") or "HitProSpot"
    summ = [[a, _money(b, "HTG") if isinstance(b, float) and a != L["rate"] else str(b),
             _money(c, "USD") if isinstance(c, float) else str(c)] for a, b, c in _summary_rows(r, L)[1:]]
    summ = [row for row in summ if row[0]]
    grp = lambda key: [[g["name"], str(g["count"]), _money(g["htg"], "HTG"), _money(g["usd"], "USD"),
                        _money(g["commission_htg"], "HTG")] for g in r[key]]
    gh = [L["name"], L["count"], "HTG", "USD", L["commission"]]
    gw = [60 * mm, 20 * mm, 32 * mm, 28 * mm, 32 * mm]
    blocks = [
        (L["summary"], ["", "HTG", "USD"], summ, [80 * mm, 45 * mm, 45 * mm]),
        (L["by_plan"], gh, grp("by_plan"), gw),
        (L["by_router"], gh, grp("by_router"), gw),
        (L["by_reseller"], gh, grp("by_reseller"), gw),
        (L["by_channel"], gh, grp("by_channel"), gw),
        (L["expenses"], [L["category"], L["count"], "HTG", "USD"],
         [[c["category"], str(c["count"]), _money(c["htg"], "HTG"), _money(c["usd"], "USD")] for c in r["expenses"]["by_category"]],
         [70 * mm, 20 * mm, 40 * mm, 40 * mm]),
        (L["by_day"], [L["date"], L["count"], "HTG", "USD"],
         [[d["date"], str(d["count"]), _money(d["htg"], "HTG"), _money(d["usd"], "USD")] for d in r["daily"] if d["count"]],
         [40 * mm, 20 * mm, 45 * mm, 45 * mm]),
    ]
    period = f"{L['period']} : {r['start']} → {r['end']}" + (f" · {L['router']} : {r['router']}" if r.get("router") else "")
    return _pdf_doc(L["title"], company, period, blocks)


def statement_pdf(db: Session, st: dict, lang: str = "fr") -> bytes:
    from reportlab.lib.units import mm

    L = _L(lang)
    company = get_setting(db, "company").get("name") or "HitProSpot"
    rs = st["reseller"]
    summary = [
        [L["opening"], _money(st["opening"]["wallet_htg"], "HTG"), _money(st["opening"]["balance_htg"], "HTG")],
        [L["closing"], _money(st["closing"]["wallet_htg"], "HTG"), _money(st["closing"]["balance_htg"], "HTG")],
        [f"{L['sales']} ({st['sales']['count']})", _money(st["sales"]["htg"], "HTG"), ""],
        [L["commission"], _money(st["sales"]["commission_htg"], "HTG"), ""],
    ]
    tx = [[t["date"], t["kind"], _money(t["amount_htg"], ""), _money(t["commission_htg"], ""),
           _money(t["wallet_after"], ""), _money(t["balance_after"], ""), (t["note"] or "")[:40]] for t in st["transactions"]]
    blocks = [
        (L["summary"], ["", L["wallet"], L["balance"]], summary, [70 * mm, 45 * mm, 45 * mm]),
        (L["kind"], [L["kind"], L["count"], L["amount"], L["commission"]],
         [[k["kind"], str(k["count"]), _money(k["amount_htg"], "HTG"), _money(k["commission_htg"], "HTG")] for k in st["by_kind"]],
         [50 * mm, 20 * mm, 45 * mm, 45 * mm]),
        (L["detail"], [L["date"], L["kind"], L["amount"], L["commission"], L["wallet"], L["balance"], L["note"]], tx,
         [27 * mm, 20 * mm, 22 * mm, 20 * mm, 22 * mm, 22 * mm, 47 * mm]),
    ]
    period = f"{rs['name']}{' · ' + rs['zone'] if rs['zone'] else ''}{' · ' + rs['phone'] if rs['phone'] else ''} — " \
             f"{L['period']} : {st['start']} → {st['end']}"
    return _pdf_doc(L["statement"], company, period, blocks)
