import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

TEST_DB = Path(__file__).resolve().parents[1] / "test_posts.db"
os.environ["CMS_DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"

from database import SessionLocal, engine  # noqa: E402
from domain import new_uuid7  # noqa: E402
from integrations import ExternalResult  # noqa: E402
from main import app  # noqa: E402
from models import Document, IdempotencyRecord, Template  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as test_client:
        yield test_client
    engine.dispose()
    TEST_DB.unlink(missing_ok=True)


@pytest.fixture(autouse=True)
def clean_database():
    db = SessionLocal()
    try:
        db.query(IdempotencyRecord).delete()
        db.query(Document).delete()
        db.query(Template).delete()
        db.commit()
        from cms_service import ensure_template_invariants

        ensure_template_invariants(db)
    finally:
        db.close()


@pytest.fixture(autouse=True)
def successful_pipeline(monkeypatch):
    async def completed(_document=None):
        return ExternalResult(completed=True, accepted=True, payload={"status": "COMPLETED"})

    monkeypatch.setattr("main.trigger_static_build", completed)
    monkeypatch.setattr("main.trigger_site_sync", completed)


def idem() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


def default_template(client: TestClient) -> dict:
    response = client.get("/api/v1/templates")
    assert response.status_code == 200
    return next(item for item in response.json()["items"] if item["is_default"])


def document_payload(client: TestClient, **overrides) -> dict:
    payload = {
        "title": "Arquitectura de APIs distribuidas",
        "slug": f"arquitectura-{uuid.uuid4().hex[:10]}",
        "content_type": "DEV_BLOG",
        "template_id": default_template(client)["template_id"],
        "metadata_values": {"reading_time": 8},
        "canvas_blocks": [
            {
                "block_type": "PARAGRAPH",
                "order_index": 1,
                "content_payload": {"text": "Diseñar primero el contrato evita acoplamientos."},
            }
        ],
    }
    payload.update(overrides)
    return payload


def create_document(client: TestClient, **overrides) -> dict:
    response = client.post("/api/v1/documents", json=document_payload(client, **overrides), headers=idem())
    assert response.status_code == 201, response.text
    return response.json()


def publish_document(client: TestClient, document_id: str) -> dict:
    response = client.post(
        f"/api/v1/documents/{document_id}/publish",
        json={"override_review_warnings": False},
        headers=idem(),
    )
    assert response.status_code == 200, response.text
    return response.json()


def submit_review(client: TestClient, document_id: str) -> dict:
    response = client.post(
        f"/api/v1/documents/{document_id}/submit-review", headers=idem()
    )
    assert response.status_code == 202, response.text
    return response.json()


def review_report(document_id: str) -> dict:
    return {
        "report_id": new_uuid7(),
        "findings": [{"line": 1, "issue": "Precisar el alcance del contrato."}],
        "audited_at": datetime.now(timezone.utc).isoformat(),
    }
