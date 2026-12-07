"""Initial multi-schema schema via metadata create_all.

Revision ID: 001
Revises:
Create Date: 2026-11-11

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SCHEMAS = (
    "core",
    "identity",
    "consent",
    "profile",
    "media",
    "wardrobe",
    "ingest",
    "catalog",
    "feed",
    "sizing",
    "tryon",
    "outfits",
    "stylist",
    "notifications",
    "privacy",
    "admin",
)


def upgrade() -> None:
    bind = op.get_bind()
    for schema in SCHEMAS:
        bind.execute(sa.text(f"CREATE SCHEMA IF NOT EXISTS {schema}"))
    bind.execute(
        sa.text(
            """
            DO $$ BEGIN
              IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'vector') THEN
                CREATE EXTENSION vector;
              END IF;
            END $$;
            """
        )
    )

    from app.core.db import Base
    import app.core.jobs  # noqa: F401
    import app.modules.identity.models  # noqa: F401
    import app.modules.consent.models  # noqa: F401
    import app.modules.profile.models  # noqa: F401
    import app.modules.media.models  # noqa: F401
    import app.modules.wardrobe.models  # noqa: F401
    import app.modules.ingest.models  # noqa: F401
    import app.modules.catalog.models  # noqa: F401
    import app.modules.feed.models  # noqa: F401
    import app.modules.sizing.models  # noqa: F401
    import app.modules.tryon.models  # noqa: F401
    import app.modules.outfits.models  # noqa: F401
    import app.modules.stylist.models  # noqa: F401
    import app.modules.notifications.models  # noqa: F401
    import app.modules.privacy.models  # noqa: F401
    import app.modules.admin.models  # noqa: F401

    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    for schema in reversed(SCHEMAS):
        op.execute(sa.text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
