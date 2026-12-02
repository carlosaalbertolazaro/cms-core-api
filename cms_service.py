import base64
import json
from copy import deepcopy
from typing import Any

from sqlalchemy.orm import Session

from domain import new_uuid7, utc_now
from models import Document, Template
from schemas import (
    DocumentCreate,
    DocumentDuplicateIn,
    DocumentOut,
    DocumentUpdate,
    PreviewDeltaIn,
    ReviewReportIn,
    TemplateCreate,
    TemplateUpdate,
)


class DomainError(Exception):
    def __init__(self, status_code: int, detail: Any):
        self.status_code = status_code
        self.detail = detail
        super().__init__(str(detail))


def _get_template(db: Session, template_id: Any) -> Template:
    template = db.get(Template, str(template_id))
    if template is None:
        raise DomainError(404, "Plantilla no encontrada")
    return template


def get_document(db: Session, document_id: Any) -> Document:
    document = db.get(Document, str(document_id))
    if document is None:
        raise DomainError(404, "Documento no encontrado")
    return document


def _normalize_blocks(blocks: list[Any]) -> list[dict[str, Any]]:
    normalized = [
        block.model_dump(mode="json") if hasattr(block, "model_dump") else deepcopy(block)
        for block in blocks
    ]
    indices = sorted(block["order_index"] for block in normalized)
    if indices != list(range(1, len(normalized) + 1)):
        raise DomainError(
            422,
            "canvas_blocks debe usar order_index secuencial y sin duplicados, comenzando en 1",
        )

    supplied_ids = [str(block["block_id"]) for block in normalized if block.get("block_id")]
    if len(supplied_ids) != len(set(supplied_ids)):
        raise DomainError(422, "canvas_blocks no admite block_id duplicados")

    for block in normalized:
        block["block_id"] = block.get("block_id") or new_uuid7()
    return sorted(normalized, key=lambda block: block["order_index"])


def _validate_metadata(
    contract: list[dict[str, Any]],
    values: dict[str, Any] | None,
    *,
    require_all: bool,
) -> None:
    values = values or {}
    known_keys = {field["field_key"] for field in contract}
    unknown = sorted(set(values) - known_keys)
    missing = []
    invalid = []

    validators = {
        "INT": lambda value: isinstance(value, int) and not isinstance(value, bool),
        "STRING": lambda value: isinstance(value, str),
        "BOOLEAN": lambda value: isinstance(value, bool),
    }
    for field in contract:
        key = field["field_key"]
        if key not in values or values[key] is None:
            if require_all and field["is_required"]:
                missing.append(key)
            continue
        expected_type = field["expected_type"]
        if not validators[expected_type](values[key]):
            invalid.append({"field_key": key, "expected_type": expected_type})

    if unknown or missing or invalid:
        raise DomainError(
            422,
            {
                "message": "metadata_values no satisface metadata_contract",
                "missing_required": missing,
                "unknown_fields": unknown,
                "invalid_types": invalid,
            },
        )


def _frozen_copy(template: Template) -> dict[str, Any]:
    return {
        "layout_structure": deepcopy(template.layout_structure),
        "metadata_contract": deepcopy(template.metadata_contract),
        "allow_published_edit": template.allow_published_edit,
    }


def ensure_template_invariants(db: Session) -> None:
    templates = db.query(Template).order_by(Template.created_at.desc()).all()
    if not templates:
        db.add(
            Template(
                template_id=new_uuid7(),
                name="Bitácora Técnica Base",
                target_type="DEV_BLOG",
                is_default=True,
                allow_published_edit=False,
                metadata_contract=[
                    {"field_key": "reading_time", "expected_type": "INT", "is_required": True}
                ],
                layout_structure={"regions": ["header", "main_canvas", "footer"]},
                created_at=utc_now(),
            )
        )
        db.commit()
        return

    defaults = [template for template in templates if template.is_default]
    if len(defaults) != 1:
        keeper = defaults[0] if defaults else templates[0]
        for template in templates:
            template.is_default = template.template_id == keeper.template_id
        db.commit()


def create_template(db: Session, payload: TemplateCreate) -> Template:
    if db.query(Template).filter(Template.name == payload.name).first():
        raise DomainError(409, "Ya existe una plantilla con ese nombre")

    is_first = db.query(Template).count() == 0
    is_default = payload.is_default or is_first
    if is_default:
        db.query(Template).update({Template.is_default: False})

    template = Template(
        template_id=new_uuid7(),
        **payload.model_dump(mode="json", exclude={"is_default"}),
        is_default=is_default,
        created_at=utc_now(),
    )
    db.add(template)
    db.commit()
    db.refresh(template)
    return template


def list_templates(
    db: Session,
    target_type: str | None,
    cursor: str | None,
    limit: int,
) -> tuple[list[Template], str | None]:
    offset = 0
    if cursor:
        try:
            padding = "=" * (-len(cursor) % 4)
            decoded = json.loads(base64.urlsafe_b64decode(cursor + padding))
            offset = decoded["offset"]
            if decoded["target_type"] != target_type or not isinstance(offset, int) or offset < 0:
                raise ValueError
        except (ValueError, KeyError, TypeError, json.JSONDecodeError):
            raise DomainError(422, "Cursor de paginación inválido") from None

    query = db.query(Template)
    if target_type:
        query = query.filter(Template.target_type == target_type)
    rows = (
        query.order_by(Template.created_at.desc(), Template.template_id.desc())
        .offset(offset)
        .limit(limit + 1)
        .all()
    )
    items = rows[:limit]
    next_cursor = None
    if len(rows) > limit:
        raw = json.dumps({"offset": offset + limit, "target_type": target_type}).encode()
        next_cursor = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    return items, next_cursor


def update_template(db: Session, template_id: Any, payload: TemplateUpdate) -> Template:
    template = _get_template(db, template_id)
    if payload.target_type is not None and payload.target_type.value != template.target_type:
        raise DomainError(409, "target_type es inmutable")
    if (
        payload.allow_published_edit is not None
        and payload.allow_published_edit != template.allow_published_edit
    ):
        raise DomainError(409, "allow_published_edit es inmutable")
    if template.is_default and not payload.is_default:
        raise DomainError(422, "No se puede retirar is_default de la única plantilla por defecto")

    duplicate = db.query(Template).filter(
        Template.name == payload.name,
        Template.template_id != template.template_id,
    ).first()
    if duplicate:
        raise DomainError(409, "Ya existe una plantilla con ese nombre")

    if payload.is_default:
        db.query(Template).filter(Template.template_id != template.template_id).update(
            {Template.is_default: False}
        )
    values = payload.model_dump(
        mode="json", exclude={"target_type", "allow_published_edit"}
    )
    for key, value in values.items():
        setattr(template, key, value)
    db.commit()
    db.refresh(template)
    return template


def delete_template(
    db: Session, template_id: Any, fallback_template_id: Any | None
) -> dict[str, Any]:
    template = _get_template(db, template_id)
    if db.query(Template).count() == 1:
        raise DomainError(409, "No se puede eliminar la última plantilla")

    fallback = None
    if fallback_template_id is not None:
        fallback = db.get(Template, str(fallback_template_id))
        if fallback is None or fallback.template_id == template.template_id:
            raise DomainError(422, "fallback_template_id no identifica otra plantilla existente")

    if fallback is None or template.is_default:
        fallback = (
            db.query(Template)
            .filter(Template.template_id != template.template_id)
            .order_by(Template.created_at.desc(), Template.template_id.desc())
            .first()
        )
    if template.is_default:
        db.query(Template).filter(Template.template_id != template.template_id).update(
            {Template.is_default: False}
        )
        fallback.is_default = True

    drafts = db.query(Document).filter(
        Document.template_id == template.template_id,
        Document.status.in_(["BORRADOR", "EN_REVISION"]),
    )
    reassigned_count = 0
    for document in drafts:
        document.template_id = fallback.template_id
        document.updated_at = utc_now()
        reassigned_count += 1

    deleted_id = template.template_id
    db.delete(template)
    db.commit()
    return {
        "deleted_template_id": deleted_id,
        "reassigned_drafts_count": reassigned_count,
        "active_fallback_template_id": fallback.template_id,
    }


def list_documents(
    db: Session,
    status: str | None,
    cursor: str | None,
    limit: int,
) -> tuple[list[Document], str | None]:
    offset = 0
    if cursor:
        try:
            padding = "=" * (-len(cursor) % 4)
            decoded = json.loads(base64.urlsafe_b64decode(cursor + padding))
            offset = decoded["offset"]
            if decoded["status"] != status or not isinstance(offset, int) or offset < 0:
                raise ValueError
        except (ValueError, KeyError, TypeError, json.JSONDecodeError):
            raise DomainError(422, "Cursor de paginación inválido") from None

    query = db.query(Document)
    if status:
        query = query.filter(Document.status == status)
    rows = (
        query.order_by(Document.updated_at.desc(), Document.document_id.desc())
        .offset(offset)
        .limit(limit + 1)
        .all()
    )
    next_cursor = None
    if len(rows) > limit:
        raw = json.dumps({"offset": offset + limit, "status": status}).encode()
        next_cursor = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    return rows[:limit], next_cursor


def create_document(db: Session, payload: DocumentCreate) -> Document:
    if db.query(Document).filter(Document.slug == payload.slug).first():
        raise DomainError(409, "El slug ya está registrado")
    template = db.get(Template, str(payload.template_id))
    if template is None:
        raise DomainError(422, "template_id no existe")
    if template.target_type != payload.content_type.value:
        raise DomainError(422, "target_type de la plantilla no coincide con content_type")
    _validate_metadata(template.metadata_contract, payload.metadata_values, require_all=False)

    document = Document(
        document_id=new_uuid7(),
        title=payload.title,
        slug=payload.slug,
        content_type=payload.content_type.value,
        status="BORRADOR",
        template_id=template.template_id,
        metadata_values=payload.metadata_values,
        canvas_blocks=_normalize_blocks(payload.canvas_blocks),
        updated_at=utc_now(),
    )
    db.add(document)
    db.commit()
    db.refresh(document)
    return document


def duplicate_document(
    db: Session, document_id: Any, payload: DocumentDuplicateIn
) -> Document:
    source = get_document(db, document_id)
    template_id = str(payload.template_id or source.template_id)
    template = _get_template(db, template_id)
    metadata_values = deepcopy(
        payload.metadata_values if payload.metadata_values is not None else source.metadata_values
    )
    _validate_metadata(template.metadata_contract, metadata_values, require_all=True)
    raw_blocks = (
        [block.model_dump(mode="json") for block in payload.canvas_blocks]
        if payload.canvas_blocks is not None
        else source.canvas_blocks
    )
    blocks = []
    for block in raw_blocks:
        copied = deepcopy(block)
        copied.pop("block_id", None)
        blocks.append(copied)
    duplicate = create_document(
        db,
        DocumentCreate(
            title=payload.title,
            slug=payload.slug,
            content_type=source.content_type,
            template_id=template_id,
            metadata_values=metadata_values,
            canvas_blocks=blocks,
        ),
    )
    return publish_document(db, duplicate.document_id)


def update_document(
    db: Session, document_id: Any, payload: DocumentUpdate
) -> tuple[Document, bool]:
    document = get_document(db, document_id)
    if document.status == "ARCHIVADO":
        raise DomainError(409, "Un documento ARCHIVADO es inmutable")

    was_published = document.status == "PUBLICADO"
    if was_published:
        if not document.frozen_template:
            raise DomainError(409, "El documento publicado no tiene frozen_template")
        if not document.frozen_template["allow_published_edit"]:
            raise DomainError(409, "La plantilla congelada no permite editar documentos publicados")

    template = _get_template(db, payload.template_id or document.template_id)
    if template.target_type != document.content_type:
        raise DomainError(422, "target_type de la plantilla no coincide con content_type")
    duplicate = db.query(Document).filter(
        Document.slug == payload.slug,
        Document.document_id != document.document_id,
    ).first()
    if duplicate:
        raise DomainError(409, "El slug ya está registrado")

    metadata_values = (
        payload.metadata_values
        if payload.metadata_values is not None
        else document.metadata_values
    )
    if was_published:
        _validate_metadata(
            document.frozen_template["metadata_contract"], metadata_values, require_all=True
        )
    else:
        _validate_metadata(template.metadata_contract, metadata_values, require_all=False)

    previous_status = document.status
    document.title = payload.title
    document.slug = payload.slug
    document.template_id = template.template_id
    document.metadata_values = metadata_values
    document.canvas_blocks = _normalize_blocks(payload.canvas_blocks)
    if previous_status == "EN_REVISION":
        document.status = "BORRADOR"
    document.updated_at = utc_now()
    db.commit()
    db.refresh(document)
    return document, was_published


def _contains_text(value: Any) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, dict):
        return any(_contains_text(item) for item in value.values())
    if isinstance(value, list):
        return any(_contains_text(item) for item in value)
    return False


def submit_review(db: Session, document_id: Any) -> Document:
    document = get_document(db, document_id)
    if document.status != "BORRADOR":
        raise DomainError(409, "Solo un documento en BORRADOR puede enviarse a revisión")
    has_text = any(
        block["block_type"] not in {"IMAGE", "DIVIDER"}
        and _contains_text(block.get("content_payload", {}))
        for block in document.canvas_blocks
    )
    if not has_text:
        raise DomainError(422, "canvas_blocks carece de contenido textual para revisar")
    document.status = "EN_REVISION"
    document.latest_review = None
    document.updated_at = utc_now()
    db.commit()
    db.refresh(document)
    return document


def apply_review_report(
    db: Session, document_id: Any, report: ReviewReportIn
) -> Document:
    document = get_document(db, document_id)
    if document.status != "EN_REVISION":
        raise DomainError(409, "El documento no está en EN_REVISION")
    document.latest_review = report.model_dump(mode="json")
    document.updated_at = utc_now()
    db.commit()
    db.refresh(document)
    return document


def publish_document(db: Session, document_id: Any) -> Document:
    document = get_document(db, document_id)
    if document.status not in {"BORRADOR", "EN_REVISION"}:
        raise DomainError(409, "Solo BORRADOR o EN_REVISION pueden publicarse")
    template = _get_template(db, document.template_id)
    _validate_metadata(template.metadata_contract, document.metadata_values, require_all=True)
    document.frozen_template = _frozen_copy(template)
    document.status = "PUBLICADO"
    document.published_at = utc_now()
    document.updated_at = utc_now()
    db.commit()
    db.refresh(document)
    return document


def archive_document(db: Session, document_id: Any) -> Document:
    document = get_document(db, document_id)
    if document.status != "PUBLICADO":
        raise DomainError(409, "Solo un documento PUBLICADO puede archivarse")
    document.status = "ARCHIVADO"
    document.updated_at = utc_now()
    db.commit()
    db.refresh(document)
    return document


def delete_document(db: Session, document_id: Any) -> None:
    document = get_document(db, document_id)
    if document.status in {"PUBLICADO", "ARCHIVADO"}:
        raise DomainError(409, "Un documento PUBLICADO o ARCHIVADO no puede eliminarse")
    db.delete(document)
    db.commit()


def ensure_preview_allowed(document: Document) -> None:
    if document.status == "ARCHIVADO":
        raise DomainError(409, "Un documento ARCHIVADO no admite previsualización editable")
    if document.status == "PUBLICADO" and (
        not document.frozen_template
        or not document.frozen_template["allow_published_edit"]
    ):
        raise DomainError(409, "La plantilla congelada no permite editar documentos publicados")


def apply_preview_delta(
    db: Session, document_id: Any, delta: PreviewDeltaIn
) -> tuple[Document, bool]:
    document = get_document(db, document_id)
    if not delta.delta_canvas_blocks and delta.delta_metadata_values is None:
        return document, False
    blocks = {block["block_id"]: deepcopy(block) for block in document.canvas_blocks}
    for incoming in delta.delta_canvas_blocks:
        block = incoming.model_dump(mode="json")
        block["block_id"] = block.get("block_id") or new_uuid7()
        blocks[block["block_id"]] = block

    metadata = deepcopy(document.metadata_values or {})
    if delta.delta_metadata_values is not None:
        metadata.update(delta.delta_metadata_values)
    payload = DocumentUpdate(
        title=document.title,
        slug=document.slug,
        template_id=document.template_id,
        metadata_values=metadata,
        canvas_blocks=sorted(blocks.values(), key=lambda block: block["order_index"]),
    )
    return update_document(db, document_id, payload)


def document_snapshot(document: Document) -> dict[str, Any]:
    return DocumentOut.model_validate(document).model_dump(mode="json")
