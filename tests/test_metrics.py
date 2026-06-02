# PROMPT: Generate pytest cases for FastAPI metrics endpoints testing conversion rates, idempotency, empty state, and staff exclusion.
# CHANGES MADE: Used the real DB models and httpx async test client fixture.

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text

from app.models import Event, PosTransaction


@pytest.mark.asyncio
async def test_ingest_idempotency(client: AsyncClient, sample_event_factory, db_session: AsyncSession):
    """Test same events ingested twice -> count unchanged."""
    events = [sample_event_factory(visitor_id=f"VIS_{i}") for i in range(5)]
    payload = {"events": events}
    
    # First ingest
    res1 = await client.post("/events/ingest", json=payload)
    assert res1.status_code == 200
    assert res1.json()["accepted"] == 5
    
    # Check DB
    result = await db_session.execute(text("SELECT COUNT(*) FROM events"))
    assert result.scalar() == 5
    
    # Second ingest (exact same payload)
    res2 = await client.post("/events/ingest", json=payload)
    assert res2.status_code == 200
    assert res2.json()["accepted"] == 0  # 0 newly accepted, they were ignored
    
    # Check DB count unchanged
    result = await db_session.execute(text("SELECT COUNT(*) FROM events"))
    assert result.scalar() == 5


@pytest.mark.asyncio
async def test_conversion_rate(client: AsyncClient, sample_event_factory, db_session: AsyncSession):
    """Test conversion rate calculation."""
    store_id = "STORE_TEST_01"
    
    # 4 unique visitors
    events = [sample_event_factory(visitor_id=f"VIS_{i}", store_id=store_id) for i in range(4)]
    await client.post("/events/ingest", json={"events": events})
    
    # 1 POS transaction today
    from datetime import datetime, timezone
    ts = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    
    await db_session.execute(
        text("INSERT INTO pos_transactions (transaction_id, store_id, timestamp, amount) VALUES ('TX1', :store, :ts, 100)"),
        {"store": store_id, "ts": ts}
    )
    await db_session.commit()
    
    # Fetch metrics
    res = await client.get(f"/stores/{store_id}/metrics")
    assert res.status_code == 200
    data = res.json()
    
    assert data["unique_visitors"] == 4
    assert data["conversion_rate"] == 0.25  # 1 / 4


@pytest.mark.asyncio
async def test_zero_purchase_store(client: AsyncClient, sample_event_factory):
    """Test 0 POS transactions -> conversion_rate=0.0 (not null/error)."""
    store_id = "STORE_ZERO"
    
    # 2 visitors, NO purchases
    events = [sample_event_factory(visitor_id=f"VIS_{i}", store_id=store_id) for i in range(2)]
    await client.post("/events/ingest", json={"events": events})
    
    res = await client.get(f"/stores/{store_id}/metrics")
    assert res.status_code == 200
    assert res.json()["conversion_rate"] == 0.0


@pytest.mark.asyncio
async def test_empty_store(client: AsyncClient):
    """Test no events for store -> returns valid JSON with zeros."""
    res = await client.get("/stores/STORE_EMPTY/metrics")
    assert res.status_code == 200
    data = res.json()
    assert data["unique_visitors"] == 0
    assert data["conversion_rate"] == 0.0
    assert data["current_queue_depth"] == 0


@pytest.mark.asyncio
async def test_staff_excluded_from_metrics(client: AsyncClient, sample_event_factory):
    """Test staff events not counted in unique_visitors."""
    store_id = "STORE_STAFF_TEST"
    
    # 1 customer, 2 staff
    events = [
        sample_event_factory(visitor_id="CUST_1", store_id=store_id, is_staff=False),
        sample_event_factory(visitor_id="STAFF_1", store_id=store_id, is_staff=True),
        sample_event_factory(visitor_id="STAFF_2", store_id=store_id, is_staff=True),
    ]
    await client.post("/events/ingest", json={"events": events})
    
    res = await client.get(f"/stores/{store_id}/metrics")
    assert res.status_code == 200
    assert res.json()["unique_visitors"] == 1  # Only the customer


@pytest.mark.asyncio
async def test_funnel_endpoint(client: AsyncClient, sample_event_factory, db_session: AsyncSession):
    """Test conversion funnel endpoint."""
    store_id = "STORE_FUNNEL_TEST"
    
    # Ingest some events representing funnel stages
    # Session 1: Entry -> Zone Visit -> Queue -> Purchase
    events = [
        sample_event_factory(visitor_id="VIS_1", store_id=store_id, event_type="ENTRY"),
        sample_event_factory(visitor_id="VIS_1", store_id=store_id, event_type="ZONE_ENTER"),
        sample_event_factory(visitor_id="VIS_1", store_id=store_id, event_type="BILLING_QUEUE_JOIN"),
    ]
    await client.post("/events/ingest", json={"events": events})
    
    # Ingest a POS transaction for the visitor
    from datetime import datetime, timezone
    ts = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    await db_session.execute(
        text("INSERT INTO pos_transactions (transaction_id, store_id, timestamp, amount) VALUES ('TX_F1', :store, :ts, 50.0)"),
        {"store": store_id, "ts": ts}
    )
    await db_session.commit()
    
    res = await client.get(f"/stores/{store_id}/funnel")
    assert res.status_code == 200
    data = res.json()
    assert data["store_id"] == store_id
    assert len(data["funnel"]) == 4
    
    # Check sessions count for stages
    stages = {stage["stage"]: stage for stage in data["funnel"]}
    assert stages["ENTRY"]["sessions"] == 1
    assert stages["ZONE_VISIT"]["sessions"] == 1
    assert stages["BILLING_QUEUE"]["sessions"] == 1
    assert stages["PURCHASE"]["sessions"] == 1


@pytest.mark.asyncio
async def test_heatmap_endpoint(client: AsyncClient, sample_event_factory):
    """Test zone heatmap endpoint."""
    store_id = "STORE_HEATMAP_TEST"
    
    # Ingest some exit/dwell events
    events = [
        sample_event_factory(visitor_id="VIS_1", store_id=store_id, event_type="ENTRY"),
        sample_event_factory(visitor_id="VIS_1", store_id=store_id, event_type="ZONE_EXIT"),
        sample_event_factory(visitor_id="VIS_2", store_id=store_id, event_type="ENTRY"),
        sample_event_factory(visitor_id="VIS_2", store_id=store_id, event_type="ZONE_EXIT"),
    ]
    events[1]["zone_id"] = "SKINCARE"
    events[1]["dwell_ms"] = 30000
    events[3]["zone_id"] = "SKINCARE"
    events[3]["dwell_ms"] = 10000
    
    await client.post("/events/ingest", json={"events": events})
    
    res = await client.get(f"/stores/{store_id}/heatmap")
    assert res.status_code == 200
    data = res.json()
    assert data["store_id"] == store_id
    assert len(data["zones"]) == 1
    assert data["zones"][0]["zone_id"] == "SKINCARE"
    assert data["zones"][0]["visit_frequency"] == 2
    assert data["zones"][0]["avg_dwell_seconds"] == 20.0  # (30 + 10) / 2 = 20s
    assert data["zones"][0]["normalised_score"] == 100


@pytest.mark.asyncio
async def test_health_endpoint(client: AsyncClient, sample_event_factory):
    """Test system health endpoint."""
    store_id = "STORE_HEALTH_TEST"
    events = [
        sample_event_factory(visitor_id="VIS_1", store_id=store_id, event_type="ENTRY"),
    ]
    await client.post("/events/ingest", json={"events": events})
    
    res = await client.get("/health")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "OK"
    assert store_id in data["stores"]
    assert data["stores"][store_id]["feed_status"] == "OK"
    assert data["stores"][store_id]["events_last_hour"] == 1


@pytest.mark.asyncio
async def test_metrics_advanced(client: AsyncClient, sample_event_factory):
    """Test advanced metrics calculations like abandonment rate and queue depth."""
    store_id = "STORE_ADV_TEST"
    
    # 2 entries, 2 queue joins, 1 queue abandon
    events = [
        sample_event_factory(visitor_id="VIS_1", store_id=store_id, event_type="ENTRY"),
        sample_event_factory(visitor_id="VIS_2", store_id=store_id, event_type="ENTRY"),
        sample_event_factory(visitor_id="VIS_1", store_id=store_id, event_type="BILLING_QUEUE_JOIN"),
        sample_event_factory(visitor_id="VIS_2", store_id=store_id, event_type="BILLING_QUEUE_JOIN"),
        sample_event_factory(visitor_id="VIS_1", store_id=store_id, event_type="BILLING_QUEUE_ABANDON"),
    ]
    events[2]["metadata"] = {"queue_depth": 2}
    events[3]["metadata"] = {"queue_depth": 3}
    
    await client.post("/events/ingest", json={"events": events})
    
    res = await client.get(f"/stores/{store_id}/metrics")
    assert res.status_code == 200
    data = res.json()
    assert data["current_queue_depth"] == 3  # The latest one
    assert data["abandonment_rate"] == 0.5  # 1 abandon / 2 joins

