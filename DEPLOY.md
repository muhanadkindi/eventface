# Put EventFace online: Vercel + Railway + Cloudflare R2

Vercel hosts the web pages. Railway runs the API, face processing, database and queue. R2 stores the photos.

## 1. Photo storage (Cloudflare R2)
1. Cloudflare dashboard → R2 → Create bucket, name it `eventface`. Keep it private.
2. R2 → Manage API tokens → create a token with **Object Read & Write** on that bucket. Save the Access Key ID,
   Secret Access Key and the endpoint (`https://<account-id>.r2.cloudflarestorage.com`).
3. Bucket → Settings → CORS policy (replace the address after step 3 if you don't know it yet):
   ```json
   [{"AllowedOrigins": ["https://YOUR-APP.vercel.app"], "AllowedMethods": ["GET", "PUT"], "AllowedHeaders": ["content-type"]}]
   ```

## 2. Backend (Railway)
1. New project → add **Redis**, and add a **pgvector** Postgres (search the templates for `pgvector`;
   the plain Postgres one lacks the extension).
2. Add a service from the GitHub repo. Settings → Root Directory `api`. Name it `api`.
   Networking → Generate Domain. Attach a volume at `/models`.
3. Add the same repo twice more, root `api`: `worker` with start command `python -m app.worker`
   (volume at `/models`), and `scheduler` with start command `python -m app.scheduler`.
4. Give all three these variables:
   ```
   DATABASE_URL=<reference the pgvector service's DATABASE_URL>
   REDIS_URL=<reference the Redis service's REDIS_URL>
   S3_ENDPOINT=https://<account-id>.r2.cloudflarestorage.com
   S3_PUBLIC_ENDPOINT=https://<account-id>.r2.cloudflarestorage.com
   S3_ACCESS_KEY=...
   S3_SECRET_KEY=...
   S3_BUCKET=eventface
   S3_REGION=auto
   INSIGHTFACE_HOME=/models
   SECRET_KEY=<long random text, 40+ characters>
   PROXY_SECRET=<another long random text>
   PUBLIC_WEB_URL=https://YOUR-APP.vercel.app
   COOKIE_SECURE=true
   ```
   The API and worker each load the face model, so give them at least 2 GB of memory.

## 3. Web (Vercel)
1. vercel.com → Add New → Project → import the repo. Set **Root Directory** to `web`.
2. Environment variables: `API_INTERNAL_URL=https://<your api>.up.railway.app` and `PROXY_SECRET`
   (the same value as on Railway). Deploy.
3. Copy the Vercel address into `PUBLIC_WEB_URL` (all Railway services) and into the R2 CORS policy.

## 4. Finish
1. Open the Vercel address and create your account.
2. Add `ALLOW_SIGNUP=false` to the `api` service so nobody else can make one.
3. Create an event, upload photos, scan the QR code with your phone.

Events and photos on your PC are not copied over.

## Option: Supabase for the database and photos
Supabase can replace R2 and the Postgres service. Railway still runs `api`, `worker`, `scheduler` and Redis:
Supabase can't run the Python face recognition.

1. supabase.com → New project. Save the database password.
2. **Connect** → copy the **Session pooler** connection string (not Direct or Transaction) and put your
   password in it. That is `DATABASE_URL`.
3. Project Settings → Data API → turn it off (the app doesn't use it).
4. Storage → New bucket `eventface`, **private**. Storage → Settings (S3 connection) → enable it and create
   access keys.
5. On the Railway services use:
   ```
   DATABASE_URL=<session pooler string>
   S3_ENDPOINT=<the S3 endpoint shown in Storage settings>
   S3_PUBLIC_ENDPOINT=<the same>
   S3_REGION=<the region shown there>
   S3_ACCESS_KEY=...
   S3_SECRET_KEY=...
   S3_BUCKET=eventface
   MAX_UPLOAD_MB=50
   ```

The free plan allows 1 GB of photos, 50 MB per file and 500 MB of database, and pauses a project after a
week without use. This setup has not been tested end to end.

## Limits
- The face model (buffalo_l) is licensed for non-commercial research only, and Vercel's free plan is for
  non-commercial use.
- "Download all" passes through Vercel, which limits how long a request may run. Very large zips can be cut off.
