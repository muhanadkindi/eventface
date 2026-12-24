# EventFace

Guests find their own photos from an event with one selfie.

The photographer uploads every photo from the event. The app finds every face and stores a face
embedding for each one. Guests scan the event's QR code, agree to the consent screen, take a live
selfie, and see only the photos they're in, with single and zip downloads. No app install, no guest
accounts, and selfies are never stored.

```
 Photographer ─┐                                   ┌─► Postgres + pgvector  (events, photos, face embeddings)
 Guest phone ──┼─► web (Next.js) ──/api/*──► api (FastAPI) ─┼─► Redis ──► worker (InsightFace, thumbnails)
               │                                   └─► S3 storage  (originals, web copies, thumbnails)
               └──── presigned PUT / GET (uploads and photos go straight to storage) ────┘
```

| Service | What it does |
|---|---|
| `web` | Next.js 15 (App Router, TypeScript, Tailwind 4). Photographer dashboard and the mobile guest flow. `/api/*` is proxied to the API at request time, so the login cookie is first-party. |
| `api` | FastAPI. Auth, events, upload URLs, guest search, zip downloads. Runs migrations on start. |
| `worker` | RQ worker (same Python code). Fixes rotation, makes a 1600px web copy and a 400px thumbnail, detects faces, stores 512-d embeddings. Loads the model once. |
| `scheduler` | Hourly: deletes expired events (files, photos, embeddings) and uploads that never finished. |
| `db` / `redis` / `storage` | Postgres 16 with pgvector, Redis 7, and SeaweedFS as a local S3 server (MinIO no longer publishes community images). In production use any S3 service. |

## Run it

You need Docker with Compose v2.

```bash
cp .env.example .env          # optional locally; required anywhere else
docker compose up --build
```

The first start builds the images and the worker downloads the buffalo_l model (~280 MB) into the
`models` volume, so give it a few minutes. Then:

- Web app: http://localhost:3000
- API docs: http://localhost:8000/api/docs
- S3 storage: http://localhost:9000 (access key `eventface`, secret `eventface-secret`)

### Sample event

```bash
docker compose exec api python -m app.seed
```

This creates a photographer account **demo@example.com / eventface-demo** and an event called
"Demo event", queues its photos for processing, and prints the guest link.

- With JPEGs in `./seed/photos`, the seed uses those. **To try a guest search with your own selfie,
  put photos that include you there**, then run `python -m app.seed --reset`.
- With an empty folder, it builds 13 photos from the sample group photo that ships inside the
  InsightFace package (a press photo of real people, owned by its copyright holder). That's enough to
  watch processing and the dashboard, for local testing only. Don't use it in anything public.

### Trying the guest flow on a phone

Browsers only open the camera on `https://` pages (or `localhost`), so a phone can't use
`http://192.168.x.x:3000`. Use a tunnel to both the web app and the storage port, for example with Cloudflare:

```bash
cloudflared tunnel --url http://localhost:3000   # → https://abc.trycloudflare.com
cloudflared tunnel --url http://localhost:9000   # → https://xyz.trycloudflare.com
```

Then in `.env` set `PUBLIC_WEB_URL=https://abc.trycloudflare.com` and
`S3_PUBLIC_ENDPOINT=https://xyz.trycloudflare.com`, and run `docker compose up -d` again. Existing
events keep working; their QR codes now point at the tunnel.

## How it works

**Upload.** The dashboard hashes each file (SHA-256, so re-uploads are skipped), asks the API for
presigned PUT URLs 50 files at a time, and uploads 4 files at once straight to storage with a progress
bar. When a batch is in, the API checks the files exist and queues one job per photo. Gigabytes of
photos never pass through the API.

**Processing.** The worker detects faces with RetinaFace (from buffalo_l), keeps faces with detection
score ≥ 0.6 and ≥ 40 px wide, and stores L2-normalised ArcFace embeddings in `faces.embedding
vector(512)`. Failed photos show in the dashboard with a "Try again" button. On a 4-core CPU one
worker does about 1–2 photos a second (more for big 24 MP files). Run more workers for big events:
`docker compose up -d --scale worker=3`.

**Search.**
1. The guest scans the QR code (`/e/<token>`, a random 256-bit token), enters the PIN if the event has
   one, and accepts the consent screen. The API returns a guest session (signed, 2 hours, this event
   only).
2. The camera page has no file input. It captures frames from the front camera (`getUserMedia`):
   straight, then a slight head turn each way. The frames are sent as base64 in a JSON body.
3. The API finds exactly one face per frame (faces narrower than 8% of the frame are background and are
   ignored). No face, or more than one, asks the guest to retake. With the head-turn check on, all
   frames must be the same person (similarity ≥ 0.6) and the head yaw must change by ≥ 12°.
4. The most frontal frames are averaged into one query vector and matched against the event's faces:
   ```sql
   SELECT photo_id, MAX(1 - (embedding <=> :q)) AS score FROM faces
   WHERE event_id = :event GROUP BY photo_id HAVING MAX(1 - (embedding <=> :q)) >= :threshold
   ORDER BY score DESC
   ```
5. Results come back best match first, with presigned URLs (10 minutes) for the thumbnail, the web
   copy and the original (as a download), plus a signed token (15 minutes) for the zip of all of them.
   If nothing matches, the guest sees tips about lighting and can try again.

### Tuning the threshold

Each event has a match threshold (dashboard slider, default 0.45). ArcFace similarities for the same
person are usually 0.5–0.8; different people are usually below 0.3. If guests see strangers, raise it
toward 0.5–0.55. If they miss photos (profiles, blur, far away), lower it toward 0.40. Changes take
effect on the next search; nothing needs reprocessing.

## Privacy and security

| Requirement | How |
|---|---|
| Consent | Consent screen before the camera opens. The API refuses a guest session without `consent: true`. |
| Selfies never stored | Frames arrive in a JSON body (multipart uploads over 1 MB would be written to a temp file), are decoded in memory, and are dropped when the request ends. Nothing is written to the database, storage, disk or logs. A test checks the tables, the bucket and the temp folder before and after a search. |
| Unguessable links | `secrets.token_urlsafe(32)`. "Make a new QR code" replaces it; the old one stops working. |
| Optional PIN | Stored as an argon2 hash; 5 tries per IP per 15 minutes. |
| Rate limits | Redis fixed windows: 10 searches per IP per 10 minutes, 300 per event per hour. The API reads the client IP from `X-Forwarded-For` (set by the web proxy); set `TRUST_PROXY=false` if the API is reachable directly. |
| Liveness | Camera capture only (no gallery input) plus the head-turn check, on by default per event. This stops casual misuse such as holding up a printed photo. It does not stop a determined attacker with a virtual camera or a video of someone; that needs a commercial liveness service. |
| Auto-expiry | Every event has `expires_at` (default 90 days, max 1 year). The scheduler deletes the event, its files, photos and embeddings. |
| Deleting | Photographers can delete any photo or the whole event. Guests can send a removal request from the guest page (optionally attaching the photo they were viewing); it shows on the event page with "Delete photos". |
| Signed URLs only | The bucket is private. Every photo URL is a presigned GET that expires in 10 minutes. |

**Before you collect real faces:** the event photos are scanned for every face, including people who
never open the guest page. In the EU/UK (GDPR article 9), Illinois (BIPA), Texas and other places,
face embeddings are biometric data with specific rules on notice, consent and retention. Tell guests
at the event (the printed QR poster says how it works), keep the expiry short, and get advice for your
jurisdiction. This isn't legal advice.

### AuraFace (commercial use allowed)

Put `FACE_MODEL=auraface` in `.env`, then:

```
docker compose up -d --build
docker compose exec worker python -m app.reindex
```

The second command redoes photos uploaded earlier. The first start downloads the two model files from
Hugging Face. Strictness values are not comparable between models, so test before using it with real guests.

To compare the two models on your own photos (only photos and people you have permission for), put the event
photos in `seed/photos/event`, one clear photo per person in `seed/photos/people`, and run:

```
docker compose exec api python -m app.compare /seed/photos/event /seed/photos/people
```

Add `--truth /seed/photos/truth.csv` (lines of `person,photo filename`) to get found and wrong counts.

**Model licence:** InsightFace's code is MIT, but the buffalo_l **pretrained weights are for
non-commercial research only**. Before charging anyone, buy a licence from InsightFace or swap the
model: implement `detect()` in `api/app/services/faces.py` (return boxes, detection scores, 512-d
normalised embeddings and head yaw) and change `FACE_MODEL`. If the embedding size changes, add a
migration for `faces.embedding`. Embeddings from different models can't be compared, so reprocess
existing events.

## Configuration

Set these in `.env` (Compose) or in your host's environment.

| Variable | Default | Used by | Meaning |
|---|---|---|---|
| `SECRET_KEY` | `dev-only-change-me` | api | Signs admin sessions, guest sessions and download tokens. **Change it.** |
| `PUBLIC_WEB_URL` | `http://localhost:3000` | api | Base URL in guest links and QR codes. |
| `DATABASE_URL` | compose `db` | api, worker | SQLAlchemy URL, `postgresql+psycopg://…`. Needs the `vector` and `citext` extensions. |
| `REDIS_URL` | compose `redis` | api, worker | Job queue and rate limits. |
| `S3_ENDPOINT` | `http://storage:9000` | api, worker | Storage endpoint the server uses. Empty = AWS S3. |
| `S3_PUBLIC_ENDPOINT` | `http://localhost:9000` | api | Endpoint browsers reach; presigned URLs are signed for it. |
| `S3_ACCESS_KEY` / `S3_SECRET_KEY` | `eventface` / `eventface-secret` | api, worker, storage | Storage credentials. |
| `S3_BUCKET` / `S3_REGION` | `eventface` / `us-east-1` | api, worker | Bucket (created on start if missing). |
| `FACE_MODEL` | `buffalo_l` | worker, api | `auraface` (may be sold) or an InsightFace pack (non-commercial). |
| `INSIGHTFACE_HOME` | `/models` | worker, api | Where model weights are downloaded. |
| `COOKIE_SECURE` | `false` | api | Set `true` behind HTTPS. |
| `TRUST_PROXY` | `true` | api | Read client IPs from `X-Forwarded-For`. |
| `DEFAULT_THRESHOLD` / `DEFAULT_EXPIRY_DAYS` | `0.45` / `90` | api | Defaults for new events. |
| `MAX_UPLOAD_MB` | `60` | api | Largest photo accepted. |
| `SEAWEEDFS_IMAGE` | `chrislusf/seaweedfs:latest` | storage | Local S3 server image; pin a version tag for repeatable setups. |
| `API_INTERNAL_URL` | `http://api:8000` | web | Where the web app's `/api/*` proxy sends requests. |

Rate limits, URL lifetimes and detection settings are in `api/app/config.py` and can be set the same
way (e.g. `URL_TTL_SECONDS=600`).

## Tests

```bash
cd api
pip install -r requirements-dev.txt
TEST_DATABASE_URL=postgresql+psycopg://eventface:eventface@localhost:5432/eventface_test pytest
```

The tests need a Postgres with pgvector (the user must be allowed to create databases; the test
database is dropped and created on each run). S3 is mocked with moto and jobs run inline on fakeredis.

- `tests/test_upload_pipeline.py`: presign → upload → queue → thumbnails and embeddings, duplicate and
  bad-type handling, unreadable files and retry, access control, deleting photos and events, expiry,
  QR and settings.
- `tests/test_matching.py`: results are only the guest's photos, sorted by score; per-event threshold;
  no match; other events never leak; no face / two faces; background faces ignored; liveness (head turn,
  same person); PIN, consent and session checks; per-IP and per-event rate limits; nothing stored; zip
  download and token scope; removal requests.
- `tests/test_real_model.py` (marked `slow`): the real buffalo_l model end to end. It runs when
  `INSIGHTFACE_HOME` points at a folder with `models/buffalo_l`, and is skipped otherwise.

Most tests use a fake model that treats coloured squares as faces, so they run in seconds.

## Deploying

Step-by-step guide: [DEPLOY.md](DEPLOY.md).

A sensible small setup: **Vercel** for the web app, a **VPS or Railway** for the API, worker,
Postgres and Redis, and **S3-compatible storage** (AWS S3, Cloudflare R2, Backblaze B2, or the bundled
SeaweedFS on the VPS).

**Web (Vercel).** Import the repo, set the root directory to `web`, and set `API_INTERNAL_URL` to the
public API URL (for example `https://api.example.com`). The `/api/*` route handler forwards requests at
runtime, so the photographer's cookie stays on the Vercel domain. Note that on Vercel the zip download
streams through a function, which is subject to Vercel's function duration limit; for very large zips,
point guests at the API domain directly or raise the limit on a paid plan.

**API + worker (VPS with Docker).** Copy the repo and `.env`, then
`docker compose up -d db redis api worker scheduler` (add `storage` if you host storage there too). Put
Caddy or nginx in front with HTTPS. Set `COOKIE_SECURE=true`, a long `SECRET_KEY`,
`PUBLIC_WEB_URL=https://your-vercel-domain`, and real storage credentials. Scale `worker` with the CPU
cores you have.

**Railway.** Create services from `api/Dockerfile`: one with the default command (API), one with
`python -m app.worker`, one with `python -m app.scheduler`. Add Railway's Postgres (run
`CREATE EXTENSION vector; CREATE EXTENSION citext;` once if your plan's Postgres lacks them, or deploy
the `pgvector/pgvector:pg16` image) and Redis. Mount a volume at `/models` on the worker so the model
isn't downloaded on every deploy.

**Storage.** Make the bucket private. Allow CORS `PUT` and `GET` from your web origin (the bundled
SeaweedFS allows any origin by default; S3/R2: a bucket CORS rule). Set `S3_PUBLIC_ENDPOINT` to the endpoint
browsers use (for AWS S3, leave `S3_ENDPOINT` and `S3_PUBLIC_ENDPOINT` empty).

**Production checklist.**
- `SECRET_KEY` changed, `COOKIE_SECURE=true`, HTTPS everywhere (the guest camera needs it).
- `TRUST_PROXY=true` only when the API is reached through your proxy; otherwise rate limits can be
  dodged with a fake `X-Forwarded-For`.
- Postgres backups (they contain embeddings: keep them encrypted and expire them too).
- Access logs must not record request bodies (the defaults don't).
- A licence for the face model, or a different model, before commercial use.

## Layout

```
docker-compose.yml   .env.example
api/   app/main.py, routes/ (auth, events, guest), services/ (faces, matching, storage, images,
       security, jobqueue), jobs.py, worker.py, scheduler.py, seed.py · alembic/ · tests/
web/   app/ (landing, login, signup, events, events/[id], events/[id]/print, e/[token], api proxy)
       components/ (Uploader, Camera, AdminShell, ui) · lib/api.ts
seed/photos/   your own photos for the sample event (ignored by git)
```
