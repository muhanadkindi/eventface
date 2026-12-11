"""initial schema

Revision ID: 0001
"""
from alembic import op

revision = "0001"
down_revision = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS citext")
    op.execute("""
    CREATE TABLE users (
      id uuid PRIMARY KEY,
      email citext UNIQUE NOT NULL,
      password_hash text NOT NULL,
      name text NOT NULL DEFAULT '',
      created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE TABLE events (
      id uuid PRIMARY KEY,
      owner_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      name text NOT NULL,
      event_date date,
      cover_key text,
      guest_token varchar(64) UNIQUE NOT NULL,
      pin_hash text,
      match_threshold real NOT NULL DEFAULT 0.45 CHECK (match_threshold BETWEEN 0.2 AND 0.9),
      liveness_required boolean NOT NULL DEFAULT true,
      contact_email text,
      expires_at timestamptz NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX ix_events_owner_id ON events(owner_id);
    CREATE INDEX ix_events_expires_at ON events(expires_at);
    CREATE TABLE photos (
      id uuid PRIMARY KEY,
      event_id uuid NOT NULL REFERENCES events(id) ON DELETE CASCADE,
      original_key text NOT NULL,
      web_key text,
      thumb_key text,
      filename text NOT NULL,
      sha256 varchar(64) NOT NULL,
      width int, height int, bytes bigint,
      status varchar(16) NOT NULL DEFAULT 'uploading'
        CONSTRAINT photo_status CHECK (status IN ('uploading','queued','processing','done','failed')),
      face_count int,
      error text,
      taken_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (event_id, sha256)
    );
    CREATE INDEX ix_photos_event_status ON photos(event_id, status);
    CREATE TABLE faces (
      id bigserial PRIMARY KEY,
      photo_id uuid NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
      event_id uuid NOT NULL REFERENCES events(id) ON DELETE CASCADE,
      bbox int[] NOT NULL,
      det_score real NOT NULL,
      embedding vector(512) NOT NULL
    );
    CREATE INDEX ix_faces_photo_id ON faces(photo_id);
    CREATE INDEX ix_faces_event_id ON faces(event_id);
    CREATE INDEX ix_faces_embedding_hnsw ON faces USING hnsw (embedding vector_cosine_ops);
    CREATE TABLE removal_requests (
      id uuid PRIMARY KEY,
      event_id uuid NOT NULL REFERENCES events(id) ON DELETE CASCADE,
      contact text NOT NULL,
      message text NOT NULL DEFAULT '',
      photo_ids uuid[],
      status varchar(16) NOT NULL DEFAULT 'open',
      created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX ix_removal_requests_event_id ON removal_requests(event_id);
    """)


def downgrade() -> None:
    op.execute("DROP TABLE removal_requests, faces, photos, events, users")
