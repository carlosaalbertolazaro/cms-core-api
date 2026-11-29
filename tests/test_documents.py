import uuid
from domain import new_uuid7
from conftest import (
    create_document,
    default_template,
    document_payload,
    idem,
    publish_document,
    review_report,
)


def test_create_document_generates_uuid7_and_ordered_blocks(client):
    created = create_document(client)
    assert uuid.UUID(created["document_id"]).version == 7
    assert created["status"] == "BORRADOR"

    document = client.get(f"/api/v1/documents/{created['document_id']}")
    assert document.status_code == 200
    assert document.json()["updated_at"].endswith("Z")
    assert uuid.UUID(document.json()["canvas_blocks"][0]["block_id"]).version == 7


def test_document_requires_idempotency_and_replays_creation(client):
    payload = document_payload(client)
    missing = client.post("/api/v1/documents", json=payload)
    assert missing.status_code == 422

    key = idem()
    first = client.post("/api/v1/documents", json=payload, headers=key)
    replay = client.post("/api/v1/documents", json=payload, headers=key)
    assert first.status_code == replay.status_code == 201
    assert first.json()["document_id"] == replay.json()["document_id"]


def test_create_document_with_missing_template_returns_422(client):
    response = client.post(
        "/api/v1/documents",
        json=document_payload(client, template_id=new_uuid7()),
        headers=idem(),
    )
    assert response.status_code == 422


def test_duplicate_slug_and_non_sequential_canvas_are_rejected(client):
    created = create_document(client)
    duplicate = client.post(
        "/api/v1/documents",
        json=document_payload(client, slug=created["slug"]),
        headers=idem(),
    )
    assert duplicate.status_code == 409

    payload = document_payload(client)
    payload["canvas_blocks"][0]["order_index"] = 2
    invalid = client.post("/api/v1/documents", json=payload, headers=idem())
    assert invalid.status_code == 422


def test_review_callback_edit_and_delete_flow(client):
    created = create_document(client)
    document_id = created["document_id"]
    submitted = client.post(
        f"/api/v1/documents/{document_id}/submit-review", headers=idem()
    )
    assert submitted.status_code == 202
    assert submitted.json()["status"] == "EN_REVISION"
    assert submitted.json()["latest_review"] is None

    repeated_submit = client.post(
        f"/api/v1/documents/{document_id}/submit-review", headers=idem()
    )
    assert repeated_submit.status_code == 409

    report = review_report(document_id)
    received = client.post(
        f"/api/v1/documents/{document_id}/review-report", json=report, headers=idem()
    )
    assert received.status_code == 200, received.text
    document = client.get(f"/api/v1/documents/{document_id}").json()
    assert document["latest_review"]["findings"][0]["line"] == 1

    edited = client.put(
        f"/api/v1/documents/{document_id}",
        json={
            "title": document["title"],
            "slug": document["slug"],
            "metadata_values": document["metadata_values"],
            "canvas_blocks": document["canvas_blocks"],
        },
    )
    assert edited.status_code == 200
    assert edited.json()["status"] == "BORRADOR"

    deleted = client.delete(f"/api/v1/documents/{document_id}")
    assert deleted.status_code == 204
    assert client.get(f"/api/v1/documents/{document_id}").status_code == 404


def test_publication_requires_metadata_freezes_template_and_blocks_history(client):
    incomplete = create_document(client, metadata_values=None)
    rejected = client.post(
        f"/api/v1/documents/{incomplete['document_id']}/publish",
        json={"override_review_warnings": False},
        headers=idem(),
    )
    assert rejected.status_code == 422

    created = create_document(client)
    document_id = created["document_id"]
    submitted = client.post(
        f"/api/v1/documents/{document_id}/submit-review", headers=idem()
    )
    assert submitted.status_code == 202
    client.post(
        f"/api/v1/documents/{document_id}/review-report",
        json=review_report(document_id),
        headers=idem(),
    )

    published = client.post(
        f"/api/v1/documents/{document_id}/publish",
        json={"override_review_warnings": False},
        headers=idem(),
    )
    assert published.status_code == 200, published.text
    assert published.json()["frozen_template"]["allow_published_edit"] is False
    assert published.json()["published_at"].endswith("Z")

    document = client.get(f"/api/v1/documents/{document_id}").json()
    blocked_edit = client.put(
        f"/api/v1/documents/{document_id}",
        json={
            "title": document["title"],
            "slug": document["slug"],
            "canvas_blocks": document["canvas_blocks"],
        },
    )
    assert blocked_edit.status_code == 409
    assert client.delete(f"/api/v1/documents/{document_id}").status_code == 409

    archived = client.post(f"/api/v1/documents/{document_id}/archive", headers=idem())
    assert archived.status_code == 200
    assert archived.json()["status"] == "ARCHIVADO"
    assert client.post(f"/api/v1/documents/{document_id}/archive", headers=idem()).status_code == 409
    assert client.delete(f"/api/v1/documents/{document_id}").status_code == 409


def test_editable_publication_uses_frozen_contract(client):
    template = client.post(
        "/api/v1/templates",
        headers=idem(),
        json={
            "name": "CV Profesional Editable",
            "target_type": "LANDING_CV",
            "is_default": False,
            "allow_published_edit": True,
            "metadata_contract": [
                {"field_key": "headline", "expected_type": "STRING", "is_required": True}
            ],
            "layout_structure": {"regions": ["profile", "experience"]},
        },
    ).json()
    created = create_document(
        client,
        content_type="LANDING_CV",
        template_id=template["template_id"],
        metadata_values={"headline": "Desarrollador backend"},
    )
    document_id = created["document_id"]
    publish_document(client, document_id)

    original_contract = client.get("/api/v1/templates").json()["items"]
    current = next(item for item in original_contract if item["template_id"] == template["template_id"])
    changed_contract = current["metadata_contract"] + [
        {"field_key": "new_required_field", "expected_type": "STRING", "is_required": True}
    ]
    updated_template = client.put(
        f"/api/v1/templates/{template['template_id']}",
        json={
            "name": current["name"],
            "is_default": False,
            "metadata_contract": changed_contract,
            "layout_structure": current["layout_structure"],
        },
    )
    assert updated_template.status_code == 200

    document = client.get(f"/api/v1/documents/{document_id}").json()
    edited = client.put(
        f"/api/v1/documents/{document_id}",
        json={
            "title": "Perfil profesional actualizado",
            "slug": document["slug"],
            "metadata_values": {"headline": "Desarrollador backend y API-first"},
            "canvas_blocks": document["canvas_blocks"],
        },
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["recompilation_triggered"] is True

    invalid = client.put(
        f"/api/v1/documents/{document_id}",
        json={
            "title": document["title"],
            "slug": document["slug"],
            "metadata_values": {},
            "canvas_blocks": document["canvas_blocks"],
        },
    )
    assert invalid.status_code == 422


def test_pipeline_unavailable_returns_202_without_reverting_publication(client, monkeypatch):
    from integrations import ExternalResult

    async def unavailable(_document):
        return ExternalResult(completed=False, accepted=False)

    monkeypatch.setattr("main.trigger_static_build", unavailable)
    created = create_document(client)
    response = client.post(
        f"/api/v1/documents/{created['document_id']}/publish",
        json={"override_review_warnings": True},
        headers=idem(),
    )
    assert response.status_code == 202
    document = client.get(f"/api/v1/documents/{created['document_id']}").json()
    assert document["status"] == "PUBLICADO"
