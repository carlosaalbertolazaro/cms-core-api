import uuid
from copy import deepcopy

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


def test_duplicate_publishes_independent_copy_and_preserves_draft(client):
    source = create_document(client)
    source_before = client.get(f"/api/v1/documents/{source['document_id']}").json()
    key = idem()
    payload = {"title": "Copia publicada del borrador", "slug": "copia-publicada-borrador"}
    response = client.post(
        f"/api/v1/documents/{source['document_id']}/duplicate",
        json=payload,
        headers=key,
    )
    assert response.status_code == 201, response.text
    copy_id = response.json()["document_id"]
    assert copy_id != source["document_id"]
    assert response.json()["status"] == "PUBLICADO"
    assert response.json()["published_at"].endswith("Z")

    replay = client.post(
        f"/api/v1/documents/{source['document_id']}/duplicate",
        json=payload,
        headers=key,
    )
    assert replay.status_code == 201
    assert replay.json()["document_id"] == copy_id
    assert replay.headers["Idempotency-Replayed"] == "true"

    source_after = client.get(f"/api/v1/documents/{source['document_id']}").json()
    duplicate = client.get(f"/api/v1/documents/{copy_id}").json()
    assert source_after == source_before
    assert source_after["status"] == "BORRADOR"
    assert duplicate["latest_review"] is None
    assert duplicate["metadata_values"] == source_before["metadata_values"]
    assert duplicate["canvas_blocks"][0]["content_payload"] == source_before["canvas_blocks"][0]["content_payload"]
    assert duplicate["canvas_blocks"][0]["block_id"] != source_before["canvas_blocks"][0]["block_id"]


def test_duplicate_uses_current_form_without_mutating_original(client):
    source = create_document(client)
    original = client.get(f"/api/v1/documents/{source['document_id']}").json()
    blocks = deepcopy(original["canvas_blocks"])
    blocks[0]["content_payload"]["text"] = "Cambio no guardado que solo pertenece a la copia."
    response = client.post(
        f"/api/v1/documents/{source['document_id']}/duplicate",
        headers=idem(),
        json={
            "title": "Copia con cambios del formulario",
            "slug": "copia-cambios-formulario",
            "template_id": original["template_id"],
            "metadata_values": {"reading_time": 9},
            "canvas_blocks": blocks,
        },
    )
    assert response.status_code == 201, response.text
    duplicate = client.get(f"/api/v1/documents/{response.json()['document_id']}").json()
    unchanged = client.get(f"/api/v1/documents/{source['document_id']}").json()
    assert duplicate["metadata_values"]["reading_time"] == 9
    assert duplicate["metadata_values"] == {"reading_time": 9}
    assert duplicate["canvas_blocks"][0]["content_payload"]["text"] == "Cambio no guardado que solo pertenece a la copia."
    assert duplicate["canvas_blocks"][0]["block_id"] != original["canvas_blocks"][0]["block_id"]
    assert unchanged == original
    assert unchanged["metadata_values"]["reading_time"] == 8


def test_duplicate_archived_document_creates_new_publication(client):
    source = create_document(client)
    publish_document(client, source["document_id"])
    archived = client.post(
        f"/api/v1/documents/{source['document_id']}/archive", headers=idem()
    )
    assert archived.status_code == 200

    response = client.post(
        f"/api/v1/documents/{source['document_id']}/duplicate",
        headers=idem(),
        json={"title": "Nueva edición desde el archivo", "slug": "nueva-edicion-archivo"},
    )
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "PUBLICADO"
    original = client.get(f"/api/v1/documents/{source['document_id']}").json()
    assert original["status"] == "ARCHIVADO"
    assert original["slug"] == source["slug"]
