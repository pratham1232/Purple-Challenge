# PROMPT: Generate pytest fixtures for testing the FastAPI application with an in-memory SQLite database, including async test client and sample data factories.
# CHANGES MADE: Added explicit `expire_on_commit=False` and isolated session factory for tests.

import asyncio
import os
from typing import AsyncGenerator, Generator

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database import Base, get_db
from app.main import app
from app.models import Event, PosTransaction

# Use in-memory SQLite for tests
TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"

engine = create_async_engine(
    TEST_DATABASE_URL,
    echo=False,
    pool_pre_ping=True,
)

TestingSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


@pytest.fixture(scope="session")
def event_loop() -> Generator:
    """Create an instance of the default event loop for each test case."""
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture(scope="function")
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    """Provide a database session for a single test."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    
    async with TestingSessionLocal() as session:
        yield session
        
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest_asyncio.fixture(scope="function")
async def client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    """Provide an async test client."""
    
    async def override_get_db():
        yield db_session
        
    app.dependency_overrides[get_db] = override_get_db
    
    from httpx import ASGITransport
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
        
    app.dependency_overrides.clear()


@pytest.fixture
def sample_event_factory():
    """Factory to generate sample valid events."""
    import uuid
    from datetime import datetime, timezone
    
    def _create_event(
        event_type="ENTRY",
        visitor_id="VIS_123",
        is_staff=False,
        time_offset_min=0,
        store_id="STORE_BLR_002"
    ):
        ts = datetime.now(timezone.utc)
        if time_offset_min:
            import datetime as dt
            ts = ts + dt.timedelta(minutes=time_offset_min)
            
        return {
            "event_id": str(uuid.uuid4()),
            "store_id": store_id,
            "camera_id": "CAM_ENTRY_01",
            "visitor_id": visitor_id,
            "event_type": event_type,
            "timestamp": ts.strftime('%Y-%m-%dT%H:%M:%SZ'),
            "zone_id": None,
            "dwell_ms": 0,
            "is_staff": is_staff,
            "confidence": 0.95,
            "metadata": {
                "session_seq": 1
            }
        }
    
    return _create_event
