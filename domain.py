import secrets
import time
import uuid
from datetime import datetime, timezone


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid7() -> str:
    """UUIDv7 nativo cuando está disponible, con fallback para Python < 3.14."""
    if hasattr(uuid, "uuid7"):
        return str(uuid.uuid7())

    milliseconds = int(time.time() * 1000) & ((1 << 48) - 1)
    random_a = secrets.randbits(12)
    random_b = secrets.randbits(62)
    value = (
        (milliseconds << 80)
        | (0x7 << 76)
        | (random_a << 64)
        | (0b10 << 62)
        | random_b
    )
    return str(uuid.UUID(int=value))
