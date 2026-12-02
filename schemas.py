from datetime import datetime, timezone
from enum import Enum
from typing import Annotated, Any, Optional
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    field_validator,
)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _serialize_utc(value: datetime) -> str:
    return _as_utc(value).isoformat().replace("+00:00", "Z")


def _validate_uuid7(value: UUID) -> UUID:
    if value.version != 7:
        raise ValueError("debe ser un UUIDv7")
    return value


UUIDv7 = Annotated[UUID, AfterValidator(_validate_uuid7)]
UtcDateTime = Annotated[
    datetime,
    AfterValidator(_as_utc),
    PlainSerializer(_serialize_utc, return_type=str),
]


class ContentType(str, Enum):
    DEV_BLOG = "DEV_BLOG"
    LANDING_CV = "LANDING_CV"
    LANDING_PRODUCT = "LANDING_PRODUCT"


class DocumentStatus(str, Enum):
    BORRADOR = "BORRADOR"
    EN_REVISION = "EN_REVISION"
    PUBLICADO = "PUBLICADO"
    ARCHIVADO = "ARCHIVADO"


class BlockType(str, Enum):
    HEADING = "HEADING"
    PARAGRAPH = "PARAGRAPH"
    CODE = "CODE"
    IMAGE = "IMAGE"
    QUOTE = "QUOTE"
    LIST = "LIST"
    CALLOUT = "CALLOUT"
    DIVIDER = "DIVIDER"
    H2 = "H2"
    H3 = "H3"


class ExpectedType(str, Enum):
    INT = "INT"
    STRING = "STRING"
    BOOLEAN = "BOOLEAN"


class ContractInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MetadataContractField(ContractInput):
    field_key: str = Field(min_length=1, max_length=100)
    expected_type: ExpectedType
    is_required: bool


class TemplateCreate(ContractInput):
    name: str = Field(min_length=5, max_length=200)
    target_type: ContentType
    is_default: bool = False
    allow_published_edit: bool = False
    metadata_contract: list[MetadataContractField] = Field(min_length=1)
    layout_structure: dict[str, Any]

    @field_validator("name")
    @classmethod
    def non_blank_name(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 5:
            raise ValueError("el nombre debe tener al menos 5 caracteres útiles")
        return value

    @field_validator("metadata_contract")
    @classmethod
    def unique_contract_keys(cls, value: list[MetadataContractField]):
        keys = [field.field_key for field in value]
        if len(keys) != len(set(keys)):
            raise ValueError("metadata_contract no admite field_key duplicados")
        return value


class TemplateCreateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    template_id: UUID
    name: str
    target_type: ContentType
    is_default: bool
    allow_published_edit: bool
    created_at: UtcDateTime


class TemplateListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    template_id: UUID
    name: str
    target_type: ContentType
    is_default: bool
    allow_published_edit: bool
    metadata_contract: list[MetadataContractField]
    layout_structure: dict[str, Any]


class TemplateListOut(BaseModel):
    items: list[TemplateListItem]
    next_cursor: Optional[str] = None


class TemplateUpdate(ContractInput):
    name: str = Field(min_length=5, max_length=200)
    is_default: bool
    metadata_contract: list[MetadataContractField] = Field(min_length=1)
    layout_structure: dict[str, Any]
    # Se declaran para distinguir un intento de mutación inmutable (409) de un campo inválido.
    target_type: Optional[ContentType] = None
    allow_published_edit: Optional[bool] = None

    @field_validator("name")
    @classmethod
    def non_blank_update_name(cls, value: str) -> str:
        return TemplateCreate.non_blank_name(value)

    @field_validator("metadata_contract")
    @classmethod
    def unique_update_contract_keys(cls, value: list[MetadataContractField]):
        return TemplateCreate.unique_contract_keys(value)


class TemplateUpdateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    template_id: UUID
    name: str
    is_default: bool
    metadata_contract: list[MetadataContractField]
    layout_structure: dict[str, Any]


class TemplateDeleteOut(BaseModel):
    deleted_template_id: UUID
    reassigned_drafts_count: int = Field(ge=0)
    active_fallback_template_id: UUID


class CanvasBlockIn(ContractInput):
    block_id: Optional[UUIDv7] = None
    block_type: BlockType
    order_index: int = Field(ge=1)
    content_payload: dict[str, Any]
    style_config: Optional[dict[str, Any]] = None


class CanvasBlockOut(BaseModel):
    block_id: UUID
    block_type: BlockType
    order_index: int = Field(ge=1)
    content_payload: dict[str, Any]
    style_config: Optional[dict[str, Any]] = None


class DocumentCreate(ContractInput):
    title: str = Field(min_length=5, max_length=200)
    slug: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=200)
    content_type: ContentType
    template_id: UUIDv7
    metadata_values: Optional[dict[str, Any]] = None
    canvas_blocks: list[CanvasBlockIn] = Field(min_length=1)


class DocumentCreateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    document_id: UUID
    status: DocumentStatus
    slug: str
    template_id: UUID
    updated_at: UtcDateTime


class DocumentListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    document_id: UUID
    title: str
    slug: str
    content_type: ContentType
    status: DocumentStatus
    template_id: UUID
    updated_at: UtcDateTime
    published_at: Optional[UtcDateTime] = None


class DocumentListOut(BaseModel):
    items: list[DocumentListItem]
    next_cursor: Optional[str] = None


class DocumentUpdate(ContractInput):
    title: str = Field(min_length=5, max_length=200)
    slug: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=200)
    template_id: Optional[UUIDv7] = None
    metadata_values: Optional[dict[str, Any]] = None
    canvas_blocks: list[CanvasBlockIn] = Field(min_length=1)


class DocumentDuplicateIn(ContractInput):
    title: str = Field(min_length=5, max_length=200)
    slug: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=200)
    template_id: Optional[UUIDv7] = None
    metadata_values: Optional[dict[str, Any]] = None
    canvas_blocks: Optional[list[CanvasBlockIn]] = Field(default=None, min_length=1)


class DocumentMutationOut(BaseModel):
    document_id: UUID
    status: DocumentStatus
    updated_at: UtcDateTime
    recompilation_triggered: bool


class ReviewFinding(ContractInput):
    line: Optional[int] = Field(default=None, ge=1)
    issue: str = Field(min_length=1)


class LatestReview(BaseModel):
    report_id: UUID
    findings: list[ReviewFinding]
    audited_at: UtcDateTime


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    document_id: UUID
    title: str
    slug: str
    content_type: ContentType
    status: DocumentStatus
    template_id: UUID
    frozen_template: Optional[dict[str, Any]] = None
    metadata_values: Optional[dict[str, Any]] = None
    canvas_blocks: list[CanvasBlockOut]
    latest_review: Optional[LatestReview] = None
    updated_at: UtcDateTime
    published_at: Optional[UtcDateTime] = None


class ReviewReportIn(ContractInput):
    report_id: UUIDv7
    findings: list[ReviewFinding]
    audited_at: UtcDateTime


class ReviewSubmitOut(BaseModel):
    document_id: UUID
    status: DocumentStatus
    latest_review: Optional[LatestReview] = None


class ReviewReportOut(BaseModel):
    document_id: UUID
    status: DocumentStatus
    report_id: UUID
    updated_at: UtcDateTime


class PublishIn(ContractInput):
    override_review_warnings: bool = False


class PublishOut(BaseModel):
    document_id: UUID
    status: DocumentStatus
    frozen_template: dict[str, Any]
    published_at: UtcDateTime


class ArchiveOut(BaseModel):
    document_id: UUID
    status: DocumentStatus
    updated_at: UtcDateTime


class MetricsOut(ContractInput):
    document_id: UUID
    metric_reference_id: str
    views_total: int = Field(ge=0)
    unique_visitors: int = Field(ge=0)
    avg_dwell_time_sec: int = Field(ge=0)
    bounce_rate_bp: int = Field(ge=0, le=10000)
    conversion_rate_bp: int = Field(ge=0, le=10000)
    ad_impressions: int = Field(ge=0)
    post_lifecycle_stage: str


class PreviewDeltaIn(ContractInput):
    session_id: UUIDv7
    delta_canvas_blocks: list[CanvasBlockIn] = Field(default_factory=list)
    delta_metadata_values: Optional[dict[str, Any]] = None


# --- Esquemas heredados de /borradores y /posts ---
class BorradorBase(BaseModel):
    titulo: str
    contenido: str
    categoria: Optional[str] = None


class BorradorCreate(BorradorBase):
    pass


class BorradorUpdate(BaseModel):
    titulo: Optional[str] = None
    contenido: Optional[str] = None
    categoria: Optional[str] = None


class BorradorOut(BorradorBase):
    id: int
    fecha_creacion: datetime
    estado: str

    model_config = ConfigDict(from_attributes=True)


class PostBase(BaseModel):
    titulo: str
    contenido: str
    categoria: Optional[str] = None


class PostCreate(PostBase):
    pass


class PostOut(PostBase):
    id: int
    fecha_publicacion: datetime
    slug: str
    estado: str

    model_config = ConfigDict(from_attributes=True)
