import asyncio
import os
from contextlib import asynccontextmanager
from datetime import date

from fastapi import (
    Body,
    Depends,
    FastAPI,
    HTTPException,
    Query,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

import cms_service
import crud
import models
import schemas
from database import SessionLocal, engine, get_db
from domain import new_uuid7, utc_now
from idempotency import idempotency_middleware
from integrations import (
    fetch_metrics,
    render_preview,
    request_review_agent,
    trigger_site_sync,
    trigger_static_build,
)
from schemas import UUIDv7


@asynccontextmanager
async def lifespan(_: FastAPI):
    models.Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        cms_service.ensure_template_invariants(db)
    finally:
        db.close()
    yield


app = FastAPI(
    title="cms-core-api",
    description="API de gestión de contenido y orquestación editorial para Web_Dev-Blog",
    version="2.0.0",
    lifespan=lifespan,
)
app.middleware("http")(idempotency_middleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv(
        "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174,http://localhost:4173,http://127.0.0.1:4173"
    ).split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["Content-Type", "Idempotency-Key"],
)


@app.exception_handler(cms_service.DomainError)
async def domain_error_handler(_: Request, exc: cms_service.DomainError):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


@app.get("/health", tags=["ops"])
def health():
    return {"status": "ok", "service": "cms-core-api"}


# ---------- 1 a 4: Plantillas ----------
@app.post(
    "/api/v1/templates",
    response_model=schemas.TemplateCreateOut,
    status_code=201,
    tags=["templates"],
)
def create_template(
    payload: schemas.TemplateCreate, db: Session = Depends(get_db)
):
    return cms_service.create_template(db, payload)


@app.get("/api/v1/templates", response_model=schemas.TemplateListOut, tags=["templates"])
def list_templates(
    target_type: schemas.ContentType | None = None,
    cursor: str | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    items, next_cursor = cms_service.list_templates(
        db, target_type.value if target_type else None, cursor, limit
    )
    return {"items": items, "next_cursor": next_cursor}


@app.put(
    "/api/v1/templates/{template_id}",
    response_model=schemas.TemplateUpdateOut,
    tags=["templates"],
)
def update_template(
    template_id: UUIDv7,
    payload: schemas.TemplateUpdate,
    db: Session = Depends(get_db),
):
    return cms_service.update_template(db, template_id, payload)


@app.delete(
    "/api/v1/templates/{template_id}",
    response_model=schemas.TemplateDeleteOut,
    tags=["templates"],
)
def delete_template(
    template_id: UUIDv7,
    fallback_template_id: UUIDv7 | None = Query(default=None),
    db: Session = Depends(get_db),
):
    return cms_service.delete_template(db, template_id, fallback_template_id)


# ---------- 5 a 7 y 13: Documentos ----------
@app.post(
    "/api/v1/documents",
    response_model=schemas.DocumentCreateOut,
    status_code=201,
    tags=["documents"],
)
def create_document(
    payload: schemas.DocumentCreate, db: Session = Depends(get_db)
):
    return cms_service.create_document(db, payload)


@app.get("/api/v1/documents", response_model=schemas.DocumentListOut, tags=["documents"])
def list_documents(
    status: schemas.DocumentStatus | None = None,
    cursor: str | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    items, next_cursor = cms_service.list_documents(
        db, status.value if status else None, cursor, limit
    )
    return {"items": items, "next_cursor": next_cursor}


@app.get(
    "/api/v1/documents/{document_id}",
    response_model=schemas.DocumentOut,
    tags=["documents"],
)
def get_document(document_id: UUIDv7, db: Session = Depends(get_db)):
    return cms_service.get_document(db, document_id)


@app.put(
    "/api/v1/documents/{document_id}",
    response_model=schemas.DocumentMutationOut,
    tags=["documents"],
)
async def update_document(
    document_id: UUIDv7,
    payload: schemas.DocumentUpdate,
    response: Response,
    db: Session = Depends(get_db),
):
    document, needs_compilation = cms_service.update_document(db, document_id, payload)
    triggered = False
    completed = False
    if needs_compilation:
        result = await trigger_static_build(document)
        triggered = result.accepted
        completed = result.completed
        if not completed:
            response.status_code = 202
    return {
        "document_id": document.document_id,
        "status": document.status,
        "updated_at": document.updated_at,
        "recompilation_triggered": triggered,
    }


@app.post(
    "/api/v1/documents/{document_id}/duplicate",
    response_model=schemas.PublishOut,
    status_code=201,
    tags=["documents"],
)
async def duplicate_document(
    document_id: UUIDv7,
    payload: schemas.DocumentDuplicateIn,
    response: Response,
    db: Session = Depends(get_db),
):
    document = cms_service.duplicate_document(db, document_id, payload)
    result = await trigger_site_sync()
    if not result.completed:
        response.status_code = 202
    return {
        "document_id": document.document_id,
        "status": document.status,
        "frozen_template": document.frozen_template,
        "published_at": document.published_at,
    }


@app.delete(
    "/api/v1/documents/{document_id}", status_code=204, tags=["documents"]
)
def delete_document(document_id: UUIDv7, db: Session = Depends(get_db)):
    cms_service.delete_document(db, document_id)
    return Response(status_code=204)


# ---------- 8: Previsualización bidireccional ----------
@app.get("/api/v1/documents/{document_id}/live-preview", tags=["preview"])
def live_preview_upgrade(document_id: UUIDv7, db: Session = Depends(get_db)):
    document = cms_service.get_document(db, document_id)
    cms_service.ensure_preview_allowed(document)
    return Response(
        status_code=426,
        headers={"Upgrade": "websocket"},
        content="Se requiere un upgrade a WebSocket",
    )


_preview_sessions: dict[str, set[WebSocket]] = {}
_background_jobs: set[asyncio.Task] = set()


def _schedule_compilation(document: models.Document) -> None:
    task = asyncio.create_task(trigger_static_build(document))
    _background_jobs.add(task)
    task.add_done_callback(_background_jobs.discard)


async def _broadcast_preview(session_id: str, message: dict) -> None:
    for connection in list(_preview_sessions.get(session_id, set())):
        try:
            await connection.send_json(message)
        except (RuntimeError, WebSocketDisconnect):
            _preview_sessions.get(session_id, set()).discard(connection)


@app.websocket("/api/v1/documents/{document_id}/live-preview")
async def live_preview(websocket: WebSocket, document_id: str):
    await websocket.accept()
    db = SessionLocal()
    session_id = new_uuid7()
    pending_receive: asyncio.Task | None = None
    try:
        document = cms_service.get_document(db, document_id)
        cms_service.ensure_preview_allowed(document)

        _preview_sessions.setdefault(session_id, set()).add(websocket)
        await websocket.send_json(
            {
                "session_id": session_id,
                "rendered_preview_payload": await render_preview(document),
                "sync_timestamp": utc_now().isoformat().replace("+00:00", "Z"),
            }
        )

        while True:
            if pending_receive is None:
                pending_receive = asyncio.create_task(websocket.receive_json())
            done, _ = await asyncio.wait({pending_receive}, timeout=30)
            if not done:
                await websocket.send_json(
                    {
                        "type": "heartbeat",
                        "session_id": session_id,
                        "sync_timestamp": utc_now().isoformat().replace("+00:00", "Z"),
                    }
                )
                continue

            try:
                raw_message = pending_receive.result()
            except WebSocketDisconnect:
                break
            except (ValueError, TypeError):
                await websocket.send_json({"type": "error", "detail": "JSON inválido"})
                pending_receive = None
                continue
            pending_receive = None

            try:
                delta = schemas.PreviewDeltaIn.model_validate(raw_message)
                requested_session = str(delta.session_id)
                if requested_session != session_id:
                    _preview_sessions.get(session_id, set()).discard(websocket)
                    session_id = requested_session
                    _preview_sessions.setdefault(session_id, set()).add(websocket)
                document, needs_compilation = cms_service.apply_preview_delta(
                    db, document_id, delta
                )
                if needs_compilation:
                    _schedule_compilation(document)
                await _broadcast_preview(
                    session_id,
                    {
                        "session_id": session_id,
                        "rendered_preview_payload": await render_preview(document),
                        "sync_timestamp": utc_now().isoformat().replace("+00:00", "Z"),
                    },
                )
            except ValidationError as exc:
                await websocket.send_json({"type": "error", "detail": exc.errors()})
            except cms_service.DomainError as exc:
                await websocket.send_json({"type": "error", "detail": exc.detail})
                if exc.status_code == 409:
                    await websocket.close(code=1008, reason=str(exc.detail))
                    break
    except cms_service.DomainError as exc:
        await websocket.close(code=1008, reason=str(exc.detail))
    except WebSocketDisconnect:
        pass
    finally:
        if pending_receive is not None:
            pending_receive.cancel()
            await asyncio.gather(pending_receive, return_exceptions=True)
        for connections in _preview_sessions.values():
            connections.discard(websocket)
        db.close()


# ---------- 9 y 10: Revisión externa ----------
@app.post(
    "/api/v1/documents/{document_id}/submit-review",
    response_model=schemas.ReviewSubmitOut,
    tags=["review"],
)
async def submit_review(
    document_id: UUIDv7, response: Response, db: Session = Depends(get_db)
):
    document = cms_service.submit_review(db, document_id)
    report_data = await request_review_agent(document)
    if report_data is not None:
        try:
            report = schemas.ReviewReportIn.model_validate(report_data)
            document = cms_service.apply_review_report(db, document_id, report)
        except ValidationError:
            # Un dictamen inválido nunca se publica como si fuera una auditoría real.
            pass
        else:
            return {
                "document_id": document.document_id,
                "status": document.status,
                "latest_review": document.latest_review,
            }
    response.status_code = 202
    return {
        "document_id": document.document_id,
        "status": document.status,
        "latest_review": document.latest_review,
    }


@app.post(
    "/api/v1/documents/{document_id}/review-report",
    response_model=schemas.ReviewReportOut,
    tags=["review"],
)
def review_report(
    document_id: UUIDv7,
    payload: schemas.ReviewReportIn,
    db: Session = Depends(get_db),
):
    document = cms_service.apply_review_report(db, document_id, payload)
    return {
        "document_id": document.document_id,
        "status": document.status,
        "report_id": payload.report_id,
        "updated_at": document.updated_at,
    }


# ---------- 11, 12 y 14: Publicación, archivo y métricas ----------
@app.post(
    "/api/v1/documents/{document_id}/publish",
    response_model=schemas.PublishOut,
    tags=["publication"],
)
async def publish_document(
    document_id: UUIDv7,
    response: Response,
    _: schemas.PublishIn = Body(default_factory=schemas.PublishIn),
    db: Session = Depends(get_db),
):
    document = cms_service.publish_document(db, document_id)
    result = await trigger_static_build(document)
    if not result.completed:
        response.status_code = 202
    return {
        "document_id": document.document_id,
        "status": document.status,
        "frozen_template": document.frozen_template,
        "published_at": document.published_at,
    }


@app.post(
    "/api/v1/documents/{document_id}/archive",
    response_model=schemas.ArchiveOut,
    tags=["publication"],
)
def archive_document(document_id: UUIDv7, db: Session = Depends(get_db)):
    return cms_service.archive_document(db, document_id)


@app.get(
    "/api/v1/documents/{document_id}/metrics",
    response_model=schemas.MetricsOut,
    tags=["metrics"],
)
async def document_metrics(
    document_id: UUIDv7,
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
):
    document = cms_service.get_document(db, document_id)
    if document.status in {"BORRADOR", "EN_REVISION"}:
        raise HTTPException(status_code=409, detail="El documento aún no ha sido publicado")
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="date_from no puede ser posterior a date_to")
    metrics, error_status = await fetch_metrics(
        str(document_id),
        date_from.isoformat() if date_from else None,
        date_to.isoformat() if date_to else None,
    )
    if error_status:
        detail = (
            "El servicio analítico no respondió a tiempo"
            if error_status == 504
            else "El servicio analítico devolvió una respuesta inválida"
        )
        raise HTTPException(status_code=error_status, detail=detail)
    return metrics


# ---------- API inicial: compatibilidad con el blog existente ----------
@app.get("/borradores", response_model=list[schemas.BorradorOut], tags=["legacy"])
def listar_borradores(db: Session = Depends(get_db)):
    return crud.get_borradores(db)


@app.post("/borradores", response_model=schemas.BorradorOut, status_code=201, tags=["legacy"])
def crear_borrador(borrador: schemas.BorradorCreate, db: Session = Depends(get_db)):
    if not borrador.titulo or not borrador.titulo.strip():
        raise HTTPException(status_code=422, detail="El título es obligatorio")
    return crud.create_borrador(db=db, borrador=borrador)


@app.get("/borradores/{borrador_id}", response_model=schemas.BorradorOut, tags=["legacy"])
def obtener_borrador(borrador_id: int, db: Session = Depends(get_db)):
    db_borrador = crud.get_borrador(db, borrador_id=borrador_id)
    if not db_borrador:
        raise HTTPException(status_code=404, detail="Borrador no encontrado")
    return db_borrador


@app.put("/borradores/{borrador_id}", response_model=schemas.BorradorOut, tags=["legacy"])
def editar_borrador(
    borrador_id: int, borrador: schemas.BorradorUpdate, db: Session = Depends(get_db)
):
    if borrador.titulo is not None and not borrador.titulo.strip():
        raise HTTPException(status_code=422, detail="El título no puede estar vacío")
    db_borrador = crud.update_borrador(db, borrador_id=borrador_id, borrador=borrador)
    if not db_borrador:
        raise HTTPException(status_code=404, detail="Borrador no encontrado")
    return db_borrador


@app.delete("/borradores/{borrador_id}", status_code=204, tags=["legacy"])
def eliminar_borrador(borrador_id: int, db: Session = Depends(get_db)):
    db_borrador = crud.delete_borrador(db, borrador_id=borrador_id)
    if not db_borrador:
        raise HTTPException(status_code=404, detail="Borrador no encontrado")
    return Response(status_code=204)


@app.post(
    "/borradores/{borrador_id}/publicar",
    response_model=schemas.PostOut,
    status_code=201,
    tags=["legacy"],
)
def publicar_borrador(borrador_id: int, db: Session = Depends(get_db)):
    db_borrador = crud.get_borrador(db, borrador_id=borrador_id)
    if not db_borrador:
        raise HTTPException(status_code=404, detail="Borrador no encontrado")
    slug = crud.generar_slug(db_borrador.titulo)
    if crud.get_post_by_slug(db, slug=slug):
        raise HTTPException(status_code=409, detail=f"Ya existe un post publicado con el slug '{slug}'")
    post_data = schemas.PostCreate(
        titulo=db_borrador.titulo,
        contenido=db_borrador.contenido,
        categoria=db_borrador.categoria,
    )
    db_post = crud.create_post(db=db, post=post_data, slug=slug)
    crud.delete_borrador(db, borrador_id=borrador_id)
    return db_post


@app.get("/posts", response_model=list[schemas.PostOut], tags=["legacy"])
def listar_posts(db: Session = Depends(get_db)):
    return crud.get_posts(db)


@app.get("/posts/{post_id}", response_model=schemas.PostOut, tags=["legacy"])
def obtener_post(post_id: int, db: Session = Depends(get_db)):
    db_post = crud.get_post(db, post_id=post_id)
    if not db_post:
        raise HTTPException(status_code=404, detail="Post no encontrado")
    return db_post


@app.delete("/posts/{post_id}", status_code=204, tags=["legacy"])
def eliminar_post(post_id: int, db: Session = Depends(get_db)):
    db_post = crud.delete_post(db, post_id=post_id)
    if not db_post:
        raise HTTPException(status_code=404, detail="Post no encontrado")
    return Response(status_code=204)
