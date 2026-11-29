from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.sql import func

from database import Base
from domain import utc_now


class Template(Base):
    __tablename__ = "templates"

    template_id = Column(String(36), primary_key=True, index=True)
    name = Column(String(200), nullable=False, unique=True)
    target_type = Column(String(50), nullable=False)
    is_default = Column(Boolean, default=False, nullable=False)
    allow_published_edit = Column(Boolean, default=False, nullable=False)
    metadata_contract = Column(JSON, nullable=False)
    layout_structure = Column(JSON, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)


class Document(Base):
    __tablename__ = "documents"

    document_id = Column(String(36), primary_key=True, index=True)
    slug = Column(String(200), unique=True, nullable=False, index=True)
    title = Column(String(200), nullable=False)
    content_type = Column(String(50), nullable=False)
    status = Column(String(30), default="BORRADOR", nullable=False)
    template_id = Column(String(36), nullable=False)
    frozen_template = Column(JSON, nullable=True)
    metadata_values = Column(JSON, nullable=True)
    canvas_blocks = Column(JSON, nullable=False)
    latest_review = Column(JSON, nullable=True)
    updated_at = Column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )
    published_at = Column(DateTime(timezone=True), nullable=True)


class IdempotencyRecord(Base):
    """Respuestas persistidas para reintentos seguros de operaciones POST."""

    __tablename__ = "idempotency_records"
    __table_args__ = (
        UniqueConstraint("operation", "idempotency_key", name="uq_idempotency_operation_key"),
        Index("ix_idempotency_expires_at", "expires_at"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    operation = Column(String(300), nullable=False)
    idempotency_key = Column(String(255), nullable=False)
    request_hash = Column(String(64), nullable=False)
    response_status = Column(Integer, nullable=False)
    response_body = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)


# Modelos de la versión inicial. Se conservan para no romper /borradores y /posts.
class Borrador(Base):
    __tablename__ = "borradores"

    id = Column(Integer, primary_key=True, index=True)
    titulo = Column(String(200), nullable=False)
    contenido = Column(Text, nullable=False)
    categoria = Column(String(50), nullable=True)
    fecha_creacion = Column(DateTime(timezone=True), server_default=func.now())
    estado = Column(String(20), default="BORRADOR", nullable=False)


class Post(Base):
    __tablename__ = "posts"

    id = Column(Integer, primary_key=True, index=True)
    titulo = Column(String(200), nullable=False)
    contenido = Column(Text, nullable=False)
    categoria = Column(String(50), nullable=True)
    fecha_publicacion = Column(DateTime(timezone=True), server_default=func.now())
    slug = Column(String(200), unique=True, nullable=False, index=True)
    estado = Column(String(20), default="PUBLICADO", nullable=False)
