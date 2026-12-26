"""Password hashing (scrypt) and HMAC-signed session tokens using Python stdlib only."""
import hashlib
import hmac
import secrets
import time
import base64
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECRET_FILE = ROOT / "data" / ".session_secret"
SESSION_COOKIE = "carepath_session"
SESSION_TTL = 60 * 60 * 24 * 7  # 7 days


def _secret() -> bytes:
    SECRET_FILE.parent.mkdir(parents=True, exist_ok=True)
    if SECRET_FILE.exists():
        val = SECRET_FILE.read_text(encoding="utf-8").strip()
        if len(val) >= 32:
            return val.encode("utf-8")
    tok = secrets.token_hex(32)
    SECRET_FILE.write_text(tok, encoding="utf-8")
    return tok.encode("utf-8")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return f"{salt.hex()}:{dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt_hex, dk_hex = stored.split(":", 1)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(dk_hex)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def create_token(user_id: int, username: str, role: str) -> str:
    payload = {"uid": user_id, "u": username, "r": role, "exp": int(time.time()) + SESSION_TTL}
    raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).rstrip(b"=")
    sig = hmac.new(_secret(), raw, hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(sig).rstrip(b"=")
    return f"{raw.decode()}.{sig_b64.decode()}"


def parse_token(token: str | None) -> dict | None:
    if not token or "." not in token:
        return None
    try:
        raw_s, sig_s = token.split(".", 1)
        raw = raw_s.encode("ascii")
        expected = base64.urlsafe_b64encode(hmac.new(_secret(), raw, hashlib.sha256).digest()).rstrip(b"=").decode()
        if not hmac.compare_digest(sig_s, expected):
            return None
        padded = raw_s + "=" * (-len(raw_s) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
        if payload.get("exp", 0) < int(time.time()):
            return None
        return payload
    except Exception:
        return None
