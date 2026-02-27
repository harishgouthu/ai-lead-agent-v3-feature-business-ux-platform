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
