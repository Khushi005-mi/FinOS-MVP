import os
from contextlib import asynccontextmanager
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy import text
from app.core.config import settings
from app.db.base import Base

# Configure SSL for remote hosts (e.g. Render PostgreSQL)
db_url = str(settings.DATABASE_URL)
connect_args = {}
if "localhost" not in db_url and "127.0.0.1" not in db_url:
    connect_args["ssl"] = "require"

# 1. Initialize Engine with SSL support
engine = create_async_engine(
    db_url,
    echo=False,
    future=True,
    pool_pre_ping=True,
    pool_size=10,
    max_overflow=20,
    connect_args=connect_args
)

# 2. Universal Sessionmaker
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False
)
async_session_maker = AsyncSessionLocal
SessionLocal = AsyncSessionLocal

# 3. Dependencies
async def get_db() -> AsyncSession:
    """Standard async database session dependency."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()

@asynccontextmanager
async def get_tenant_db(organization_id: str = "00000000-0000-0000-0000-000000000001") -> AsyncSession:
    """Async context manager supporting tenant-bound sessions."""
    async with AsyncSessionLocal() as session:
        try:
            await session.execute(
                text("SELECT set_config('app.current_org_id', :oid, true)"),
                {"oid": str(organization_id)},
            )
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()

# 4. Lazy register all models into metadata
def init_models():
    import app.models.client
    import app.models.source_file
    import app.models.transaction
    import app.models.invoice
    import app.models.discrepancy
    import app.models.audit
    import app.models.cash
    import app.models.background_job

init_models()
