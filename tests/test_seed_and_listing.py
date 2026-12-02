from seed import seed_content


def test_seed_is_repeatable_and_public_filter_excludes_drafts(client):
    first = seed_content()
    assert first["documents_created"] == 3
    assert first["published"] == 2
    assert first["drafts"] == 1

    second = seed_content()
    assert second["documents_created"] == 0
    assert second["documents_skipped"] == 3

    published = client.get("/api/v1/documents?status=PUBLICADO&limit=100")
    assert published.status_code == 200
    assert len(published.json()["items"]) == 2
    assert all(item["status"] == "PUBLICADO" for item in published.json()["items"])
    assert all(item["content_type"] == "DEV_BLOG" for item in published.json()["items"])
    assert {item["slug"] for item in published.json()["items"]} == {
        "idempotencia-apis-reintentos-sin-duplicados",
        "cache-http-etag-validacion-condicional",
    }
    assert "carlos-alberto-lazaro-aguilar" not in {
        item["slug"] for item in published.json()["items"]
    }

    portfolio_templates = client.get("/api/v1/templates?target_type=LANDING_CV&limit=100")
    assert portfolio_templates.status_code == 200
    assert len(portfolio_templates.json()["items"]) == 1
    assert portfolio_templates.json()["items"][0]["allow_published_edit"] is True

    drafts = client.get("/api/v1/documents?status=BORRADOR&limit=100")
    assert len(drafts.json()["items"]) == 1
    assert drafts.json()["items"][0]["slug"] == "pruebas-contrato-cms-desacoplado"
