"""row level security on every table

Hosts such as Supabase expose the public schema through a REST API. With RLS on and no policies, that
API sees nothing. The app connects as the table owner, which RLS does not apply to.

Revision ID: 0002
"""
from alembic import op

revision = "0002"
down_revision = "0001"

TABLES = ("users", "events", "photos", "faces", "removal_requests", "alembic_version")


def upgrade() -> None:
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} DISABLE ROW LEVEL SECURITY")
