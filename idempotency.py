import hashlib
import json
import re
from datetime import timedelta

from fastapi import Request
from fastapi.responses import JSONResponse, Response

from database import SessionLocal
from domain import utc_now
from models import IdempotencyRecord

_IDEMPOTENT_ROUTES = (
    (re.compile(r"^/api/v1/templates$"), 24),
    (re.compile(r"^/api/v1/documents$"), 24),
    (re.compile(r"^/api/v1/documents/[^/]+/submit-review$"), 1),
    (re.compile(r"^/api/v1/documents/[^/]+/review-report$"), 24),
    (re.compile(r"^/api/v1/documents/[^/]+/publish$"), 24),
    (re.compile(r"^/api/v1/documents/[^/]+/duplicate$"), 24),
    (re.compile(r"^/api/v1/documents/[^/]+/archive$"), 24),
)


def _retention_hours(method: str, path: str) -> int | None:
    if method != "POST":
        return None
    for pattern, hours in _IDEMPOTENT_ROUTES:
        if pattern.fullmatch(path):
            return hours
    return None


def _request_hash(body: bytes) -> str:
    try:
        value = json.loads(body or b"{}")
        canonical = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    except (json.JSONDecodeError, UnicodeDecodeError):
        canonical = body
    return hashlib.sha256(canonical).hexdigest()


async def idempotency_middleware(request: Request, call_next):
    hours = _retention_hours(request.method, request.url.path)
    if hours is None:
        return await call_next(request)

    key = request.headers.get("idempotency-key")
    if not key or not key.strip():
        return JSONResponse(status_code=422, content={"detail": "Idempotency-Key es obligatoria"})
    if len(key) > 255:
        return JSONResponse(
            status_code=422,
            content={"detail": "Idempotency-Key no puede exceder 255 caracteres"},
        )

    body = await request.body()
    request_hash = _request_hash(body)
    operation = f"{request.method} {request.url.path}"
    db = SessionLocal()
    try:
        cached = db.query(IdempotencyRecord).filter(
            IdempotencyRecord.operation == operation,
            IdempotencyRecord.idempotency_key == key,
        ).first()
        now = utc_now()
        if cached:
            expires_at = cached.expires_at
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=now.tzinfo)
            if expires_at <= now:
                db.delete(cached)
                db.commit()
            elif cached.request_hash != request_hash:
                return JSONResponse(
                    status_code=409,
                    content={"detail": "Idempotency-Key ya fue usada con otro cuerpo"},
                )
            else:
                return Response(
                    content=cached.response_body,
                    status_code=cached.response_status,
                    media_type="application/json",
                    headers={"Idempotency-Replayed": "true"},
                )

        response = await call_next(request)
        if not 200 <= response.status_code < 300:
            return response

        chunks = [chunk async for chunk in response.body_iterator]
        response_body = b"".join(chunks)
        db.add(
            IdempotencyRecord(
                operation=operation,
                idempotency_key=key,
                request_hash=request_hash,
                response_status=response.status_code,
                response_body=response_body.decode("utf-8"),
                created_at=now,
                expires_at=now + timedelta(hours=hours),
            )
        )
        db.commit()
        return Response(
            content=response_body,
            status_code=response.status_code,
            headers=dict(response.headers),
            media_type=response.media_type,
            background=response.background,
        )
    finally:
        db.close()
