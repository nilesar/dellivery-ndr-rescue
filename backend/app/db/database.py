# backend/app/db/database.py
from collections.abc import AsyncGenerator
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from app.config import get_settings

settings = get_settings()


def _prepare_engine_url_and_args(raw_url: str) -> tuple[str, dict]:
    if raw_url.startswith("sqlite"):
        return raw_url, {"check_same_thread": False}

    # asyncpg does not accept libpq query params like sslmode / channel_binding
    parts = urlsplit(raw_url)
    query_items = parse_qsl(parts.query, keep_blank_values=True)
    ssl_requested = False
    filtered_query = []
    for k, v in query_items:
        kl = k.lower()
        if kl == "sslmode":
            ssl_requested = v.lower() != "disable"
        elif kl == "channel_binding":
            continue
        else:
            filtered_query.append((k, v))

    clean_url = urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urlencode(filtered_query), parts.fragment)
    )
    connect_args: dict = {}
    if ssl_requested or ("neon.tech" in parts.netloc):
        connect_args["ssl"] = "require"
    return clean_url, connect_args


_db_url, _connect_args = _prepare_engine_url_and_args(settings.async_database_url)
_engine_kwargs: dict = {
    "echo": False,
    "pool_pre_ping": True,
    "connect_args": _connect_args,
}
if not _db_url.startswith("sqlite"):
    _engine_kwargs["pool_recycle"] = 300

engine = create_async_engine(_db_url, **_engine_kwargs)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    pass


async def init_db() -> None:
    from app.auth.seed import seed_default_users
    from app.db import models  # noqa: F401

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as session:
        await seed_default_users(session)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session