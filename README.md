# AI Lead Conversion + Support Platform

## Setup
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload
```

## Environment Variables
See `.env.example` for full reference. Core values:
- DATABASE_URL
- SECRET_KEY
- GROQ_API_KEY
- REDIS_URL
- WHATSAPP_* values


## Utility scripts
Run these from the repository root after creating `.env` (`cp .env.example .env`).
```bash
python scripts/create_admin.py        # bootstrap admin from ADMIN_EMAIL/ADMIN_PASSWORD
python scripts/seed_demo.py           # seed demo client + demo admin
python scripts/reset_db.py            # interactive reset (drop/create all tables)
python scripts/reset_db.py --yes      # non-interactive reset
```

## Curl examples
```bash
curl http://localhost:8000/health
curl -X POST http://localhost:8000/api/v1/auth/register -H 'Content-Type: application/json' -d '{"email":"a@b.com","password":"secret123"}'
curl -X POST http://localhost:8000/api/v1/chat/<client_id> -H 'X-API-Key: <key>' -H 'Content-Type: application/json' -d '{"message":"hi","session_external_id":"u1"}'
```

## Architecture
```text
[Web/WhatsApp] -> [FastAPI API] -> [Agent Orchestrator]
                                  -> [RAG Retriever -> FAISS]
                                  -> [Groq LLM Service]
                                  -> [SQLite/Postgres]
                                  -> [ARQ Workers + Redis]
```
