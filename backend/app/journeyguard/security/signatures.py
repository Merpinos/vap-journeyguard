import hashlib
import hmac
import time


def sign_payload(body: bytes, secret: str, timestamp: int | None = None) -> tuple[str, str]:
    """Generate HMAC-SHA256 signature header and timestamp string for webhooks."""
    ts = str(timestamp if timestamp is not None else int(time.time()))
    signed_content = ts.encode("utf-8") + b"." + body
    sig = hmac.new(secret.encode("utf-8"), signed_content, hashlib.sha256).hexdigest()
    return sig, ts


def verify_hmac_signature(
    body: bytes,
    signature: str | None,
    timestamp: str | None,
    secret: str,
    tolerance_s: int = 300,
) -> bool:
    """Verify HMAC-SHA256 webhook signature with constant-time comparison and timestamp tolerance."""
    if not signature or not timestamp:
        return False
    try:
        ts_int = int(timestamp)
    except ValueError:
        return False
    if abs(int(time.time()) - ts_int) > tolerance_s:
        return False
    expected_sig, _ = sign_payload(body, secret, timestamp=ts_int)
    clean_sig = signature.removeprefix("sha256=")
    return hmac.compare_digest(clean_sig, expected_sig)
