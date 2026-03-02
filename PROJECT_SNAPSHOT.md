# Project Snapshot

Generated on: 2026-03-02T11:17:03Z

## 1) Full folder and file tree (`find . -print | sort`)
```text
.
./'
./.dockerignore
./.env
./.env.example
./.git
./.git/FETCH_HEAD
./.git/HEAD
./.git/branches
./.git/config
./.git/description
./.git/hooks
./.git/hooks/applypatch-msg.sample
./.git/hooks/commit-msg.sample
./.git/hooks/fsmonitor-watchman.sample
./.git/hooks/post-update.sample
./.git/hooks/pre-applypatch.sample
./.git/hooks/pre-commit.sample
./.git/hooks/pre-merge-commit.sample
./.git/hooks/pre-push.sample
./.git/hooks/pre-rebase.sample
./.git/hooks/pre-receive.sample
./.git/hooks/prepare-commit-msg.sample
./.git/hooks/push-to-checkout.sample
./.git/hooks/sendemail-validate.sample
./.git/hooks/update.sample
./.git/index
./.git/info
./.git/info/exclude
./.git/logs
./.git/logs/HEAD
./.git/logs/refs
./.git/logs/refs/heads
./.git/logs/refs/heads/work
./.git/logs/refs/remotes
./.git/objects
./.git/objects/0b
./.git/objects/0b/da752893f1350ebb7cea763f060ecee446c4f0
./.git/objects/10
./.git/objects/10/76022788e789406d00736375debcf698ade76c
./.git/objects/1c
./.git/objects/1c/875e024d7208f533473f5ea696ee8d9494457d
./.git/objects/1f
./.git/objects/1f/33e9fcbbd61d171d28d3c8fc0bd1e95af19cbb
./.git/objects/25
./.git/objects/25/59183c32f56341ac9da3557b6cb1f54402017a
./.git/objects/36
./.git/objects/36/9543556d488237ce449d32f9acdbfb104d3b4f
./.git/objects/48
./.git/objects/48/2d29f0c1d64350c67d0aec09687a0181988fb5
./.git/objects/56
./.git/objects/56/1c7896e4245caac74fefd0704ccdfc83411cec
./.git/objects/62
./.git/objects/62/61f930ad64f84f7c9a3181c23c62497e626ffb
./.git/objects/64
./.git/objects/64/978c7b875ffb681aa27c18d2f3000d4c9b4304
./.git/objects/73
./.git/objects/73/28996b72e92488086d16bdf3e3202c52c6abe4
./.git/objects/90
./.git/objects/90/93f3db6c6ed5378a01a1959021a019194dc4fe
./.git/objects/9b
./.git/objects/9b/39ac4e36e0ca89f68c2c73c92a280377526a6f
./.git/objects/9e
./.git/objects/9e/908e5347940063458c74518dda96c91a6bffcc
./.git/objects/a2
./.git/objects/a2/bad1ed50b414876d74c19a31b5cb8817f2121d
./.git/objects/a5
./.git/objects/a5/38214b1b55b78fdd6f29c4831f3cf7aa7f16e3
./.git/objects/a5/a99d769a3030ff2746495ec1a5410c28bf3ede
./.git/objects/a7
./.git/objects/a7/57b3ef07bd1431cb68cb9224580225be63ed77
./.git/objects/a9
./.git/objects/a9/df5383d62ec141a2bb825c6a3f8c0260235fc1
./.git/objects/d8
./.git/objects/d8/a22d207bcb1020ac1c5148e31887021223ef2e
./.git/objects/e6
./.git/objects/e6/7d4c55aa51c5ffc2b31d1ac2b360040df20e6f
./.git/objects/f7
./.git/objects/f7/373bb1c192670fbccbd3dc995b97baebef78e2
./.git/objects/f9
./.git/objects/f9/6663c3ada1fb737d71cbb510bf20f52df14d7b
./.git/objects/fb
./.git/objects/fb/c018cd18dcb515943c07da150096572a19c180
./.git/objects/fc
./.git/objects/fc/54be56d43ad4bcd480314e6079dcfcb3901370
./.git/objects/info
./.git/objects/pack
./.git/objects/pack/pack-8005ef6473995471be053e0b022317eba5729cc8.idx
./.git/objects/pack/pack-8005ef6473995471be053e0b022317eba5729cc8.pack
./.git/objects/pack/pack-8005ef6473995471be053e0b022317eba5729cc8.rev
./.git/packed-refs
./.git/refs
./.git/refs/heads
./.git/refs/heads/work
./.git/refs/remotes
./.git/refs/tags
./.gitignore
./.idea
./.idea/.gitignore
./.idea/ai-lead-agent.iml
./.idea/inspectionProfiles
./.idea/inspectionProfiles/Project_Default.xml
./.idea/inspectionProfiles/profiles_settings.xml
./.idea/modules.xml
./.idea/vcs.xml
./.pytest_cache
./.pytest_cache/.gitignore
./.pytest_cache/CACHEDIR.TAG
./.pytest_cache/README.md
./.pytest_cache/v
./.pytest_cache/v/cache
./.pytest_cache/v/cache/nodeids
./.pytest_cache/v/cache/stepwise
./AUDIT_PRODUCTION_READINESS.md
./CLAUDE.md
./PROJECT_AUDIT.md
./PROJECT_SNAPSHOT.md
./README.md
./ai_lead_agent.egg-info
./ai_lead_agent.egg-info/PKG-INFO
./ai_lead_agent.egg-info/SOURCES.txt
./ai_lead_agent.egg-info/dependency_links.txt
./ai_lead_agent.egg-info/top_level.txt
./alembic
./alembic.ini
./alembic/__pycache__
./alembic/__pycache__/env.cpython-310.pyc
./alembic/env.py
./alembic/script.py.mako
./alembic/versions
./alembic/versions/83dee705eab8_initial_production_schema.py
./app
./app/__init__.py
./app/__pycache__
./app/__pycache__/__init__.cpython-310.pyc
./app/__pycache__/main.cpython-310.pyc
./app/agents
./app/agents/__init__.py
./app/agents/__pycache__
./app/agents/__pycache__/__init__.cpython-310.pyc
./app/agents/__pycache__/intent.cpython-310.pyc
./app/agents/__pycache__/lead_fsm.cpython-310.pyc
./app/agents/__pycache__/orchestrator.cpython-310.pyc
./app/agents/__pycache__/prompts.cpython-310.pyc
./app/agents/intent.py
./app/agents/lead_fsm.py
./app/agents/orchestrator.py
./app/agents/prompts.py
./app/agents/tools.py
./app/core
./app/core/__init__.py
./app/core/__pycache__
./app/core/__pycache__/__init__.cpython-310.pyc
./app/core/__pycache__/config.cpython-310.pyc
./app/core/__pycache__/dependencies.cpython-310.pyc
./app/core/__pycache__/logging.cpython-310.pyc
./app/core/__pycache__/security.cpython-310.pyc
./app/core/config.py
./app/core/dependencies.py
./app/core/logging.py
./app/core/security.py
./app/db
./app/db/__init__.py
./app/db/__pycache__
./app/db/__pycache__/__init__.cpython-310.pyc
./app/db/__pycache__/models.cpython-310.pyc
./app/db/__pycache__/session.cpython-310.pyc
./app/db/models.py
./app/db/session.py
./app/main.py
./app/rag
./app/rag/__init__.py
./app/rag/__pycache__
./app/rag/__pycache__/__init__.cpython-310.pyc
./app/rag/__pycache__/embeddings.cpython-310.pyc
./app/rag/__pycache__/ingestion.cpython-310.pyc
./app/rag/__pycache__/retriever.cpython-310.pyc
./app/rag/__pycache__/vector_store.cpython-310.pyc
./app/rag/embeddings.py
./app/rag/ingestion.py
./app/rag/retriever.py
./app/rag/vector_store.py
./app/routers
./app/routers/__init__.py
./app/routers/__pycache__
./app/routers/__pycache__/__init__.cpython-310.pyc
./app/routers/__pycache__/analytics.cpython-310.pyc
./app/routers/__pycache__/auth.cpython-310.pyc
./app/routers/__pycache__/chat.cpython-310.pyc
./app/routers/__pycache__/clients.cpython-310.pyc
./app/routers/__pycache__/documents.cpython-310.pyc
./app/routers/__pycache__/leads.cpython-310.pyc
./app/routers/__pycache__/notifications.cpython-310.pyc
./app/routers/__pycache__/sessions.cpython-310.pyc
./app/routers/__pycache__/webhooks.cpython-310.pyc
./app/routers/analytics.py
./app/routers/auth.py
./app/routers/chat.py
./app/routers/clients.py
./app/routers/documents.py
./app/routers/leads.py
./app/routers/notifications.py
./app/routers/sessions.py
./app/routers/webhooks.py
./app/schemas
./app/schemas/__init__.py
./app/schemas/__pycache__
./app/schemas/__pycache__/__init__.cpython-310.pyc
./app/schemas/__pycache__/analytics.cpython-310.pyc
./app/schemas/__pycache__/auth.cpython-310.pyc
./app/schemas/__pycache__/chat.cpython-310.pyc
./app/schemas/__pycache__/client.cpython-310.pyc
./app/schemas/__pycache__/document.cpython-310.pyc
./app/schemas/__pycache__/lead.cpython-310.pyc
./app/schemas/__pycache__/notification.cpython-310.pyc
./app/schemas/__pycache__/observability.cpython-310.pyc
./app/schemas/analytics.py
./app/schemas/auth.py
./app/schemas/chat.py
./app/schemas/client.py
./app/schemas/document.py
./app/schemas/lead.py
./app/schemas/notification.py
./app/schemas/observability.py
./app/schemas/user.py
./app/services
./app/services/__init__.py
./app/services/__pycache__
./app/services/__pycache__/__init__.cpython-310.pyc
./app/services/__pycache__/document_store.cpython-310.pyc
./app/services/__pycache__/fsm.cpython-310.pyc
./app/services/__pycache__/ingestion.cpython-310.pyc
./app/services/__pycache__/llm.cpython-310.pyc
./app/services/__pycache__/notification.cpython-310.pyc
./app/services/__pycache__/orchestrator.cpython-310.pyc
./app/services/__pycache__/retriever.cpython-310.pyc
./app/services/document_store.py
./app/services/fsm.py
./app/services/ingestion.py
./app/services/llm.py
./app/services/notification.py
./app/services/orchestrator.py
./app/services/retriever.py
./app/services/whatsapp.py
./app/utils
./app/utils/__init__.py
./app/utils/__pycache__
./app/utils/__pycache__/__init__.cpython-310.pyc
./app/utils/__pycache__/chunking.cpython-310.pyc
./app/utils/__pycache__/text.cpython-310.pyc
./app/utils/chunking.py
./app/utils/csv_export.py
./app/utils/text.py
./app/workers
./app/workers/__init__.py
./app/workers/cleanup_worker.py
./app/workers/ingestion_worker.py
./codex_refactor_prompt.md
./data
./data/dev.db
./data/documents
./data/documents/63f83d2a-9d30-4498-ae20-3cf1993dbdf5
./data/documents/63f83d2a-9d30-4498-ae20-3cf1993dbdf5/real-estate-knowledge-base.txt
./data/documents/tenant-a
./data/documents/tenant-a/evil.txt
./data/vector_store
./data/vector_store/63f83d2a-9d30-4498-ae20-3cf1993dbdf5
./data/vector_store/63f83d2a-9d30-4498-ae20-3cf1993dbdf5/index.faiss
./data/vector_store/63f83d2a-9d30-4498-ae20-3cf1993dbdf5/meta.json
./docker
./docker/Dockerfile
./docker/docker-compose.prod.yml
./docker/docker-compose.yml
./postman
./postman/AI_Lead_Conversion_API.postman_collection.json
./project_audt.me
./pyproject.toml
./pytest.ini
./requirements-dev.txt
./requirements.txt
./scripts
./scripts/create_admin.py
./scripts/reset_db.py
./scripts/seed_demo.py
./setup.py
./tests
./tests/__pycache__
./tests/__pycache__/conftest.cpython-310-pytest-8.3.4.pyc
./tests/__pycache__/test_auth.cpython-310-pytest-8.3.4.pyc
./tests/__pycache__/test_chat.cpython-310-pytest-8.3.4.pyc
./tests/__pycache__/test_chat_tokens.cpython-310-pytest-8.3.4.pyc
./tests/__pycache__/test_clients.cpython-310-pytest-8.3.4.pyc
./tests/__pycache__/test_hardening.cpython-310-pytest-8.3.4.pyc
./tests/__pycache__/test_lead_fsm.cpython-310-pytest-8.3.4.pyc
./tests/__pycache__/test_llm.cpython-310-pytest-8.3.4.pyc
./tests/__pycache__/test_orchestrator.cpython-310-pytest-8.3.4.pyc
./tests/__pycache__/test_rag.cpython-310-pytest-8.3.4.pyc
./tests/__pycache__/test_register_flow.cpython-310-pytest-8.3.4.pyc
./tests/__pycache__/test_tenant_isolation.cpython-310-pytest-8.3.4.pyc
./tests/conftest.py
./tests/sample_docs
./tests/sample_docs/dental_faq.txt
./tests/test_auth.py
./tests/test_chat.py
./tests/test_chat_tokens.py
./tests/test_clients.py
./tests/test_hardening.py
./tests/test_lead_fsm.py
./tests/test_llm.py
./tests/test_orchestrator.py
./tests/test_rag.py
./tests/test_register_flow.py
./tests/test_tenant_isolation.py
```

## 2) API endpoints (method, full path, file)
```text
GET    /health                                       app/main.py
GET    /ready                                        app/main.py
POST   /api/v1/auth/login                            app/routers/auth.py
POST   /api/v1/auth/register                         app/routers/auth.py
POST   /api/v1/auth/refresh                          app/routers/auth.py
GET    /api/v1/auth/me                               app/routers/auth.py
PATCH  /api/v1/auth/{user_id}/deactivate             app/routers/auth.py
POST   /api/v1/chat/{client_id}/token                app/routers/chat.py
POST   /api/v1/chat/{client_id}                      app/routers/chat.py
POST   /api/v1/documents/upload                      app/routers/documents.py
GET    /api/v1/documents/                            app/routers/documents.py
GET    /api/v1/documents/{document_id}               app/routers/documents.py
DELETE /api/v1/documents/{document_id}               app/routers/documents.py
GET    /api/v1/documents/{document_id}/ingest/status app/routers/documents.py
POST   /api/v1/documents/{document_id}/ingest/retry  app/routers/documents.py
GET    /api/v1/leads/{client_id}                     app/routers/leads.py
PATCH  /api/v1/leads/{client_id}/{lead_id}/status    app/routers/leads.py
GET    /api/v1/leads/{client_id}/export              app/routers/leads.py
GET    /api/v1/leads/{client_id}/{lead_id}/flow      app/routers/leads.py
GET    /api/v1/analytics/{client_id}                 app/routers/analytics.py
GET    /api/v1/analytics/{client_id}/intent-breakdown app/routers/analytics.py
GET    /api/v1/notifications/{client_id}             app/routers/notifications.py
POST   /api/v1/notifications/{delivery_id}/retry     app/routers/notifications.py
GET    /api/v1/sessions/{session_id}/traces          app/routers/sessions.py
GET    /api/v1/sessions/{session_id}/lead-flow       app/routers/sessions.py
GET    /api/v1/webhooks/whatsapp                     app/routers/webhooks.py
POST   /api/v1/webhooks/whatsapp                     app/routers/webhooks.py
```

## 3) Service files and one-line purpose
```text
app/services/__init__.py      Re-exports the service-layer public API (orchestrator, FSM, ingestion, notifications, retrieval).
app/services/document_store.py Manages tenant-scoped document filesystem paths and safe file writes.
app/services/fsm.py           Implements lead FSM transition validation, state resolution, and event persistence helpers.
app/services/ingestion.py     Creates/runs ingestion jobs to chunk/embed documents and populate vector + DB records.
app/services/llm.py           Provides LLM completion helper(s) and fallback behavior for chat generation.
app/services/notification.py  Creates, sends, and retries outbound notification delivery records.
app/services/orchestrator.py  Main chat orchestration pipeline (intent, retrieval, FSM, lead capture, response assembly).
app/services/retriever.py     Performs intent-scoped retrieval, FAISS search, and RetrievalTrace logging.
app/services/whatsapp.py      Sends WhatsApp messages through Meta Graph API with graceful error handling.
```

## 4) `main.py` mounted routers (`include_router` lines exactly)
```python
    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(chat_router, prefix="/api/v1")
    app.include_router(clients_router, prefix="/api/v1/clients", tags=["Clients"])
    app.include_router(documents_router, prefix="/api/v1")
    app.include_router(leads_router, prefix="/api/v1")
    app.include_router(analytics_router, prefix="/api/v1")
    app.include_router(notifications_router, prefix="/api/v1")
    app.include_router(sessions_router, prefix="/api/v1")
    app.include_router(webhooks_router, prefix="/api/v1")
```

## 5) Database migration status (`alembic current`)
```text
Traceback (most recent call last):
  File "/root/.pyenv/versions/3.10.19/bin/alembic", line 7, in <module>
    sys.exit(main())
  File "/root/.pyenv/versions/3.10.19/lib/python3.10/site-packages/alembic/config.py", line 636, in main
    CommandLine(prog=prog).main(argv=argv)
  File "/root/.pyenv/versions/3.10.19/lib/python3.10/site-packages/alembic/config.py", line 626, in main
    self.run_cmd(cfg, options)
  File "/root/.pyenv/versions/3.10.19/lib/python3.10/site-packages/alembic/config.py", line 603, in run_cmd
    fn(
  File "/root/.pyenv/versions/3.10.19/lib/python3.10/site-packages/alembic/command.py", line 632, in current
    script.run_env()
  File "/root/.pyenv/versions/3.10.19/lib/python3.10/site-packages/alembic/script/base.py", line 586, in run_env
    util.load_python_file(self.dir, "env.py")
  File "/root/.pyenv/versions/3.10.19/lib/python3.10/site-packages/alembic/util/pyfiles.py", line 95, in load_python_file
    module = load_module_py(module_id, path)
  File "/root/.pyenv/versions/3.10.19/lib/python3.10/site-packages/alembic/util/pyfiles.py", line 113, in load_module_py
    spec.loader.exec_module(module)  # type: ignore
  File "<frozen importlib._bootstrap_external>", line 883, in exec_module
  File "<frozen importlib._bootstrap>", line 241, in _call_with_frames_removed
  File "/workspace/ai-lead-agent/alembic/env.py", line 79, in <module>
    run_migrations_online()
  File "/workspace/ai-lead-agent/alembic/env.py", line 58, in run_migrations_online
    connectable = engine_from_config(
  File "/root/.pyenv/versions/3.10.19/lib/python3.10/site-packages/sqlalchemy/engine/create.py", line 820, in engine_from_config
    return create_engine(url, **options)
  File "<string>", line 2, in create_engine
  File "/root/.pyenv/versions/3.10.19/lib/python3.10/site-packages/sqlalchemy/util/deprecations.py", line 281, in warned
    return fn(*args, **kwargs)  # type: ignore[no-any-return]
  File "/root/.pyenv/versions/3.10.19/lib/python3.10/site-packages/sqlalchemy/engine/create.py", line 599, in create_engine
    dbapi = dbapi_meth(**dbapi_args)
  File "/root/.pyenv/versions/3.10.19/lib/python3.10/site-packages/sqlalchemy/dialects/postgresql/psycopg2.py", line 690, in import_dbapi
    import psycopg2
ModuleNotFoundError: No module named 'psycopg2'
```

## 6) Test run (`PYTHONPATH=. pytest -q`)
```text
................................                                         [100%]
=============================== warnings summary ===============================
<frozen importlib._bootstrap>:241
  <frozen importlib._bootstrap>:241: DeprecationWarning: builtin type SwigPyPacked has no __module__ attribute

<frozen importlib._bootstrap>:241
  <frozen importlib._bootstrap>:241: DeprecationWarning: builtin type SwigPyObject has no __module__ attribute

<frozen importlib._bootstrap>:241
  <frozen importlib._bootstrap>:241: DeprecationWarning: builtin type swigvarlink has no __module__ attribute

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
32 passed, 3 warnings in 1.71s
```

## 7) Python files in app (`find app/ -name "*.py" | sort`)
```text
app/__init__.py
app/agents/__init__.py
app/agents/intent.py
app/agents/lead_fsm.py
app/agents/orchestrator.py
app/agents/prompts.py
app/agents/tools.py
app/core/__init__.py
app/core/config.py
app/core/dependencies.py
app/core/logging.py
app/core/security.py
app/db/__init__.py
app/db/models.py
app/db/session.py
app/main.py
app/rag/__init__.py
app/rag/embeddings.py
app/rag/ingestion.py
app/rag/retriever.py
app/rag/vector_store.py
app/routers/__init__.py
app/routers/analytics.py
app/routers/auth.py
app/routers/chat.py
app/routers/clients.py
app/routers/documents.py
app/routers/leads.py
app/routers/notifications.py
app/routers/sessions.py
app/routers/webhooks.py
app/schemas/__init__.py
app/schemas/analytics.py
app/schemas/auth.py
app/schemas/chat.py
app/schemas/client.py
app/schemas/document.py
app/schemas/lead.py
app/schemas/notification.py
app/schemas/observability.py
app/schemas/user.py
app/services/__init__.py
app/services/document_store.py
app/services/fsm.py
app/services/ingestion.py
app/services/llm.py
app/services/notification.py
app/services/orchestrator.py
app/services/retriever.py
app/services/whatsapp.py
app/utils/__init__.py
app/utils/chunking.py
app/utils/csv_export.py
app/utils/text.py
app/workers/__init__.py
app/workers/cleanup_worker.py
app/workers/ingestion_worker.py
```
