# AI Lead Conversion + Support Platform

## Setup
```bash
python -m venv .venv
source .venv/bin/activate      # Linux / Mac
# .venv\Scripts\activate       # Windows

pip install -r requirements.lock
cp .env.example .env
uvicorn app.main:app --reload
```

## Who should call `POST /api/v1/chat/{client_id}`?
- This endpoint is for your **public chat channels** (website widget, WhatsApp bridge service, mobile app backend), not for admin/owner/viewer dashboard login.
- End users (your customers/visitors) can send messages through your frontend, but your integration must include the tenant `X-API-Key` header.

### Required auth for chat
- `POST /api/v1/chat/{client_id}` is protected by `validate_client_api_key` and rejects requests without `X-API-Key`.
- The key is validated against the tenant stored in `{client_id}`.

### Where the API key comes from
- In the current flow, when an **admin registers an owner** with `company_name`, the backend creates the tenant and generates a one-time `client_api_key` in the register response.
- Save this `client_api_key` securely and configure it in your chat integration; only the hash is stored in DB.

### Recommended production pattern (new)
- Do **not** expose tenant master `X-API-Key` in browser code.
- Admin/owner backend should call `POST /api/v1/chat/{client_id}/token` with JWT auth to mint a short-lived `chat_token`.
- Public frontend calls chat with `X-Chat-Token` (or `X-API-Key` for trusted server-to-server use).

```http
POST /api/v1/chat/{client_id}/token
Authorization: Bearer <owner_or_admin_access_token>
Content-Type: application/json

{
  "session_external_id": "web-user-123"
}
```

### Example chat call
```http
POST /api/v1/chat/{client_id}
X-API-Key: <tenant_client_api_key>
Content-Type: application/json

{
  "message": "Hello",
  "session_external_id": "web-user-123",
  "channel": "web"
}
```


## Testing (production gate)


> Note: A true "100% defect-free" guarantee is not realistic; production-grade quality comes from layered tests, SLOs, and continuous validation.


```bash
pip install -r requirements-dev.txt
make test-unit
make test-functional
make test-e2e
make test-performance
make test-coverage
```

For concurrent load checks against a running server:
```bash
make load-test APP_HOST=http://127.0.0.1:8000
```
