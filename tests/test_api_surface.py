from app.main import app


def test_openapi_contains_production_routes():
    schema = app.openapi()
    paths = schema.get("paths", {})

    required = {
        "/health",
        "/ready",
        "/api/v1/auth/login",
        "/api/v1/auth/logout",
        "/api/v1/auth/logout-all",
        "/api/v1/clients",
        "/api/v1/clients/{client_id}",
        "/api/v1/sessions/{session_id}/messages",
        "/api/v1/sessions/{session_id}/intent-decisions",
        "/api/v1/documents/{document_id}/chunks",
    }

    missing = required - set(paths.keys())
    assert not missing, f"Missing OpenAPI paths: {sorted(missing)}"
