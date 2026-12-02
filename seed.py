"""Seed idempotente con contenido editorial realista para desarrollo y demostraciones."""

import json

from cms_service import (
    create_document,
    create_template,
    ensure_template_invariants,
    publish_document,
)
from database import Base, SessionLocal, engine
from models import Document, Template
from schemas import DocumentCreate, TemplateCreate


SEED_TEMPLATE_NAME = "Studio Bitácora Técnica"
SEED_PORTFOLIO_TEMPLATE_NAME = "Studio Portafolio Personal"
SEED_PORTFOLIO_METADATA_KEYS = (
    "site_role",
    "full_name",
    "greeting",
    "headline",
    "institution",
    "program",
    "profile_image",
    "profile_alt",
    "contact_intro",
    "footer",
)

SEED_DOCUMENTS = [
    {
        "title": "Idempotencia en APIs: reintentos sin efectos duplicados",
        "slug": "idempotencia-apis-reintentos-sin-duplicados",
        "status": "PUBLICADO",
        "metadata_values": {"reading_time": 7, "canonical_tag": "arquitectura-api"},
        "canvas_blocks": [
            {
                "block_type": "PARAGRAPH",
                "order_index": 1,
                "content_payload": {
                    "text": "Un reintento no debería crear dos cargos, dos pedidos ni dos publicaciones. La idempotencia convierte una operación insegura de red en una operación repetible sin duplicar sus efectos."
                },
            },
            {
                "block_type": "HEADING",
                "order_index": 2,
                "content_payload": {"text": "Una llave, una operación, una respuesta"},
            },
            {
                "block_type": "PARAGRAPH",
                "order_index": 3,
                "content_payload": {
                    "text": "El cliente genera una Idempotency-Key por intención de escritura. El servidor conserva la respuesta asociada a esa llave y al cuerpo original; si llega el mismo par, devuelve exactamente el resultado anterior."
                },
            },
            {
                "block_type": "CODE",
                "order_index": 4,
                "content_payload": {
                    "language": "http",
                    "code": "POST /api/v1/documents HTTP/1.1\nIdempotency-Key: 8c6b78f2-8d0d-4b2b-992a-9e3dd340f20a\nContent-Type: application/json\n\n{\"title\":\"Arquitectura de APIs\",\"slug\":\"arquitectura-apis\"}"
                },
            },
            {
                "block_type": "LIST",
                "order_index": 5,
                "content_payload": {
                    "items": [
                        "La misma llave y el mismo cuerpo permiten repetir la respuesta.",
                        "La misma llave con otro cuerpo debe rechazarse con 409 Conflict.",
                        "Los errores de validación no deben quedar guardados como éxitos.",
                    ]
                },
            },
        ],
    },
    {
        "title": "Caché HTTP con ETag y validación condicional",
        "slug": "cache-http-etag-validacion-condicional",
        "status": "PUBLICADO",
        "metadata_values": {"reading_time": 6, "canonical_tag": "rendimiento-web"},
        "canvas_blocks": [
            {
                "block_type": "PARAGRAPH",
                "order_index": 1,
                "content_payload": {
                    "text": "Una respuesta 200 no siempre necesita transferir nuevamente toda la representación. Con ETag, el cliente puede demostrar qué versión posee y el servidor puede responder 304 cuando esa versión sigue vigente."
                },
            },
            {
                "block_type": "HEADING",
                "order_index": 2,
                "content_payload": {"text": "El ciclo de revalidación"},
            },
            {
                "block_type": "PARAGRAPH",
                "order_index": 3,
                "content_payload": {
                    "text": "Primero el servidor entrega Cache-Control y un identificador ETag. Después el navegador envía If-None-Match. Si el identificador coincide, intercambiar cabeceras es suficiente y se evita el cuerpo de la respuesta."
                },
            },
            {
                "block_type": "CODE",
                "order_index": 4,
                "content_payload": {
                    "language": "http",
                    "code": "GET /api/v1/documents/0192a3b4-c5d6-7e8f-9a0b-1c2d3e4f5a6b HTTP/1.1\nIf-None-Match: \"revision-18\"\n\nHTTP/1.1 304 Not Modified\nETag: \"revision-18\"\nCache-Control: public, max-age=60, must-revalidate"
                },
            },
            {
                "block_type": "CALLOUT",
                "order_index": 5,
                "content_payload": {
                    "title": "Cacheabilidad y privacidad",
                    "text": "No reutilices una respuesta privada entre usuarios. Define Vary y las directrices de caché según la información que realmente cambia la representación."
                },
            },
        ],
    },
    {
        "title": "Pruebas de contrato para un CMS desacoplado",
        "slug": "pruebas-contrato-cms-desacoplado",
        "status": "BORRADOR",
        "metadata_values": {"reading_time": 5, "canonical_tag": "pruebas"},
        "canvas_blocks": [
            {
                "block_type": "PARAGRAPH",
                "order_index": 1,
                "content_payload": {
                    "text": "Una prueba de contrato comprueba que productor y consumidor siguen compartiendo nombres, tipos, estados y códigos de error. No sustituye a las pruebas end-to-end: detecta antes la deriva del contrato."
                },
            },
            {
                "block_type": "HEADING",
                "order_index": 2,
                "content_payload": {"text": "Casos que deben permanecer fijos"},
            },
            {
                "block_type": "LIST",
                "order_index": 3,
                "content_payload": {
                    "items": [
                        "Un documento archivado no admite edición ni eliminación.",
                        "Publicar congela la plantilla utilizada en ese momento.",
                        "Métricas conserva la fuente de verdad y el CMS no duplica sus cifras.",
                    ]
                },
            },
        ],
    },
]


def seed_content() -> dict[str, int]:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    created_documents = 0
    skipped_documents = 0
    try:
        ensure_template_invariants(db)
        template = db.query(Template).filter(Template.name == SEED_TEMPLATE_NAME).first()
        if template is None:
            template = create_template(
                db,
                TemplateCreate(
                    name=SEED_TEMPLATE_NAME,
                    target_type="DEV_BLOG",
                    is_default=True,
                    allow_published_edit=False,
                    metadata_contract=[
                        {
                            "field_key": "reading_time",
                            "expected_type": "INT",
                            "is_required": True,
                        },
                        {
                            "field_key": "canonical_tag",
                            "expected_type": "STRING",
                            "is_required": True,
                        },
                    ],
                    layout_structure={
                        "theme": "studio",
                        "regions": ["publication_header", "main_canvas", "publication_footer"],
                    },
                ),
            )

        portfolio_template = db.query(Template).filter(
            Template.name == SEED_PORTFOLIO_TEMPLATE_NAME
        ).first()
        if portfolio_template is None:
            portfolio_template = create_template(
                db,
                TemplateCreate(
                    name=SEED_PORTFOLIO_TEMPLATE_NAME,
                    target_type="LANDING_CV",
                    is_default=False,
                    allow_published_edit=True,
                    metadata_contract=[
                        {
                            "field_key": key,
                            "expected_type": "STRING",
                            "is_required": True,
                        }
                        for key in SEED_PORTFOLIO_METADATA_KEYS
                    ],
                    layout_structure={
                        "theme": "studio",
                        "site_role": "homepage",
                        "regions": [
                            "publication_header",
                            "profile",
                            "languages",
                            "projects",
                            "events",
                            "certifications",
                            "contact",
                            "publication_footer",
                        ],
                        "navigation": [
                            {"label": "Sobre mí", "href": "#sobre-mi"},
                            {"label": "Lenguajes", "href": "#lenguajes"},
                            {"label": "Proyectos", "href": "#proyectos"},
                            {"label": "Eventos", "href": "#eventos"},
                            {"label": "Certificaciones", "href": "#certificaciones"},
                            {"label": "Contacto", "href": "#contacto"},
                            {"label": "Publicaciones", "href": "#publicaciones"},
                        ],
                    },
                ),
            )

        for seed_document in SEED_DOCUMENTS:
            if db.query(Document).filter(Document.slug == seed_document["slug"]).first():
                skipped_documents += 1
                continue
            payload = DocumentCreate(
                title=seed_document["title"],
                slug=seed_document["slug"],
                content_type="DEV_BLOG",
                template_id=template.template_id,
                metadata_values=seed_document["metadata_values"],
                canvas_blocks=seed_document["canvas_blocks"],
            )
            document = create_document(db, payload)
            if seed_document["status"] == "PUBLICADO":
                publish_document(db, document.document_id)
            created_documents += 1

        return {
            "templates": db.query(Template).count(),
            "documents_created": created_documents,
            "documents_skipped": skipped_documents,
            "published": db.query(Document).filter(Document.status == "PUBLICADO").count(),
            "drafts": db.query(Document).filter(Document.status == "BORRADOR").count(),
        }
    finally:
        db.close()


if __name__ == "__main__":
    print(json.dumps(seed_content(), ensure_ascii=False, indent=2))
