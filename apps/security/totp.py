"""
Time-based one-time passwords (RFC 6238, 30-second steps, 6 digits, SHA-1),
compatible with Google Authenticator, Microsoft Authenticator, Authy, etc.
Standard library only; the secret is encrypted at rest with a key derived from
SECRET_KEY.
"""
import base64
import hashlib
import hmac
import io
import secrets
import struct
import time
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.utils import timezone

STEP, DIGITS, WINDOW = 30, 6, 1


def _fernet():
    from cryptography.fernet import Fernet
    key = base64.urlsafe_b64encode(hashlib.sha256(("kp-totp:" + settings.SECRET_KEY).encode()).digest())
    return Fernet(key)


def new_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def encrypt(secret):
    return _fernet().encrypt(secret.encode()).decode()


def decrypt(token):
    return _fernet().decrypt(token.encode()).decode()


def _code(secret, step):
    key = base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    off = digest[-1] & 0x0F
    n = (struct.unpack(">I", digest[off:off + 4])[0] & 0x7FFFFFFF) % (10 ** DIGITS)
    return str(n).zfill(DIGITS)


def now_step(t=None):
    return int((t if t is not None else time.time()) // STEP)


def match(secret, code, last_step=0, t=None):
    """Return the matching time-step, or None. Steps at or before last_step are refused (no replay)."""
    code = "".join(ch for ch in str(code) if ch.isdigit())
    if len(code) != DIGITS:
        return None
    s = now_step(t)
    for step in range(s - WINDOW, s + WINDOW + 1):
        if step > last_step and hmac.compare_digest(_code(secret, step), code):
            return step
    return None


def otpauth_uri(secret, username):
    issuer = "Kelhonic Power & Plumbing"
    return f"otpauth://totp/{quote(issuer)}:{quote(username)}?secret={secret}&issuer={quote(issuer)}&digits={DIGITS}&period={STEP}"


def qr_svg(text):
    from reportlab.graphics import renderSVG
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing
    w = QrCodeWidget(text)
    x1, y1, x2, y2 = w.getBounds()
    size = 220
    d = Drawing(size, size, transform=[size / (x2 - x1), 0, 0, size / (y2 - y1), 0, 0])
    d.add(w)
    out = io.StringIO()
    renderSVG.drawToFile(d, out)
    svg = out.getvalue()
    return svg[svg.find("<svg"):]


def new_recovery_codes(n=8):
    codes = ["-".join(secrets.token_hex(2).upper() for _ in range(2)) for _ in range(n)]
    return codes, [make_password(c.replace("-", "")) for c in codes]


def use_recovery_code(device, code):
    raw = "".join(ch for ch in code.upper() if ch.isalnum())
    for i, h in enumerate(device.recovery_hashes):
        if check_password(raw, h):
            device.recovery_hashes = device.recovery_hashes[:i] + device.recovery_hashes[i + 1:]
            device.save(update_fields=["recovery_hashes"])
            return True
    return False


def verify_device(device, code):
    """Check a 6-digit code or a recovery code for a confirmed device. Records the step used."""
    secret = decrypt(device.secret_encrypted)
    step = match(secret, code, device.last_step)
    if step is not None:
        device.last_step = step
        device.save(update_fields=["last_step"])
        return True
    if len(code.strip()) >= 8 and use_recovery_code(device, code):
        return True
    return False


def confirm(device, code):
    secret = decrypt(device.secret_encrypted)
    step = match(secret, code)
    if step is None:
        return None
    codes, hashes = new_recovery_codes()
    device.confirmed_at, device.last_step, device.recovery_hashes = timezone.now(), step, hashes
    device.save()
    return codes
