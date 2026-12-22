"""Double authentification TOTP (RFC 6238 : SHA-1, 6 chiffres, pas de 30 s).

Compatible Google Authenticator, Microsoft Authenticator, Aegis, 2FAS, 1Password…
Le secret est chiffré en base (Fernet) ; les codes de secours sont hachés (bcrypt).
"""
import base64
import hmac
import json
import secrets
import struct
import time
from hashlib import sha1
from urllib.parse import quote, urlencode

from ..models import User
from ..security import decrypt_secret, encrypt_secret, hash_password, verify_password

ISSUER = "HitProSpot"
STEP = 30
DIGITS = 6
WINDOW = 1  # tolère ±30 s de décalage d'horloge du téléphone
RECOVERY_COUNT = 10


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _key(secret: str) -> bytes:
    s = secret.upper().replace(" ", "")
    return base64.b32decode(s + "=" * (-len(s) % 8))


def code_at(secret: str, step: int) -> str:
    h = hmac.new(_key(secret), struct.pack(">Q", step), sha1).digest()
    o = h[-1] & 0x0F
    n = (struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % 10 ** DIGITS
    return str(n).zfill(DIGITS)


def match_step(secret: str, code: str, now: float | None = None) -> int | None:
    """Pas de temps correspondant au code, ou None."""
    code = "".join(c for c in (code or "") if c.isdigit())
    if len(code) != DIGITS or not secret:
        return None
    cur = int((time.time() if now is None else now) // STEP)
    for st in range(cur - WINDOW, cur + WINDOW + 1):
        if hmac.compare_digest(code_at(secret, st), code):
            return st
    return None


def uri(secret: str, account: str) -> str:
    q = urlencode({"secret": secret, "issuer": ISSUER, "algorithm": "SHA1", "digits": DIGITS, "period": STEP})
    return f"otpauth://totp/{quote(ISSUER)}:{quote(account)}?{q}"


def qr_svg(data: str) -> str:
    from reportlab.graphics import renderSVG
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing

    w = QrCodeWidget(data, barLevel="M")
    x0, y0, x1, y1 = w.getBounds()
    d = Drawing(220, 220, transform=[220 / (x1 - x0), 0, 0, 220 / (y1 - y0), -x0, -y0])
    d.add(w)
    svg = renderSVG.drawToString(d)
    return svg[svg.index("<svg"):]  # sans prologue XML : inséré tel quel dans la page


def secret_of(user: User) -> str:
    return decrypt_secret(user.totp_secret or "")


def start_setup(user: User) -> str:
    """Nouveau secret en attente (2FA pas encore active tant qu'un code n'est pas confirmé)."""
    s = new_secret()
    user.totp_secret, user.totp_enabled, user.totp_last_step = encrypt_secret(s), False, 0
    return s


def new_recovery_codes(user: User) -> list[str]:
    codes = [f"{secrets.randbelow(10 ** 5):05d}-{secrets.randbelow(10 ** 5):05d}" for _ in range(RECOVERY_COUNT)]
    user.totp_recovery = json.dumps([hash_password(c) for c in codes])
    return codes


def recovery_left(user: User) -> int:
    try:
        return len(json.loads(user.totp_recovery or "[]"))
    except ValueError:
        return 0


def verify(user: User, code: str, allow_recovery: bool = True) -> bool:
    """Vérifie un code TOTP (refuse la réutilisation d'un code déjà accepté) ou un code de secours (usage unique)."""
    st = match_step(secret_of(user), code)
    if st is not None:
        if st <= (user.totp_last_step or 0):
            return False  # rejeu
        user.totp_last_step = st
        return True
    raw = (code or "").strip()
    if not allow_recovery or len(raw.replace("-", "")) != 10:
        return False
    norm = raw.replace("-", "")
    norm = norm[:5] + "-" + norm[5:]
    try:
        hashes = json.loads(user.totp_recovery or "[]")
    except ValueError:
        return False
    for h in hashes:
        if verify_password(norm, h):
            hashes.remove(h)
            user.totp_recovery = json.dumps(hashes)
            return True
    return False


def disable(user: User) -> None:
    user.totp_secret, user.totp_enabled, user.totp_recovery, user.totp_last_step = "", False, "", 0
