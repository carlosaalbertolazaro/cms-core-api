# API repository structure

This directory is **repository-ready as the standalone `posts-api` repository**. It contains no frontend `CSS`, `Img`, `js`, React source, or generated site output.

```text
posts-api repository root/
├── main.py                 # FastAPI app, routes, WebSocket, lifespan, CORS
├── cms_service.py          # editorial domain and persistence transactions
├── schemas.py              # Pydantic contracts, UUIDv7, enums
├── models.py               # SQLAlchemy models
├── database.py             # engine and sessions; CMS_DATABASE_URL
├── domain.py               # UTC + UUIDv7
├── idempotency.py          # persistent Idempotency-Key middleware
├── integrations.py         # static generator + review + metrics + preview
├── crud.py                 # legacy /borradores and /posts only
├── seed.py                 # idempotent technical seed + templates
├── requirements.txt
├── requirements-dev.txt
├── .env.example            # no real .env committed
├── .gitignore              # .venv, caches, *.db, .env
├── posts.db                # local generated SQLite; ignored by Git
├── tests/                  # isolated test_posts.db; tests never use posts.db
├── README.md
└── STRUCTURE.md
```

SQLite `posts.db` is created at runtime and ignored; run `seed.py` to initialize it. For another database set `CMS_DATABASE_URL`. The API origin is `http://localhost:8080`, `/api/v1`, `/docs`, `/health`. Configure `CORS_ORIGINS`, `STATIC_GENERATOR_URL`, `REVIEW_AGENT_URL`, `CMS_VIEW_RENDER_URL`, and `METRICS_SERVICE_URL` as needed. No frontend package files or static HTML belong in this repository.
