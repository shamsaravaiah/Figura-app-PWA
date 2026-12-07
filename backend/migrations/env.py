from __future__ import annotations

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.core.config import get_settings
from app.core.db import Base

# Import all models so metadata is populated
from app.core import jobs as _jobs  # noqa: F401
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

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata
settings = get_settings()
config.set_main_option("sqlalchemy.url", settings.database_url)


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_schemas=True,
        version_table_schema="public",
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    sa = __import__("sqlalchemy")
    schemas = (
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
    for schema in schemas:
        connection.execute(sa.text(f"CREATE SCHEMA IF NOT EXISTS {schema}"))
    # Skip CREATE EXTENSION when the vector type is already present (local pgvector install).
    connection.execute(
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
    connection.commit()
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        include_schemas=True,
        version_table_schema="public",
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
