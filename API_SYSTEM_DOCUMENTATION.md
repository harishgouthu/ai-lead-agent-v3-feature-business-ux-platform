# AI Lead Agent — Complete Backend API Documentation

Source of truth: route implementations in `app/main.py` and all files under `app/routers/`.
Versioned base path: `/api/v1`.

---

## 🔐 AUTH APIs

### 🔹 Endpoint Name
Login

Unified sign-in for admin/owner/viewer users.

### 🔹 Method
POST

### 🔹 Full URL
`/api/v1/auth/login`

### 🔹 Authentication
- Required: No

### 🔹 Path Parameters
- None

### 🔹 Query Parameters (VERY IMPORTANT)
- None

### 🔹 Request Body
```json
{
  "email": "string(email)",
  "password": "string",
  "client_slug": "string|null"
}
```

### 🔹 Example Request
```json
{
  "email": "owner@acme.com",
  "password": "StrongPass123!"
}
```

### 🔹 Response Body
```json
{
  "access_token": "string",
  "refresh_token": "string",
  "token_type": "bearer"
}
```

### 🔹 Example Response
```json
{
  "access_token": "eyJ...",
  "refresh_token": "eyJ...",
  "token_type": "bearer"
}
```

### 🔹 Error Responses
- 400: validation error
- 401: `{"detail":"Invalid email or password."}`
- 403: `{"detail":"Account is deactivated."}`
- 404: N/A
- 500: internal error

### 🔹 Role Behavior (VERY IMPORTANT)
- admin → can login by email/password.
- owner → can login by email/password.
- viewer → can login by email/password if account active.

### 🔹 Notes (IMPORTANT)
- `client_slug` exists in schema but current login logic resolves user only by normalized email + password.
- Returns same 401 text for bad email/password.

---

### 🔹 Endpoint Name
Refresh Token

Rotates refresh token and returns new access+refresh pair.

### 🔹 Method
POST

### 🔹 Full URL
`/api/v1/auth/refresh`

### 🔹 Authentication
- Required: No (refresh token in body)

### 🔹 Path Parameters
- None

### 🔹 Query Parameters (VERY IMPORTANT)
- None

### 🔹 Request Body
```json
{
  "refresh_token": "string"
}
```

### 🔹 Example Request
```json
{
  "refresh_token": "eyJ..."
}
```

### 🔹 Response Body
```json
{
  "access_token": "string",
  "refresh_token": "string",
  "token_type": "bearer"
}
```

### 🔹 Example Response
```json
{
  "access_token": "eyJ...",
  "refresh_token": "eyJ...",
  "token_type": "bearer"
}
```

### 🔹 Error Responses
- 400: validation error
- 401: invalid/expired/revoked token, invalid token type/payload, or user deactivated
- 403: N/A
- 404: N/A
- 500: internal error

### 🔹 Role Behavior (VERY IMPORTANT)
- admin/owner/viewer → same behavior if refresh token valid and owned by active user.

### 🔹 Notes (IMPORTANT)
- Old refresh token is revoked before new pair is returned.

---

### 🔹 Endpoint Name
Logout (single token)

Revokes one refresh token belonging to current user.

### 🔹 Method
POST

### 🔹 Full URL
`/api/v1/auth/logout`

### 🔹 Authentication
- Required: Yes
- Header:

`Authorization: Bearer <access_token>`

### 🔹 Path Parameters
- None

### 🔹 Query Parameters (VERY IMPORTANT)
- None

### 🔹 Request Body
```json
{
  "refresh_token": "string"
}
```

### 🔹 Example Request
```json
{
  "refresh_token": "eyJ..."
}
```

### 🔹 Response Body
No body (204).

### 🔹 Example Response
```json
{}
```

### 🔹 Error Responses
- 400: validation error
- 401: missing/invalid access token OR invalid/revoked refresh token
- 403: deactivated account
- 404: N/A
- 500: internal error

### 🔹 Role Behavior (VERY IMPORTANT)
- admin/owner/viewer → can only revoke their own refresh token hash.

### 🔹 Notes (IMPORTANT)
- Token ownership is enforced (`RefreshToken.user_id == current_user.id`).

---

### 🔹 Endpoint Name
Logout All

Revokes all non-revoked refresh tokens for current user.

### 🔹 Method
POST

### 🔹 Full URL
`/api/v1/auth/logout-all`

### 🔹 Authentication
- Required: Yes
- Header:

`Authorization: Bearer <access_token>`

### 🔹 Path Parameters
- None

### 🔹 Query Parameters (VERY IMPORTANT)
- None

### 🔹 Request Body
- None

### 🔹 Example Request
```json
{}
```

### 🔹 Response Body
No body (204).

### 🔹 Example Response
```json
{}
```

### 🔹 Error Responses
- 400: N/A
- 401: invalid/missing access token
- 403: deactivated account
- 404: N/A
- 500: internal error

### 🔹 Role Behavior (VERY IMPORTANT)
- admin/owner/viewer → revokes all their sessions.

### 🔹 Notes (IMPORTANT)
- Useful for “logout all devices”.

---

### 🔹 Endpoint Name
Get Current User

Returns authenticated user and lightweight client payload (if scoped).

### 🔹 Method
GET

### 🔹 Full URL
`/api/v1/auth/me`

### 🔹 Authentication
- Required: Yes
- Header:

`Authorization: Bearer <access_token>`

### 🔹 Path Parameters
- None

### 🔹 Query Parameters (VERY IMPORTANT)
- None

### 🔹 Request Body
- None

### 🔹 Example Request
```json
{}
```

### 🔹 Response Body
```json
{
  "user": {
    "id": 0,
    "email": "string",
    "role": "admin|owner|viewer",
    "client_id": "string|null",
    "is_active": true,
    "created_at": "datetime"
  },
  "client": {
    "id": "string",
    "name": "string",
    "slug": "string",
    "required_lead_fields": ["string"],
    "is_active": true
  }
}
```

### 🔹 Example Response
```json
{
  "user": {
    "id": 9,
    "email": "owner@acme.com",
    "role": "owner",
    "client_id": "1f7d...",
    "is_active": true,
    "created_at": "2026-03-01T10:00:00Z"
  },
  "client": {
    "id": "1f7d...",
    "name": "Acme Dental",
    "slug": "acme-dental",
    "required_lead_fields": ["name", "phone"],
    "is_active": true
  }
}
```

### 🔹 Error Responses
- 400: N/A
- 401: invalid/missing access token
- 403: deactivated account
- 404: N/A
- 500: internal error

### 🔹 Role Behavior (VERY IMPORTANT)
- admin → `client` is usually `null`.
- owner/viewer → returns scoped client payload if client exists.

### 🔹 Notes (IMPORTANT)
- Client payload is intentionally partial, not full tenant config.

---

### 🔹 Endpoint Name
Invite Viewer

Owner invites a viewer user to same tenant.

### 🔹 Method
POST

### 🔹 Full URL
`/api/v1/auth/invite`

### 🔹 Authentication
- Required: Yes
- Header:

`Authorization: Bearer <access_token>`

### 🔹 Path Parameters
- None

### 🔹 Query Parameters (VERY IMPORTANT)
- None

### 🔹 Request Body
```json
{
  "email": "string(email)"
}
```

### 🔹 Example Request
```json
{
  "email": "viewer@acme.com"
}
```

### 🔹 Response Body
No body (204).

### 🔹 Example Response
```json
{}
```

### 🔹 Error Responses
- 400: owner has no tenant
- 401: invalid/missing bearer
- 403: only owners can invite
- 404: tenant not found
- 409: user already exists in tenant
- 500: internal error

### 🔹 Role Behavior (VERY IMPORTANT)
- admin → forbidden.
- owner → creates inactive viewer + sends invite email.
- viewer → forbidden.

### 🔹 Notes (IMPORTANT)
- New viewer starts with empty password and `is_active=false`.

---

### 🔹 Endpoint Name
Accept Invite

Activates invited user account and sets password.

### 🔹 Method
POST

### 🔹 Full URL
`/api/v1/auth/accept-invite?token={invite_token}`

### 🔹 Authentication
- Required: No bearer token

### 🔹 Path Parameters
- None

### 🔹 Query Parameters (VERY IMPORTANT)
- `token`: string, required

### 🔹 Request Body
```json
{
  "password": "string"
}
```

### 🔹 Example Request
```json
{
  "password": "StrongPass123!"
}
```

### 🔹 Response Body
```json
{
  "access_token": "string",
  "refresh_token": "string",
  "token_type": "bearer"
}
```

### 🔹 Example Response
```json
{
  "access_token": "eyJ...",
  "refresh_token": "eyJ...",
  "token_type": "bearer"
}
```

### 🔹 Error Responses
- 400: invalid/expired invite token or payload/type
- 401: N/A
- 403: invite token tenant mismatch
- 404: user not found
- 409: invite already accepted
- 500: internal error

### 🔹 Role Behavior (VERY IMPORTANT)
- admin/owner/viewer role doesn’t gate this endpoint directly; token controls target user.

### 🔹 Notes (IMPORTANT)
- Successful acceptance immediately logs user in (returns token pair).

---

### 🔹 Endpoint Name
Deactivate User

Deactivates user and revokes all their refresh tokens.

### 🔹 Method
PATCH

### 🔹 Full URL
`/api/v1/auth/{user_id}/deactivate`

### 🔹 Authentication
- Required: Yes
- Header:

`Authorization: Bearer <access_token>`

### 🔹 Path Parameters
- `user_id`: integer, required

### 🔹 Query Parameters (VERY IMPORTANT)
- None

### 🔹 Request Body
- None

### 🔹 Example Request
```json
{}
```

### 🔹 Response Body
No body (204).

### 🔹 Example Response
```json
{}
```

### 🔹 Error Responses
- 400: cannot deactivate yourself
- 401: invalid/missing bearer
- 403: role/scope violation
- 404: user not found
- 500: internal error

### 🔹 Role Behavior (VERY IMPORTANT)
- admin → can deactivate any user except self.
- owner → only viewer users in same tenant, and not self.
- viewer → forbidden.

### 🔹 Notes (IMPORTANT)
- Revokes all active refresh tokens for target user.

---

## 🏢 CLIENT APIs

### 🔹 Endpoint Name
Create Client (Tenant)

Creates tenant, owner stub account, and one-time plain API key.

### 🔹 Method
POST

### 🔹 Full URL
`/api/v1/clients`

### 🔹 Authentication
- Required: Yes
- Header: `Authorization: Bearer <access_token>`

### 🔹 Path Parameters
- None

### 🔹 Query Parameters (VERY IMPORTANT)
- None

### 🔹 Request Body
```json
{
  "name": "string",
  "owner_email": "string(email)",
  "slug": "string|null",
  "system_prompt": "string",
  "bot_tone": "string",
  "language": "string",
  "fallback_message": "string",
  "lead_capture_mode": "always|intent|disabled",
  "required_lead_fields": ["string"],
  "working_hours": {},
  "notification_config": {},
  "allowed_origins": ["string"]
}
```

### 🔹 Example Request
```json
{
  "name": "Acme Dental",
  "owner_email": "owner@acme.com",
  "lead_capture_mode": "intent",
  "required_lead_fields": ["name", "phone"]
}
```

### 🔹 Response Body
```json
{
  "client": {"...ClientResponse": "object"},
  "api_key": "string",
  "owner_id": 0,
  "owner_email": "string"
}
```

### 🔹 Example Response
```json
{
  "client": {
    "id": "1f7d...",
    "name": "Acme Dental",
    "slug": "acme-dental",
    "system_prompt": "",
    "bot_tone": "professional",
    "language": "en",
    "fallback_message": "Our team will contact you soon.",
    "lead_capture_mode": "intent",
    "required_lead_fields": ["name", "phone"],
    "working_hours": {},
    "notification_config": {},
    "allowed_origins": [],
    "is_active": true,
    "created_at": "2026-04-06T10:00:00Z",
    "updated_at": "2026-04-06T10:00:00Z"
  },
  "api_key": "plain-api-key-shown-once",
  "owner_id": 12,
  "owner_email": "owner@acme.com"
}
```

### 🔹 Error Responses
- 400: validation errors
- 401: invalid bearer
- 403: admin required
- 404: N/A
- 409: slug/owner conflict
- 500: internal error

### 🔹 Role Behavior (VERY IMPORTANT)
- admin → allowed.
- owner/viewer → forbidden.

### 🔹 Notes (IMPORTANT)
- Owner is created inactive and invited by email.
- `api_key` returned once; only hash is stored.

---

### 🔹 Endpoint Name
List Clients

Paginated tenant list.

### 🔹 Method
GET

### 🔹 Full URL
`/api/v1/clients`

### 🔹 Authentication
- Required: Yes (`Authorization: Bearer <access_token>`)

### 🔹 Path Parameters
- None

### 🔹 Query Parameters (VERY IMPORTANT)
- `skip`: integer, optional, default `0`, min `0`
- `limit`: integer, optional, default `50`, min `1`, max `200`

### 🔹 Request Body
- None

### 🔹 Example Request
`GET /api/v1/clients?skip=0&limit=20`

### 🔹 Response Body
```json
{
  "items": ["ClientResponse"],
  "total": 0,
  "skip": 0,
  "limit": 20
}
```

### 🔹 Example Response
```json
{
  "items": [{"id": "1f7d...", "name": "Acme Dental", "slug": "acme-dental", "system_prompt": "", "bot_tone": "professional", "language": "en", "fallback_message": "Our team will contact you soon.", "lead_capture_mode": "intent", "required_lead_fields": [], "working_hours": {}, "notification_config": {}, "allowed_origins": [], "is_active": true, "created_at": "2026-04-06T10:00:00Z", "updated_at": "2026-04-06T10:00:00Z"}],
  "total": 1,
  "skip": 0,
  "limit": 20
}
```

### 🔹 Error Responses
- 401/403/500

### 🔹 Role Behavior (VERY IMPORTANT)
- admin → allowed.
- owner/viewer → forbidden.

### 🔹 Notes (IMPORTANT)
- Sorted by `created_at desc`.

---

### 🔹 Endpoint Name
Get Client

Fetches tenant configuration by id.

### 🔹 Method
GET

### 🔹 Full URL
`/api/v1/clients/{client_id}`

### 🔹 Authentication
- Required: Yes (`Authorization: Bearer <access_token>`)

### 🔹 Path Parameters
- `client_id`: string(UUID-like), required

### 🔹 Query Parameters (VERY IMPORTANT)
- None

### 🔹 Request Body
- None

### 🔹 Example Response
`ClientResponse` object.

### 🔹 Error Responses
- 401, 403, 404, 500

### 🔹 Role Behavior (VERY IMPORTANT)
- admin → any tenant.
- owner → only own tenant.
- viewer → forbidden.

### 🔹 Notes (IMPORTANT)
- Scope checked before returning data.

---

### 🔹 Endpoint Name
Update Client

Partial tenant config update.

### 🔹 Method
PATCH

### 🔹 Full URL
`/api/v1/clients/{client_id}`

### 🔹 Authentication
- Required: Yes (`Authorization: Bearer <access_token>`)

### 🔹 Path Parameters
- `client_id`: string, required

### 🔹 Query Parameters (VERY IMPORTANT)
- None

### 🔹 Request Body
`ClientUpdate` (all fields optional):
```json
{
  "name": "string|null",
  "slug": "string|null",
  "system_prompt": "string|null",
  "bot_tone": "string|null",
  "language": "string|null",
  "fallback_message": "string|null",
  "lead_capture_mode": "always|intent|disabled|null",
  "required_lead_fields": ["string"] ,
  "working_hours": {},
  "notification_config": {},
  "allowed_origins": ["string"],
  "is_active": true
}
```

### 🔹 Response Body
`ClientResponse`

### 🔹 Error Responses
- 401, 403, 404, 409, 500

### 🔹 Role Behavior (VERY IMPORTANT)
- admin → any tenant.
- owner → own tenant only.
- viewer → forbidden.

### 🔹 Notes (IMPORTANT)
- Slug uniqueness enforced.

---

### 🔹 Endpoint Name
Rotate Client API Key

Generates/replaces tenant API key.

### 🔹 Method
POST

### 🔹 Full URL
`/api/v1/clients/{client_id}/rotate-key`

### 🔹 Authentication
- Required: Yes (`Authorization: Bearer <access_token>`)

### 🔹 Path Parameters
- `client_id`: string, required

### 🔹 Query Parameters (VERY IMPORTANT)
- None

### 🔹 Request Body
- None

### 🔹 Response Body
```json
{"api_key": "string"}
```

### 🔹 Error Responses
- 401, 403, 404, 500

### 🔹 Role Behavior (VERY IMPORTANT)
- admin → any tenant.
- owner → own tenant only.
- viewer → forbidden.

### 🔹 Notes (IMPORTANT)
- New key shown once.

---

### 🔹 Endpoint Name
Deactivate Client

Soft-deactivates tenant and revokes tenant user sessions.

### 🔹 Method
PATCH

### 🔹 Full URL
`/api/v1/clients/{client_id}/deactivate`

### 🔹 Authentication
- Required: Yes (`Authorization: Bearer <access_token>`)

### 🔹 Path Parameters
- `client_id`: string, required

### 🔹 Query Parameters (VERY IMPORTANT)
- None

### 🔹 Request Body
- None

### 🔹 Response Body
No body (204).

### 🔹 Error Responses
- 401, 403, 404, 409, 500

### 🔹 Role Behavior (VERY IMPORTANT)
- admin → allowed.
- owner/viewer → forbidden.

### 🔹 Notes (IMPORTANT)
- Marks `is_active=false`; does not hard-delete tenant.

---

## 📊 ANALYTICS APIs

### 🔹 Endpoint Name
List Daily Analytics

Returns per-day analytics rows.

### 🔹 Method
GET

### 🔹 Full URL
`/api/v1/analytics/{client_id}`

### 🔹 Authentication
- Required: Yes (`Authorization: Bearer <access_token>`)

### 🔹 Path Parameters
- `client_id`: string, required

### 🔹 Query Parameters (VERY IMPORTANT)
- `date_from`: date(YYYY-MM-DD), optional
- `date_to`: date(YYYY-MM-DD), optional
- `skip`: integer, optional, default 0
- `limit`: integer, optional, default 50, max 200

### 🔹 Request Body
- None

### 🔹 Response Body
```json
{
  "items": [{
    "id": 0,
    "client_id": "string",
    "date": "YYYY-MM-DD",
    "total_chats": 0,
    "leads_captured": 0,
    "total_tokens": 0,
    "avg_retrieval_ms": 0,
    "intent_breakdowns": {},
    "created_at": "datetime",
    "updated_at": "datetime"
  }],
  "total": 0,
  "skip": 0,
  "limit": 50
}
```

### 🔹 Example Response
```json
{
  "items": [{"id": 2, "client_id": "1f7d...", "date": "2026-04-05", "total_chats": 120, "leads_captured": 18, "total_tokens": 54200, "avg_retrieval_ms": 92, "intent_breakdowns": {"pricing": 40}, "created_at": "2026-04-06T00:10:00Z", "updated_at": "2026-04-06T00:10:00Z"}],
  "total": 1,
  "skip": 0,
  "limit": 50
}
```

### 🔹 Error Responses
- 401, 403, 500

### 🔹 Role Behavior (VERY IMPORTANT)
- admin → any tenant.
- owner → own tenant only.
- viewer → forbidden.

### 🔹 Notes (IMPORTANT)
- Ordered by date descending.

---

### 🔹 Endpoint Name
Intent Breakdown

Per-day intent counts + average confidence.

### 🔹 Method
GET

### 🔹 Full URL
`/api/v1/analytics/{client_id}/intent-breakdown`

### 🔹 Authentication
- Required: Yes (`Authorization: Bearer <access_token>`)

### 🔹 Path Parameters
- `client_id`: string

### 🔹 Query Parameters (VERY IMPORTANT)
- `days`: integer, optional, default 7, range 1..90
- `skip`: integer, optional, default 0
- `limit`: integer, optional, default 50, max 500

### 🔹 Request Body
- None

### 🔹 Response Body
```json
{
  "items": [{
    "date": "YYYY-MM-DD",
    "intent": "string",
    "count": 0,
    "avg_confidence": 0.0
  }],
  "total": 0,
  "skip": 0,
  "limit": 50
}
```

### 🔹 Example Response
```json
{"items":[{"date":"2026-04-05","intent":"pricing","count":22,"avg_confidence":0.9375}],"total":1,"skip":0,"limit":50}
```

### 🔹 Error Responses
- 401, 403, 500

### 🔹 Role Behavior (VERY IMPORTANT)
- admin any tenant; owner own tenant; viewer forbidden.

### 🔹 Notes (IMPORTANT)
- Grouped in SQL, paginated in Python slice.

---

### 🔹 Endpoint Name
Analytics Summary

Aggregated KPI totals in lookback window.

### 🔹 Method
GET

### 🔹 Full URL
`/api/v1/analytics/{client_id}/summary`

### 🔹 Authentication
- Required: Yes (`Authorization: Bearer <access_token>`)

### 🔹 Path Parameters
- `client_id`: string

### 🔹 Query Parameters (VERY IMPORTANT)
- `days`: integer, optional, default 30, range 1..365

### 🔹 Request Body
- None

### 🔹 Response Body
```json
{
  "total_chats": 0,
  "total_leads": 0,
  "total_tokens": 0,
  "avg_retrieval_ms": 0.0,
  "days_active": 0,
  "date_from": "YYYY-MM-DD",
  "date_to": "YYYY-MM-DD",
  "window_days": 30
}
```

### 🔹 Example Response
```json
{"total_chats":1200,"total_leads":160,"total_tokens":540000,"avg_retrieval_ms":87.3,"days_active":30,"date_from":"2026-03-07","date_to":"2026-04-06","window_days":30}
```

### 🔹 Error Responses
- 401, 403, 500

### 🔹 Role Behavior (VERY IMPORTANT)
- admin any tenant; owner own tenant; viewer forbidden.

### 🔹 Notes (IMPORTANT)
- Window ends at server date `today`.

---

## 📋 LEADS APIs

### 🔹 Endpoint Name
List Leads

Paginated lead list with status/date filters.

### 🔹 Method
GET

### 🔹 Full URL
`/api/v1/leads/{client_id}`

### 🔹 Authentication
- Required: Yes (`Authorization: Bearer <access_token>`)

### 🔹 Path Parameters
- `client_id`: string

### 🔹 Query Parameters (VERY IMPORTANT)
- `status`: enum(new|contacted|converted|rejected), optional
- `date_from`: datetime, optional
- `date_to`: datetime, optional
- `skip`: integer optional default 0
- `limit`: integer optional default 50 max 200

### 🔹 Request Body
- None

### 🔹 Response Body
`LeadListResponse` with `items[]` of:
`id, client_id, session_id, name, phone, email, requirement, source(web|whatsapp), status, captured_at, updated_at, notes`.

### 🔹 Example Response
```json
{"items":[{"id":101,"client_id":"1f7d...","session_id":"abc123","name":"John","phone":"+14155550123","email":"john@example.com","requirement":"Need teeth cleaning","source":"web","status":"new","captured_at":"2026-04-05T12:30:00Z","updated_at":"2026-04-05T12:30:00Z","notes":null}],"total":1,"skip":0,"limit":50}
```

### 🔹 Error Responses
- 400: invalid date range (`date_from > date_to`)
- 401, 403, 500

### 🔹 Role Behavior (VERY IMPORTANT)
- admin any tenant.
- owner own tenant only.
- viewer forbidden.

### 🔹 Notes (IMPORTANT)
- Date filters are inclusive; naive datetimes are treated as UTC.

---

### 🔹 Endpoint Name
Export Leads CSV

Exports up to 10,000 leads as CSV.

### 🔹 Method
GET

### 🔹 Full URL
`/api/v1/leads/{client_id}/export`

### 🔹 Authentication
- Required: Yes (`Authorization: Bearer <access_token>`)

### 🔹 Path Parameters
- `client_id`: string

### 🔹 Query Parameters (VERY IMPORTANT)
- `status`: optional enum
- `date_from`: optional datetime
- `date_to`: optional datetime

### 🔹 Request Body
- None

### 🔹 Response Body
- `text/csv` stream.

### 🔹 Example Response
CSV with header:
`id,name,phone,email,requirement,source,status,captured_at,notes`

### 🔹 Error Responses
- 400 (invalid date range), 401, 403, 500

### 🔹 Role Behavior (VERY IMPORTANT)
- admin any tenant; owner own tenant; viewer forbidden.

### 🔹 Notes (IMPORTANT)
- Adds `X-Export-Truncated: true` and `X-Export-Limit` if cap reached.
- Formula-injection mitigation prefixes dangerous cells with `'`.

---

### 🔹 Endpoint Name
Update Lead Status

Updates lead status and optional notes.

### 🔹 Method
PATCH

### 🔹 Full URL
`/api/v1/leads/{client_id}/{lead_id}/status`

### 🔹 Authentication
- Required: Yes (`Authorization: Bearer <access_token>`)

### 🔹 Path Parameters
- `client_id`: string
- `lead_id`: integer

### 🔹 Query Parameters (VERY IMPORTANT)
- None

### 🔹 Request Body
```json
{
  "status": "new|contacted|converted|rejected",
  "notes": "string|null"
}
```

### 🔹 Example Request
```json
{"status":"contacted","notes":"Called customer, follow-up tomorrow"}
```

### 🔹 Response Body
`LeadResponse`

### 🔹 Example Response
```json
{"id":101,"client_id":"1f7d...","session_id":"abc123","name":"John","phone":"+14155550123","email":"john@example.com","requirement":"Need teeth cleaning","source":"web","status":"contacted","captured_at":"2026-04-05T12:30:00Z","updated_at":"2026-04-06T09:00:00Z","notes":"Called customer, follow-up tomorrow"}
```

### 🔹 Error Responses
- 400 validation
- 401, 403, 404, 500

### 🔹 Role Behavior (VERY IMPORTANT)
- admin any tenant; owner own tenant; viewer forbidden.

### 🔹 Notes (IMPORTANT)
- Empty notes string is normalized to null.

---

### 🔹 Endpoint Name
Lead Flow Timeline

Returns FSM event timeline for a lead.

### 🔹 Method
GET

### 🔹 Full URL
`/api/v1/leads/{client_id}/{lead_id}/flow`

### 🔹 Authentication
- Required: Yes (`Authorization: Bearer <access_token>`)

### 🔹 Path Parameters
- `client_id`: string
- `lead_id`: integer

### 🔹 Query Parameters (VERY IMPORTANT)
- `skip`: int optional default 0
- `limit`: int optional default 50 max 200

### 🔹 Request Body
- None

### 🔹 Response Body
`LeadFlowEventListResponse`

### 🔹 Example Response
```json
{"items":[{"id":1,"session_id":"abc123","client_id":"1f7d...","lead_id":101,"event_type":"field_captured","from_state":"IDLE","to_state":"COLLECTING","field_name":"phone","field_value":"+14155550123","payload":{},"created_at":"2026-04-05T12:29:59Z"}],"total":1,"skip":0,"limit":50}
```

### 🔹 Error Responses
- 401, 403, 404, 500

### 🔹 Role Behavior (VERY IMPORTANT)
- admin any tenant; owner own tenant; viewer forbidden.

### 🔹 Notes (IMPORTANT)
- Ordered oldest-first by created_at then id.

---

## 🤖 CHAT APIs

### 🔹 Endpoint Name
Create Public Chat Token

Generates short-lived JWT for widget chat session.

### 🔹 Method
POST

### 🔹 Full URL
`/api/v1/chat/{client_id}/token`

### 🔹 Authentication
- Required: Yes
- Header: `Authorization: Bearer <access_token>`

### 🔹 Path Parameters
- `client_id`: string

### 🔹 Query Parameters (VERY IMPORTANT)
- None

### 🔹 Request Body
```json
{
  "session_external_id": "string"
}
```

### 🔹 Example Request
```json
{"session_external_id":"browser-session-uuid"}
```

### 🔹 Response Body
```json
{
  "chat_token": "string",
  "token_type": "chat",
  "expires_in_seconds": 0
}
```

### 🔹 Example Response
```json
{"chat_token":"eyJ...","token_type":"chat","expires_in_seconds":900}
```

### 🔹 Error Responses
- 400 validation
- 401 invalid bearer
- 403 role/scope violation
- 404 client not found
- 500 internal error

### 🔹 Role Behavior (VERY IMPORTANT)
- admin any tenant.
- owner only own tenant.
- viewer forbidden.

### 🔹 Notes (IMPORTANT)
- Requires target client to be active.

---

### 🔹 Endpoint Name
Chat Message

Primary chat runtime endpoint for web widget.

### 🔹 Method
POST

### 🔹 Full URL
`/api/v1/chat/{client_id}`

### 🔹 Authentication
- Required: Yes
- Header:
  - `X-API-Key: <tenant_api_key>` **or** `X-Chat-Token: <chat_token>`
  - Optional: `X-Chat-Token` additionally checked against body session

### 🔹 Path Parameters
- `client_id`: string

### 🔹 Query Parameters (VERY IMPORTANT)
- None

### 🔹 Request Body
```json
{
  "message": "string",
  "session_external_id": "string",
  "channel": "web|whatsapp"
}
```

### 🔹 Example Request
```json
{"message":"Hi, what are your prices?","session_external_id":"browser-session-uuid","channel":"web"}
```

### 🔹 Response Body
```json
{
  "session_id": "string",
  "message": "string",
  "intent": "string|null",
  "lead_fsm_state": "IDLE|COLLECTING|CONFIRMING|CAPTURED",
  "retrieved_chunk_ids": [0],
  "retrieval_trace_id": 0
}
```

### 🔹 Example Response
```json
{"session_id":"74db...","message":"Our cleaning starts at $99.","intent":"pricing","lead_fsm_state":"IDLE","retrieved_chunk_ids":[1001,1004],"retrieval_trace_id":883}
```

### 🔹 Error Responses
- 400: payload validation
- 401: missing/invalid API key or chat token
- 403: tenant mismatch/inactive/session token mismatch
- 404: client not found
- 429: rate limit/busy lock
- 500: internal error

### 🔹 Role Behavior (VERY IMPORTANT)
- This endpoint is client-key/chat-token auth, not dashboard user roles.
- admin/owner/viewer bearer tokens are not used here unless they call via server with API key.

### 🔹 Notes (IMPORTANT)
- Per-session distributed lock prevents parallel writes.
- If sanitized message becomes empty, returns empty assistant message with `session_id=0`.

---

## 📁 DOCUMENT APIs

### 🔹 Endpoint Name
Upload Document

Uploads file and enqueues ingestion job.

### 🔹 Method
POST

### 🔹 Full URL
`/api/v1/documents/upload`

### 🔹 Authentication
- Required: Yes (`Authorization: Bearer <access_token>`)

### 🔹 Path Parameters
- None

### 🔹 Query Parameters (VERY IMPORTANT)
- `client_id`: string, optional for owner, required for admin

### 🔹 Request Body
`multipart/form-data`:
- `file`: UploadFile, required

### 🔹 Example Request
Form-data with `file=pricing.pdf&client_id=1f7d...`

### 🔹 Response Body
```json
{
  "document_id": 0,
  "job_id": "string",
  "status": "queued|chunking|embedding|indexing|done|failed|cancelled"
}
```

### 🔹 Example Response
```json
{"document_id":31,"job_id":"c5fb...","status":"queued"}
```

### 🔹 Error Responses
- 400: missing filename, invalid extension, empty file, file too large, invalid filename, missing client_id (admin)
- 401/403/404/500

### 🔹 Role Behavior (VERY IMPORTANT)
- admin → must pass `client_id` of active tenant.
- owner → implied own tenant; cannot cross-tenant.
- viewer → forbidden.

### 🔹 Notes (IMPORTANT)
- Allowed extensions: `pdf`, `txt`, `html`; max size 10MB.

---

### 🔹 Endpoint Name
List Documents

Lists non-deleted documents for scoped tenant.

### 🔹 Method
GET

### 🔹 Full URL
`/api/v1/documents`

### 🔹 Authentication
- Required: Yes (`Authorization: Bearer <access_token>`)

### 🔹 Path Parameters
- None

### 🔹 Query Parameters (VERY IMPORTANT)
- `skip` int default 0
- `limit` int default 50 max 200
- `client_id` string optional for owner, required for admin

### 🔹 Request Body
- None

### 🔹 Response Body
`DocumentListResponse`

### 🔹 Example Response
```json
{"items":[{"id":31,"client_id":"1f7d...","filename":"pricing.pdf","file_type":"pdf","status":"ready","chunk_count":42,"error_message":null,"uploaded_at":"2026-04-06T09:00:00Z","processed_at":"2026-04-06T09:03:00Z","deleted_at":null}],"total":1,"skip":0,"limit":50}
```

### 🔹 Error Responses
- 400/401/403/404/500

### 🔹 Role Behavior (VERY IMPORTANT)
- admin any active tenant via `client_id`; owner own tenant; viewer forbidden.

### 🔹 Notes (IMPORTANT)
- Soft-deleted docs excluded.

---

### 🔹 Endpoint Name
Get Document

Fetches one non-deleted document.

### 🔹 Method
GET

### 🔹 Full URL
`/api/v1/documents/{document_id}`

### 🔹 Authentication
- Required: Yes (`Authorization: Bearer <access_token>`)

### 🔹 Path Parameters
- `document_id`: integer

### 🔹 Query Parameters (VERY IMPORTANT)
- `client_id` string optional for owner, required for admin scoping

### 🔹 Request Body
- None

### 🔹 Response Body
`DocumentResponse`

### 🔹 Example Response
```json
{"id":31,"client_id":"1f7d...","filename":"pricing.pdf","file_type":"pdf","status":"ready","chunk_count":42,"error_message":null,"uploaded_at":"2026-04-06T09:00:00Z","processed_at":"2026-04-06T09:03:00Z","deleted_at":null}
```

### 🔹 Error Responses
- 401/403/404/500

### 🔹 Role Behavior (VERY IMPORTANT)
- admin scoped by optional client filter; owner own tenant; viewer forbidden.

### 🔹 Notes (IMPORTANT)
- Route refreshes DB row before response.

---

### 🔹 Endpoint Name
Delete Document

Soft-deletes document and associated chunks.

### 🔹 Method
DELETE

### 🔹 Full URL
`/api/v1/documents/{document_id}`

### 🔹 Authentication
- Required: Yes (`Authorization: Bearer <access_token>`)

### 🔹 Path Parameters
- `document_id`: integer

### 🔹 Query Parameters (VERY IMPORTANT)
- `client_id` string optional(owner), for admin scope

### 🔹 Request Body
- None

### 🔹 Response Body
No body (204).

### 🔹 Example Response
```json
{}
```

### 🔹 Error Responses
- 401/403/404/500

### 🔹 Role Behavior (VERY IMPORTANT)
- admin any tenant (scoped), owner own tenant, viewer forbidden.

### 🔹 Notes (IMPORTANT)
- Also marks `DocumentChunk.deleted_at` for all related active chunks.

---

### 🔹 Endpoint Name
List Document Chunks

Paginated chunks for one document.

### 🔹 Method
GET

### 🔹 Full URL
`/api/v1/documents/{document_id}/chunks`

### 🔹 Authentication
- Required: Yes (`Authorization: Bearer <access_token>`)

### 🔹 Path Parameters
- `document_id`: integer

### 🔹 Query Parameters (VERY IMPORTANT)
- `skip` int default 0
- `limit` int default 50 max 200
- `client_id` optional(owner), admin scoping

### 🔹 Request Body
- None

### 🔹 Response Body
`DocumentChunkListResponse` (includes chunk content).

### 🔹 Example Response
```json
{"items":[{"id":9001,"document_id":31,"client_id":"1f7d...","chunk_index":0,"content":"Pricing details...","content_type":"pricing","section_title":"Plans","page_number":1,"language":"en","token_count":120,"created_at":"2026-04-06T09:02:00Z","deleted_at":null}],"total":1,"skip":0,"limit":50}
```

### 🔹 Error Responses
- 401/403/404/500

### 🔹 Role Behavior (VERY IMPORTANT)
- admin any tenant (scoped), owner own tenant, viewer forbidden.

### 🔹 Notes (IMPORTANT)
- Ordered by `chunk_index`, then `id`.

---

### 🔹 Endpoint Name
Get Ingestion Status

Returns latest ingestion job state for document.

### 🔹 Method
GET

### 🔹 Full URL
`/api/v1/documents/{document_id}/ingest/status`

### 🔹 Authentication
- Required: Yes (`Authorization: Bearer <access_token>`)

### 🔹 Path Parameters
- `document_id`: integer

### 🔹 Query Parameters (VERY IMPORTANT)
- `client_id` optional(owner), for admin

### 🔹 Request Body
- None

### 🔹 Response Body
`IngestionJobResponse`

### 🔹 Example Response
```json
{"id":"c5fb...","document_id":31,"client_id":"1f7d...","status":"embedding","total_chunks":42,"processed_chunks":20,"attempt":1,"max_attempts":3,"started_at":"2026-04-06T09:01:00Z","finished_at":null,"last_error":null}
```

### 🔹 Error Responses
- 401/403/404/500

### 🔹 Role Behavior (VERY IMPORTANT)
- admin any tenant via scope; owner own tenant; viewer forbidden.

### 🔹 Notes (IMPORTANT)
- Can resolve job for deleted document (`include_deleted=True`).

---

### 🔹 Endpoint Name
Retry Ingestion

Creates new ingestion job when latest is failed or missing.

### 🔹 Method
POST

### 🔹 Full URL
`/api/v1/documents/{document_id}/ingest/retry`

### 🔹 Authentication
- Required: Yes (`Authorization: Bearer <access_token>`)

### 🔹 Path Parameters
- `document_id`: integer

### 🔹 Query Parameters (VERY IMPORTANT)
- `client_id` optional(owner), for admin

### 🔹 Request Body
- None

### 🔹 Response Body
`IngestionJobResponse`

### 🔹 Example Response
```json
{"id":"new-job-id","document_id":31,"client_id":"1f7d...","status":"queued","total_chunks":0,"processed_chunks":0,"attempt":1,"max_attempts":3,"started_at":null,"finished_at":null,"last_error":null}
```

### 🔹 Error Responses
- 401/403/404
- 409: latest job exists but not failed (`INGESTION_NOT_FAILED`)
- 500

### 🔹 Role Behavior (VERY IMPORTANT)
- admin any tenant, owner own tenant, viewer forbidden.

### 🔹 Notes (IMPORTANT)
- If no previous job exists, retry endpoint still creates a new job.

---

## 🔔 NOTIFICATION APIs

### 🔹 Endpoint Name
List Notification Deliveries

Lists delivery attempts by tenant with optional status filter.

### 🔹 Method
GET

### 🔹 Full URL
`/api/v1/notifications/{client_id}`

### 🔹 Authentication
- Required: Yes (`Authorization: Bearer <access_token>`)

### 🔹 Path Parameters
- `client_id`: string

### 🔹 Query Parameters (VERY IMPORTANT)
- `status`: enum(pending|sent|failed|bounced), optional
- `skip`: int optional default 0
- `limit`: int optional default 50 max 200

### 🔹 Request Body
- None

### 🔹 Response Body
`NotificationDeliveryListResponse`

### 🔹 Example Response
```json
{"items":[{"id":77,"client_id":"1f7d...","lead_id":101,"session_id":"abc123","channel":"email","recipient":"sales@acme.com","template_id":null,"status":"failed","attempt":1,"last_error":"SMTP timeout","provider_msg_id":null,"http_status":504,"scheduled_at":null,"sent_at":null,"created_at":"2026-04-06T08:00:00Z","updated_at":"2026-04-06T08:00:05Z"}],"total":1,"skip":0,"limit":50}
```

### 🔹 Error Responses
- 401/403/500

### 🔹 Role Behavior (VERY IMPORTANT)
- admin any tenant; owner own tenant; viewer forbidden.

### 🔹 Notes (IMPORTANT)
- Sorted newest first by created_at/id.

---

### 🔹 Endpoint Name
Retry Notification Delivery

Manually retries failed or bounced notification.

### 🔹 Method
POST

### 🔹 Full URL
`/api/v1/notifications/{delivery_id}/retry`

### 🔹 Authentication
- Required: Yes (`Authorization: Bearer <access_token>`)

### 🔹 Path Parameters
- `delivery_id`: integer

### 🔹 Query Parameters (VERY IMPORTANT)
- None

### 🔹 Request Body
- None

### 🔹 Response Body
`NotificationDeliveryResponse`

### 🔹 Example Response
```json
{"id":77,"client_id":"1f7d...","lead_id":101,"session_id":"abc123","channel":"email","recipient":"sales@acme.com","template_id":null,"status":"pending","attempt":2,"last_error":null,"provider_msg_id":null,"http_status":null,"scheduled_at":null,"sent_at":null,"created_at":"2026-04-06T08:00:00Z","updated_at":"2026-04-06T08:05:00Z"}
```

### 🔹 Error Responses
- 401/403/404
- 409: already sent / pending / max retries / not retryable
- 500

### 🔹 Role Behavior (VERY IMPORTANT)
- admin any tenant; owner own tenant; viewer forbidden.

### 🔹 Notes (IMPORTANT)
- Max retry attempts hard-limited to 5.

---

## 🧭 SESSION / OBSERVABILITY APIs

(All below require owner-or-admin JWT and enforce tenant scope through session.)

### 🔹 Endpoint Name
Session Messages

### 🔹 Method
GET

### 🔹 Full URL
`/api/v1/sessions/{session_id}/messages`

### 🔹 Authentication
- Required: Yes (`Authorization: Bearer <access_token>`)

### 🔹 Path Parameters
- `session_id`: string

### 🔹 Query Parameters (VERY IMPORTANT)
- `skip` int default 0
- `limit` int default 50 max 200

### 🔹 Request Body
- None

### 🔹 Response Body
`ChatMessageListResponse`

### 🔹 Example Response
```json
{"items":[{"id":1,"session_id":"74db...","role":"user","content":"Hello","tokens_used":0,"created_at":"2026-04-06T08:30:00Z"}],"total":1,"skip":0,"limit":50}
```

### 🔹 Error Responses
- 401/403/404/500

### 🔹 Role Behavior (VERY IMPORTANT)
- admin any tenant session; owner own tenant; viewer forbidden.

### 🔹 Notes (IMPORTANT)
- Ordered oldest-first.

---

### 🔹 Endpoint Name
Session Retrieval Traces

### 🔹 Method
GET

### 🔹 Full URL
`/api/v1/sessions/{session_id}/traces`

### 🔹 Authentication
- Required: Yes

### 🔹 Path Parameters
- `session_id`: string

### 🔹 Query Parameters (VERY IMPORTANT)
- `skip`, `limit`

### 🔹 Request Body
- None

### 🔹 Response Body
`RetrievalTraceListResponse`

### 🔹 Example Response
```json
{"items":[{"id":883,"session_id":"74db...","message_id":11,"client_id":"1f7d...","query_text":"pricing","intent":"pricing","fsm_state":"IDLE","filters_applied":{"content_type":"pricing"},"chunk_ids":[1001,1004],"scores":[0.91,0.88],"top_k":2,"retrieval_ms":81,"created_at":"2026-04-06T08:30:02Z"}],"total":1,"skip":0,"limit":50}
```

### 🔹 Error Responses
- 401/403/404/500

### 🔹 Role Behavior (VERY IMPORTANT)
- admin any tenant; owner own tenant; viewer forbidden.

### 🔹 Notes (IMPORTANT)
- Ordered newest-first.

---

### 🔹 Endpoint Name
Session Lead Flow

### 🔹 Method
GET

### 🔹 Full URL
`/api/v1/sessions/{session_id}/lead-flow`

### 🔹 Authentication
- Required: Yes

### 🔹 Path Parameters
- `session_id`: string

### 🔹 Query Parameters (VERY IMPORTANT)
- `skip`, `limit`

### 🔹 Request Body
- None

### 🔹 Response Body
`LeadFlowEventListResponse`

### 🔹 Example Response
```json
{"items":[{"id":10,"session_id":"74db...","client_id":"1f7d...","lead_id":101,"event_type":"transition","from_state":"IDLE","to_state":"COLLECTING","field_name":"name","field_value":null,"payload":{},"created_at":"2026-04-06T08:31:00Z"}],"total":1,"skip":0,"limit":50}
```

### 🔹 Error Responses
- 401/403/404/500

### 🔹 Role Behavior (VERY IMPORTANT)
- admin any tenant and sees `field_value`.
- owner own tenant but `field_value` is masked (`null`).
- viewer forbidden.

### 🔹 Notes (IMPORTANT)
- Sensitive field values intentionally hidden for owner role.

---

### 🔹 Endpoint Name
Session Intent Decisions

### 🔹 Method
GET

### 🔹 Full URL
`/api/v1/sessions/{session_id}/intent-decisions`

### 🔹 Authentication
- Required: Yes

### 🔹 Path Parameters
- `session_id`: string

### 🔹 Query Parameters (VERY IMPORTANT)
- `skip`, `limit`

### 🔹 Request Body
- None

### 🔹 Response Body
`IntentDecisionLogListResponse`

### 🔹 Example Response
```json
{"items":[{"id":200,"session_id":"74db...","message_id":11,"client_id":"1f7d...","raw_message":"How much?","intent":"pricing","confidence":0.97,"runner_up":"general","runner_up_score":0.02,"fsm_state_before":"IDLE","fsm_state_after":"IDLE","classifier_ms":15,"created_at":"2026-04-06T08:30:01Z"}],"total":1,"skip":0,"limit":50}
```

### 🔹 Error Responses
- 401/403/404/500

### 🔹 Role Behavior (VERY IMPORTANT)
- admin any tenant; owner own tenant; viewer forbidden.

### 🔹 Notes (IMPORTANT)
- Ordered oldest-first.

---

## 📲 WEBHOOK APIs

### 🔹 Endpoint Name
WhatsApp Verification

Meta webhook verification handshake.

### 🔹 Method
GET

### 🔹 Full URL
`/api/v1/webhooks/whatsapp`

### 🔹 Authentication
- Required: No bearer/JWT

### 🔹 Path Parameters
- None

### 🔹 Query Parameters (VERY IMPORTANT)
- `hub_mode`: string required
- `hub_verify_token`: string required
- `hub_challenge`: string required

### 🔹 Request Body
- None

### 🔹 Response Body
- Plain text challenge string on success.

### 🔹 Example Response
`123456789`

### 🔹 Error Responses
- 403 verification failed
- 500 internal error

### 🔹 Role Behavior (VERY IMPORTANT)
- Not role-based; integration endpoint.

### 🔹 Notes (IMPORTANT)
- Used by Meta platform during webhook setup.

---

### 🔹 Endpoint Name
WhatsApp Inbound Webhook

Consumes inbound WhatsApp payload and routes to chat orchestrator.

### 🔹 Method
POST

### 🔹 Full URL
`/api/v1/webhooks/whatsapp`

### 🔹 Authentication
- Required: Yes (HMAC signature)
- Header: `X-Hub-Signature-256: sha256=...`

### 🔹 Path Parameters
- None

### 🔹 Query Parameters (VERY IMPORTANT)
- None

### 🔹 Request Body
- Meta WhatsApp webhook JSON payload.

### 🔹 Example Request
```json
{"entry":[{"changes":[{"value":{"metadata":{"phone_number_id":"123"},"messages":[{"id":"wamid.1","from":"15551234567","text":{"body":"Hello"}}]}}]}]}
```

### 🔹 Response Body
```json
{"status":"ok"}
```

### 🔹 Example Response
```json
{"status":"ok"}
```

### 🔹 Error Responses
- 401 invalid signature
- 503 webhook secret not configured
- 500 internal error

### 🔹 Role Behavior (VERY IMPORTANT)
- Not role-based; integration endpoint.

### 🔹 Notes (IMPORTANT)
- Always returns 200 for malformed payloads after signature verification to avoid Meta retry storms.
- Deduplicates duplicate message IDs within same request body.

---

## 🩺 SYSTEM / OPERATIONS APIs

### 🔹 Endpoint Name
Health Check

### 🔹 Method
GET

### 🔹 Full URL
`/health`

### 🔹 Authentication
- Required: No

### 🔹 Path Parameters
- None

### 🔹 Query Parameters (VERY IMPORTANT)
- None

### 🔹 Request Body
- None

### 🔹 Response Body
```json
{"status":"ok"}
```

### 🔹 Example Response
```json
{"status":"ok"}
```

### 🔹 Error Responses
- 500 only on unhandled failure

### 🔹 Role Behavior (VERY IMPORTANT)
- Public endpoint.

### 🔹 Notes (IMPORTANT)
- Liveness probe only.

---

### 🔹 Endpoint Name
Readiness Check

### 🔹 Method
GET

### 🔹 Full URL
`/ready`

### 🔹 Authentication
- Required: No

### 🔹 Path Parameters
- None

### 🔹 Query Parameters (VERY IMPORTANT)
- None

### 🔹 Request Body
- None

### 🔹 Response Body
```json
{"status":"ready"}
```

### 🔹 Example Response
```json
{"status":"ready"}
```

### 🔹 Error Responses
- 503: `{"code":"NOT_READY","message":"Database not ready."}`
- 500: internal

### 🔹 Role Behavior (VERY IMPORTANT)
- Public endpoint.

### 🔹 Notes (IMPORTANT)
- In production, also checks DB schema revision at Alembic head.

---

### 🔹 Endpoint Name
Metrics

Prometheus-style counters.

### 🔹 Method
GET

### 🔹 Full URL
`/metrics`

### 🔹 Authentication
- Required: No

### 🔹 Path Parameters
- None

### 🔹 Query Parameters (VERY IMPORTANT)
- None

### 🔹 Request Body
- None

### 🔹 Response Body
- `text/plain` with `app_requests_total` and `app_requests_errors_total` counters.

### 🔹 Example Response
```text
# HELP app_requests_total Total HTTP requests processed by app
# TYPE app_requests_total counter
app_requests_total 120
```

### 🔹 Error Responses
- 500 internal

### 🔹 Role Behavior (VERY IMPORTANT)
- Public endpoint.

### 🔹 Notes (IMPORTANT)
- Counter increments are in request logging middleware.

---

## FINAL SUMMARY

- **Total number of APIs:** **41**
  - Auth: 8
  - Client: 6
  - Analytics: 3
  - Leads: 4
  - Chat/AI: 2
  - Documents: 7
  - Notifications: 2
  - Sessions/Observability: 4
  - Webhooks: 2
  - System Ops: 3
- **Modules covered:** Auth, Clients, Leads, Analytics, Chat/AI, Documents, Notifications, Sessions/Observability, Webhooks, Health/Readiness/Metrics.
- **Missing/incomplete endpoints:** none found in active routers included by `app.main.create_app()`.
