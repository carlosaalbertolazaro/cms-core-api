import pytest
from starlette.websockets import WebSocketDisconnect

from conftest import create_document, idem, publish_document, submit_review
from schemas import MetricsOut


def metrics(document_id: str) -> MetricsOut:
    return MetricsOut(
        document_id=document_id,
        metric_reference_id="metric-reference-test",
        views_total=120,
        unique_visitors=80,
        avg_dwell_time_sec=95,
        bounce_rate_bp=3200,
        conversion_rate_bp=450,
        ad_impressions=200,
        post_lifecycle_stage="CRECIMIENTO",
    )


def test_metrics_are_passthrough_and_guard_drafts(client, monkeypatch):
    created = create_document(client)
    document_id = created["document_id"]
    assert client.get(f"/api/v1/documents/{document_id}/metrics").status_code == 409
    publish_document(client, document_id)

    async def upstream(document_id, date_from, date_to):
        assert date_from == "2026-01-01"
        assert date_to == "2026-01-31"
        return metrics(document_id), None

    monkeypatch.setattr("main.fetch_metrics", upstream)
    response = client.get(
        f"/api/v1/documents/{document_id}/metrics?date_from=2026-01-01&date_to=2026-01-31"
    )
    assert response.status_code == 200
    assert response.json()["views_total"] == 120

    async def timeout(_document_id, _date_from, _date_to):
        return None, 504

    monkeypatch.setattr("main.fetch_metrics", timeout)
    assert client.get(f"/api/v1/documents/{document_id}/metrics").status_code == 504


def test_live_preview_persists_deltas_and_returns_snapshot(client):
    created = create_document(client)
    document_id = created["document_id"]
    with client.websocket_connect(f"/api/v1/documents/{document_id}/live-preview") as socket:
        initial = socket.receive_json()
        assert initial["session_id"]
        assert initial["rendered_preview_payload"]["document"]["status"] == "BORRADOR"

        socket.send_json(
            {
                "session_id": initial["session_id"],
                "delta_metadata_values": {"reading_time": 10},
                "delta_canvas_blocks": [
                    {
                        "block_type": "CODE",
                        "order_index": 2,
                        "content_payload": {"language": "python", "code": "print('API-first')"},
                    }
                ],
            }
        )
        synced = socket.receive_json()
        document = synced["rendered_preview_payload"]["document"]
        assert document["metadata_values"]["reading_time"] == 10
        assert len(document["canvas_blocks"]) == 2
        assert document["canvas_blocks"][1]["block_id"]

    persisted = client.get(f"/api/v1/documents/{document_id}").json()
    assert len(persisted["canvas_blocks"]) == 2
    assert persisted["metadata_values"]["reading_time"] == 10


def test_preview_upgrade_and_empty_delta_rules(client):
    created = create_document(client)
    document_id = created["document_id"]
    upgrade = client.get(f"/api/v1/documents/{document_id}/live-preview")
    assert upgrade.status_code == 426
    assert upgrade.headers["upgrade"] == "websocket"

    submit_review(client, document_id)
    with client.websocket_connect(f"/api/v1/documents/{document_id}/live-preview") as socket:
        initial = socket.receive_json()
        socket.send_json({"session_id": initial["session_id"]})
        synced = socket.receive_json()
        assert synced["rendered_preview_payload"]["document"]["status"] == "EN_REVISION"


def test_live_preview_rejects_locked_publication(client):
    created = create_document(client)
    document_id = created["document_id"]
    publish_document(client, document_id)
    assert client.get(f"/api/v1/documents/{document_id}/live-preview").status_code == 409
    with pytest.raises(WebSocketDisconnect) as disconnected:
        with client.websocket_connect(f"/api/v1/documents/{document_id}/live-preview") as socket:
            socket.receive_json()
    assert disconnected.value.code == 1008


def test_legacy_borradores_api_remains_available(client):
    created = client.post(
        "/borradores",
        json={"titulo": "Borrador heredado", "contenido": "Contenido previo", "categoria": "API"},
    )
    assert created.status_code == 201
    response = client.get("/borradores")
    assert response.status_code == 200
    assert response.json()[0]["titulo"] == "Borrador heredado"
