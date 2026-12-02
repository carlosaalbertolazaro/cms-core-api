# cms-core-api (`posts-api`)

Evolución de la API original del blog a un CMS editorial **API-first**. El núcleo administra plantillas, documentos por bloques, revisión externa, publicación con plantilla congelada, previsualización y métricas. No sirve el sitio público, no compila HTML por sí mismo ni almacena métricas.

## Ejecutar

Requiere Python 3.11 o superior.

```powershell
cd posts-api
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn main:app --reload --port 8080
```

- Swagger: <http://localhost:8080/docs>
- Health: <http://localhost:8080/health>
- Base de datos inicial: `posts.db` (SQLite). Al primer arranque se crea una plantilla `DEV_BLOG` por defecto para cumplir la invariante de existencia mínima.

Las variables disponibles están en `.env.example`. Para desarrollo se pueden cargar con el gestor de procesos o definir en la sesión de PowerShell; no se añadió una dependencia de carga automática de `.env`.

## Contrato `/api/v1`

| Operación | Endpoint | Resultado principal |
| --- | --- | --- |
| Crear plantilla | `POST /templates` | `201` |
| Listar plantillas | `GET /templates?target_type=&cursor=&limit=` | `200`, cursor |
| Actualizar plantilla | `PUT /templates/{template_id}` | `200` |
| Eliminar/reasignar plantilla | `DELETE /templates/{template_id}?fallback_template_id=` | `200` |
| Crear documento | `POST /documents` | `201`, `BORRADOR` |
| Duplicar y publicar | `POST /documents/{document_id}/duplicate` | `201` o `202`, copia `PUBLICADO` |
| Listar documentos | `GET /documents?status=&cursor=&limit=` | `200`, filtro por estado |
| Consultar documento | `GET /documents/{document_id}` | `200` |
| Editar lienzo/metadatos | `PUT /documents/{document_id}` | `200` o `202` |
| Previsualizar/editar | `GET /documents/{document_id}/live-preview` | WebSocket |
| Solicitar revisión | `POST /documents/{document_id}/submit-review` | `200` o `202` |
| Recibir dictamen | `POST /documents/{document_id}/review-report` | `200` |
| Publicar | `POST /documents/{document_id}/publish` | `200` o `202` |
| Archivar | `POST /documents/{document_id}/archive` | `200` |
| Eliminar borrador | `DELETE /documents/{document_id}` | `204` |
| Consultar métricas | `GET /documents/{document_id}/metrics?date_from=&date_to=` | `200`, `502` o `504` |

Los POST que mutan estado exigen la cabecera `Idempotency-Key`. Las respuestas exitosas se conservan durante 24 h (1 h para `submit-review`). Reutilizar la misma llave y cuerpo devuelve la respuesta original con `Idempotency-Replayed: true`; utilizarla con otro cuerpo devuelve `409`.

### Ejemplo mínimo

Primero consulta la plantilla por defecto:

```powershell
python -m httpie GET :8080/api/v1/templates
```

Después crea un documento, sustituyendo el UUID de la plantilla:

```powershell
python -m httpie POST :8080/api/v1/documents `
  Idempotency-Key:demo-documento-001 `
  title="Arquitectura de APIs" `
  slug=arquitectura-apis `
  content_type=DEV_BLOG `
  template_id="UUIDV7_DE_LA_PLANTILLA" `
  metadata_values:='{"reading_time": 8}' `
  canvas_blocks:='[{"block_type":"PARAGRAPH","order_index":1,"content_payload":{"text":"Contrato antes que interfaz."}}]'
```

`block_id`, `document_id` y `report_id` usan UUIDv7. `order_index` debe ser secuencial desde 1. Los tipos de contenido son `DEV_BLOG`, `LANDING_CV` y `LANDING_PRODUCT`; los tipos de bloque y metadatos quedan documentados en Swagger.

## Ciclo editorial e invariantes

- `BORRADOR → EN_REVISION → PUBLICADO → ARCHIVADO`; editar durante `EN_REVISION` regresa el documento a `BORRADOR`.
- Publicar exige todos los metadatos obligatorios y copia `layout_structure`, `metadata_contract` y `allow_published_edit` en `frozen_template`.
- Un documento publicado solo se edita si su plantilla congelada lo permite. `ARCHIVADO` es terminal e inmutable.
- Los documentos publicados o archivados no se pueden eliminar.
- Siempre existe exactamente una plantilla por defecto y al menos una plantilla. `target_type` y `allow_published_edit` son inmutables.
- Al eliminar una plantilla, solo los documentos en `BORRADOR` y `EN_REVISION` se reasignan. Los publicados conservan su instantánea congelada.

### Duplicar sin alterar el original

`POST /documents/{document_id}/duplicate` acepta `title` y un `slug` nuevo. Puede copiar borradores, documentos en revisión, publicados o archivados sin cambiar el estado del original. La copia recibe UUID y `block_id` nuevos, no hereda el dictamen ni la fecha del original y se publica mediante las mismas validaciones del flujo editorial. Después solicita una sincronización completa para actualizar también el índice de Publicaciones. Requiere `Idempotency-Key`; un `202` confirma la publicación, pero la sincronización externa todavía está pendiente.

## Servicios vecinos

| Variable | Consumidor | Comportamiento |
| --- | --- | --- |
| `STATIC_GENERATOR_URL` | `static-sites-generator`, por defecto `:8001` | Publicar/editar envía una instantánea a `POST /api/v1/pages`. `201` equivale a compilación completada; `202` o indisponibilidad mantiene el documento publicado y la API responde `202`. Un `202` no garantiza que exista ya el artefacto. |
| `REVIEW_AGENT_URL` | Agente de revisión | Si está configurado, recibe `POST {"document": {...}}`. Sin agente, timeout o dictamen inválido, el documento queda `EN_REVISION` y se responde `202`; nunca se inventan hallazgos. El agente puede responder mediante `review-report`. |
| `CMS_VIEW_RENDER_URL` | `cms-view` | Si está configurado, recibe snapshots para renderizar. Sin endpoint, WebSocket devuelve `render_status: renderer_not_configured` y el snapshot; el núcleo no finge HTML renderizado. |
| `METRICS_SERVICE_URL` | `metrics-navigation`, por defecto `:8000` | Pasamanos sin caché hacia `GET /api/v1/documents/{id}/metrics`, timeout de 15 s. No guarda cifras localmente. |

El WebSocket envía un latido cada 30 segundos, acepta deltas de bloques/metadatos, valida las mismas reglas de edición y reenvía el resultado a las conexiones de la sesión. La reconexión automática corresponde al cliente. Las sesiones son en memoria: para varias réplicas del API se necesita un broker compartido.

## Seed de desarrollo

```powershell
.\.venv\Scripts\python.exe -m seed
```

El seed es repetible e inserta las plantillas Studio de bitácora y portafolio, dos artículos técnicos publicados y un borrador sobre pruebas de contrato. No incluye documentos personales ni archivados. La plantilla de portafolio permite editar la página principal publicada y exige `site_role=homepage` para identificarla. No se generan métricas ni dictámenes ficticios y no se disparan compilaciones. El generador estático consume después los documentos publicados.

## Pruebas

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

Las pruebas usan `test_posts.db` y la eliminan al finalizar; no modifican `posts.db`.

## Compatibilidad

Los endpoints iniciales `/borradores` y `/posts` siguen disponibles para el blog original. Son una API heredada independiente: las nuevas garantías editoriales aplican a `/api/v1/documents`, no convierten ni migran silenciosamente los registros antiguos.
