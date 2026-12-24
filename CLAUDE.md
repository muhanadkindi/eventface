# EventFace

Guests find their event photos with a live selfie. See README.md for setup, configuration and deployment.

## Layout
- `api/` FastAPI + RQ worker + scheduler (one Python codebase, Python 3.12 in Docker). `app/routes/` auth, events (photographer), guest (QR token). `app/services/` faces (model interface), matching (selfie checks + pgvector SQL), storage (S3), images, security (hashing, signed tokens, client IP), jobqueue (Redis, RQ, rate limits). Schema in `alembic/versions/`.
- `web/` Next.js 15 App Router, TypeScript, Tailwind 4 (`@utility` classes in `app/globals.css`: btn-primary, btn-ghost, btn-danger, input, label, card, hint). All API calls go through `/api/*` → `app/api/[...path]/route.ts` (runtime proxy to `API_INTERNAL_URL`).

## Rules that must hold
- Never store or log guest selfies or selfie embeddings. Frames come as base64 JSON (not multipart: Starlette spools multipart parts over 1 MB to disk). `test_selfie_is_never_stored` guards this.
- Guest camera page must not offer a file input or gallery upload.
- Photos are only served through presigned, expiring URLs; the bucket stays private.
- The face model sits behind `FaceAnalyzer.detect()` in `services/faces.py`. buffalo_l weights are non-commercial; keep the swap path working. `FACE_MODEL=auraface` is YuNet + AuraFace (`services/auraface.py`); never load the other weights in that download.
- Errors from the API are `{code, message}` JSON; the web shows `message` as-is, so write it for guests.
- No `alert/confirm/prompt` in the web app; destructive actions use `ConfirmButton` (two taps).

## Tests
`cd api && pytest` (needs Postgres with pgvector; `TEST_DATABASE_URL`). Fake model draws faces as coloured squares (`tests/conftest.py`). Real-model test runs when `INSIGHTFACE_HOME` has `models/buffalo_l`. Web: `cd web && npx tsc --noEmit && npm run build`. CI in `.github/workflows/ci.yml` also runs `docker compose up` and the seed.
