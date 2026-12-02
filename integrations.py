import os
from dataclasses import dataclass
from typing import Any

import httpx

from cms_service import document_snapshot
from models import Document
from schemas import MetricsOut


@dataclass
class ExternalResult:
    completed: bool
    accepted: bool
    payload: Any = None


async def trigger_static_build(document: Document) -> ExternalResult:
    """Entrega una instantánea; nunca modifica el documento para complacer al worker."""
    snapshot = document_snapshot(document)
    payload = {
        key: snapshot[key]
        for key in (
            "document_id",
            "title",
            "slug",
            "content_type",
            "status",
            "published_at",
            "frozen_template",
            "canvas_blocks",
            "metadata_values",
        )
    }
    payload["metadata_values"] = payload["metadata_values"] or {}
    base_url = os.getenv("STATIC_GENERATOR_URL", "http://localhost:8001").rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(f"{base_url}/api/v1/pages", json=payload)
        return ExternalResult(
            completed=response.status_code == 201,
            accepted=response.status_code in {200, 201, 202},
            payload=response.json() if response.content else None,
        )
    except (httpx.HTTPError, ValueError):
        return ExternalResult(completed=False, accepted=False)


async def trigger_site_sync() -> ExternalResult:
    """Sincroniza índices y páginas después de crear una publicación independiente."""
    base_url = os.getenv("STATIC_GENERATOR_URL", "http://localhost:8001").rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(f"{base_url}/api/v1/sync")
        return ExternalResult(
            completed=response.status_code == 200,
            accepted=response.status_code in {200, 201, 202},
            payload=response.json() if response.content else None,
        )
    except (httpx.HTTPError, ValueError):
        return ExternalResult(completed=False, accepted=False)


async def request_review_agent(document: Document) -> dict[str, Any] | None:
    endpoint = os.getenv("REVIEW_AGENT_URL", "").strip()
    if not endpoint:
        return None
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                endpoint, json={"document": document_snapshot(document)}
            )
        if response.status_code != 200:
            return None
        report = response.json()
        return report if isinstance(report, dict) else None
    except (httpx.HTTPError, ValueError):
        return None


async def fetch_metrics(
    document_id: str, date_from: str | None, date_to: str | None
) -> tuple[MetricsOut | None, int | None]:
    base_url = os.getenv("METRICS_SERVICE_URL", "http://localhost:8000").rstrip("/")
    params = {
        key: value
        for key, value in {"date_from": date_from, "date_to": date_to}.items()
        if value is not None
    }
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.get(
                f"{base_url}/api/v1/documents/{document_id}/metrics", params=params
            )
    except httpx.TimeoutException:
        return None, 504
    except httpx.HTTPError:
        return None, 504
    if response.status_code != 200:
        return None, 502
    try:
        return MetricsOut.model_validate(response.json()), None
    except (ValueError, TypeError):
        return None, 502


async def render_preview(document: Document) -> dict[str, Any]:
    """Delega el HTML a cms-view; sin renderer devuelve el snapshot, no HTML fingido."""
    snapshot = document_snapshot(document)
    endpoint = os.getenv("CMS_VIEW_RENDER_URL", "").strip()
    if not endpoint:
        return {
            "renderer": "cms-view",
            "render_status": "renderer_not_configured",
            "document": snapshot,
        }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(endpoint, json={"document": snapshot})
        if response.status_code != 200:
            return {
                "renderer": "cms-view",
                "render_status": "renderer_unavailable",
                "document": snapshot,
            }
        content_type = response.headers.get("content-type", "")
        rendered = response.json() if "application/json" in content_type else response.text
        return {
            "renderer": "cms-view",
            "render_status": "rendered",
            "content": rendered,
        }
    except (httpx.HTTPError, ValueError):
        return {
            "renderer": "cms-view",
            "render_status": "renderer_unavailable",
            "document": snapshot,
        }
