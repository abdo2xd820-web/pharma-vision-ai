# API — Phase 2.0 (versioned `/api/v1`)

Auth: `Authorization: Bearer <token>` from login. Roles: admin,
pharmacist, doctor/patient (read-own only). Phase 2.0 accepts
**synthetic prescriptions only**; anything else is rejected by the
privacy gate (403 `privacy_gate`).

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/api/v1/health` | public | phase, synthetic-only, external providers off, cost 0 |
| POST | `/api/v1/auth/login` | public | `{email,password}` → bearer token |
| GET | `/api/v1/me` | any | current user |
| POST | `/api/v1/prescriptions` | pharmacist/admin | upload `{consent_basis:"synthetic", content_type, image_base64}` |
| GET | `/api/v1/prescriptions` | any | own prescriptions (admin: all) |
| GET | `/api/v1/prescriptions/{id}` | owner/admin | detail incl. masks + latest analysis |
| POST | `/api/v1/prescriptions/{id}/analyze` | pharmacist/admin | deterministic mock analysis, $0 |
| POST | `/api/v1/prescriptions/{id}/items/{n}/decision` | pharmacist/admin | confirm / alternative / edit / unreadable (audited; corrections quarantined) |
| POST | `/api/v1/prescriptions/{id}/masks` | pharmacist/admin | manual identifier mask `{x,y,w,h}` 0..1 |
| GET | `/api/v1/prescriptions/{id}/image-url` | owner/admin | short-lived signed image URL |
| GET | `/api/v1/images/{image_id}?exp&sig` | signed URL | private image bytes; view/download audited |
| DELETE | `/api/v1/prescriptions/{id}` | owner pharmacist/admin | secure deletion (overwrite + unlink) |
| GET | `/api/v1/audit` | admin | audit trail |

Analysis items keep `raw_recognition` separate from `interpretation`,
carry `bbox` back to the original image, and every candidate carries
`category` + `category_label` + `source_id` + `verification_status`
(+ `jurisdiction` for US labeling). Candidates are never
`confirmed: true` from ranking; ambiguous/unreadable items abstain.

## Phase 2.0.1 additions

- `POST /api/v1/auth/logout` — revokes the caller's session.
- `GET /api/v1/prescriptions/{id}/image-url?purpose=masked|original` —
  masked is default and actually applies masks; `original` requires
  pharmacist/admin. Signed URLs are bound to purpose + actor.
- Decision payloads: `alternative_chosen` requires a valid
  `candidate_id` belonging to that item; fabricated/cross-item IDs → 400,
  unknown item → 404.
- Limits: request body `PHARMA_MAX_REQUEST_BYTES` (413), malformed
  Content-Length → 400, image size/dimension/pixel caps → 400.
- Roles now include `viewer` (read-own only) via migration 0004.
- Config: `PHARMA_ENV`, `PHARMA_SECRET`, `PHARMA_MAX_REQUEST_BYTES`,
  `PHARMA_MAX_IMAGE_BYTES`, `PHARMA_RETENTION_SWEEP_SECONDS`.

## Phase 2.1 additions
- Login rate limiting: 5 failures/15min → progressive lockout (60s
  doubling, capped), 429 + retry_after_seconds, audited.
- `POST /prescriptions/{id}/quality` — technical quality report
  (thresholds_version, verdict, metrics in actual pixels, AR/EN
  reasons). Not readability. Unusable blocks analyze (409).
- `POST /prescriptions/{id}/variants` — normalized/binarized/deskewed
  private objects; original byte-preserved; masking on every variant.
- `GET /variants/{id}/url` + signed serve (masked purpose only).
- `POST /prescriptions/{id}/replace-image` — retake flow, previous
  image retained per retention policy.
- Ingest: full decode validation (M1), decompression cap (M2).
