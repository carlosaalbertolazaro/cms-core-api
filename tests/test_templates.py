from conftest import default_template, document_payload, idem


def template_payload(name: str, **overrides) -> dict:
    payload = {
        "name": name,
        "target_type": "DEV_BLOG",
        "is_default": False,
        "allow_published_edit": False,
        "metadata_contract": [
            {"field_key": "reading_time", "expected_type": "INT", "is_required": True}
        ],
        "layout_structure": {"regions": ["header", "main_canvas", "footer"]},
    }
    payload.update(overrides)
    return payload


def test_default_template_and_delete_floor(client):
    response = client.get("/api/v1/templates")
    assert response.status_code == 200
    assert len(response.json()["items"]) == 1
    assert response.json()["items"][0]["is_default"] is True

    template_id = response.json()["items"][0]["template_id"]
    deleted = client.delete(f"/api/v1/templates/{template_id}")
    assert deleted.status_code == 409


def test_template_crud_pagination_and_immutable_fields(client):
    original = default_template(client)
    created = client.post(
        "/api/v1/templates",
        json=template_payload("Plantilla Editorial Secundaria"),
        headers=idem(),
    )
    assert created.status_code == 201, created.text
    second = created.json()

    duplicate = client.post(
        "/api/v1/templates",
        json=template_payload("Plantilla Editorial Secundaria"),
        headers=idem(),
    )
    assert duplicate.status_code == 409

    first_page = client.get("/api/v1/templates?limit=1")
    assert len(first_page.json()["items"]) == 1
    cursor = first_page.json()["next_cursor"]
    second_page = client.get(f"/api/v1/templates?limit=1&cursor={cursor}")
    assert second_page.status_code == 200
    assert first_page.json()["items"][0]["template_id"] != second_page.json()["items"][0]["template_id"]

    immutable = client.put(
        f"/api/v1/templates/{second['template_id']}",
        json=template_payload(
            "Plantilla Editorial Secundaria",
            target_type="LANDING_CV",
            allow_published_edit=True,
        ),
    )
    assert immutable.status_code == 409

    demote = client.put(
        f"/api/v1/templates/{original['template_id']}",
        json=template_payload("Bitácora Técnica Base", is_default=False),
    )
    assert demote.status_code == 422


def test_template_idempotency_replays_without_duplicate(client):
    key = idem()
    payload = template_payload("Plantilla Idempotente de Pruebas")
    first = client.post("/api/v1/templates", json=payload, headers=key)
    replay = client.post("/api/v1/templates", json=payload, headers=key)
    assert first.status_code == replay.status_code == 201
    assert first.json() == replay.json()
    assert replay.headers["idempotency-replayed"] == "true"

    changed = dict(payload, name="Plantilla Idempotente Modificada")
    conflict = client.post("/api/v1/templates", json=changed, headers=key)
    assert conflict.status_code == 409


def test_delete_reassigns_only_editable_documents(client):
    original = default_template(client)
    fallback = client.post(
        "/api/v1/templates",
        json=template_payload("Plantilla de Reasignación Editorial"),
        headers=idem(),
    ).json()
    created = client.post(
        "/api/v1/documents", json=document_payload(client), headers=idem()
    ).json()

    deleted = client.delete(
        f"/api/v1/templates/{original['template_id']}?fallback_template_id={fallback['template_id']}"
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["reassigned_drafts_count"] == 1
    assert deleted.json()["active_fallback_template_id"] == fallback["template_id"]

    document = client.get(f"/api/v1/documents/{created['document_id']}")
    assert document.json()["template_id"] == fallback["template_id"]
    templates = client.get("/api/v1/templates").json()["items"]
    assert len([item for item in templates if item["is_default"]]) == 1
