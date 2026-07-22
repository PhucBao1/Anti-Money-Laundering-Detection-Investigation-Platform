import hashlib


def mask_pii(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:16]