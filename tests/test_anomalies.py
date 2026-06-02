# PROMPT: Generate pytest cases for anomaly detection endpoint testing queue spikes, dead zones, and stale feeds.
# CHANGES MADE: Integrated with DB fixture to set up historical state correctly for rolling average comparisons.

import json
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.mark.asyncio
async def test_queue_spike(client: AsyncClient, sample_event_factory, db_session: AsyncSession):
    """Test queue_depth=10, 7-day avg=3 -> BILLING_QUEUE_SPIKE CRITICAL."""
    store_id = "STORE_Q_TEST"
    now = datetime.now(timezone.utc)
    
    # Insert historical data (avg ~3) over last 7 days
    for days_ago in range(1, 6):
        past_time = now - timedelta(days=days_ago)
        await db_session.execute(
            text("""
                INSERT INTO events (event_id, store_id, camera_id, visitor_id, event_type, timestamp, metadata)
                VALUES (:id, :store, 'CAM_B', 'VIS_OLD', 'BILLING_QUEUE_JOIN', :ts, :meta)
            """),
            {
                "id": f"OLD_{days_ago}",
                "store": store_id,
                "ts": past_time.strftime('%Y-%m-%dT%H:%M:%SZ'),
                "meta": json.dumps({"queue_depth": 3})
            }
        )
    
    # Insert current spike (10)
    await db_session.execute(
        text("""
            INSERT INTO events (event_id, store_id, camera_id, visitor_id, event_type, timestamp, metadata)
            VALUES ('NEW_1', :store, 'CAM_B', 'VIS_NEW', 'BILLING_QUEUE_JOIN', :ts, :meta)
        """),
        {
            "store": store_id,
            "ts": now.strftime('%Y-%m-%dT%H:%M:%SZ'),
            "meta": json.dumps({"queue_depth": 10})
        }
    )
    await db_session.commit()
    
    # Check anomalies
    res = await client.get(f"/stores/{store_id}/anomalies")
    assert res.status_code == 200
    data = res.json()
    
    spike_anomalies = [a for a in data["anomalies"] if a["type"] == "BILLING_QUEUE_SPIKE"]
    assert len(spike_anomalies) == 1
    assert spike_anomalies[0]["severity"] == "CRITICAL"


@pytest.mark.asyncio
async def test_dead_zone(client: AsyncClient, sample_event_factory, db_session: AsyncSession):
    """Test no ZONE_ENTER for 31 minutes -> DEAD_ZONE INFO anomaly."""
    store_id = "STORE_Z_TEST"
    now = datetime.now(timezone.utc)
    
    # Zone with recent activity (10 mins ago) - SHOULD NOT TRIGGER
    t_10 = now - timedelta(minutes=10)
    await db_session.execute(
        text("""
            INSERT INTO events (event_id, store_id, camera_id, visitor_id, event_type, timestamp, zone_id)
            VALUES ('Z1', :store, 'CAM_1', 'VIS_1', 'ZONE_ENTER', :ts, 'ACTIVE_ZONE')
        """),
        {"store": store_id, "ts": t_10.strftime('%Y-%m-%dT%H:%M:%SZ')}
    )
    
    # Zone with NO recent activity (40 mins ago) - SHOULD TRIGGER
    t_40 = now - timedelta(minutes=40)
    await db_session.execute(
        text("""
            INSERT INTO events (event_id, store_id, camera_id, visitor_id, event_type, timestamp, zone_id)
            VALUES ('Z2', :store, 'CAM_1', 'VIS_2', 'ZONE_ENTER', :ts, 'DEAD_ZONE')
        """),
        {"store": store_id, "ts": t_40.strftime('%Y-%m-%dT%H:%M:%SZ')}
    )
    
    # Dummy event to advance the database's clock to `now`
    await db_session.execute(
        text("""
            INSERT INTO events (event_id, store_id, camera_id, visitor_id, event_type, timestamp, zone_id)
            VALUES ('DUMMY', :store, 'CAM_1', 'VIS_DUMMY', 'ENTRY', :ts, NULL)
        """),
        {"store": store_id, "ts": now.strftime('%Y-%m-%dT%H:%M:%SZ')}
    )
    await db_session.commit()
    
    # Check anomalies
    res = await client.get(f"/stores/{store_id}/anomalies")
    assert res.status_code == 200
    data = res.json()
    
    dead_zones = [a for a in data["anomalies"] if a["type"] == "DEAD_ZONE"]
    assert len(dead_zones) == 1
    assert "DEAD_ZONE" in dead_zones[0]["description"]
    assert dead_zones[0]["severity"] == "INFO"


@pytest.mark.asyncio
async def test_stale_feed(client: AsyncClient, sample_event_factory, db_session: AsyncSession):
    """Test no events for 11 minutes -> STALE_FEED CRITICAL."""
    store_id = "STORE_STALE"
    now = datetime.now(timezone.utc)
    
    # Last event 15 mins ago
    t_15 = now - timedelta(minutes=15)
    await db_session.execute(
        text("""
            INSERT INTO events (event_id, store_id, camera_id, visitor_id, event_type, timestamp)
            VALUES ('S1', :store, 'CAM_1', 'VIS_1', 'ENTRY', :ts)
        """),
        {"store": store_id, "ts": t_15.strftime('%Y-%m-%dT%H:%M:%SZ')}
    )
    
    # Dummy event at `now` for a different store to advance database clock
    await db_session.execute(
        text("""
            INSERT INTO events (event_id, store_id, camera_id, visitor_id, event_type, timestamp)
            VALUES ('DUMMY_STALE', 'STORE_OTHER', 'CAM_1', 'VIS_DUMMY', 'ENTRY', :ts)
        """),
        {"ts": now.strftime('%Y-%m-%dT%H:%M:%SZ')}
    )
    await db_session.commit()
    
    # Check anomalies
    res = await client.get(f"/stores/{store_id}/anomalies")
    assert res.status_code == 200
    data = res.json()
    
    stale = [a for a in data["anomalies"] if a["type"] == "STALE_FEED"]
    assert len(stale) == 1
    assert stale[0]["severity"] == "CRITICAL"
    
    # Also check /health endpoint
    res_health = await client.get("/health")
    data_health = res_health.json()
    assert data_health["stores"][store_id]["feed_status"] == "STALE_FEED"


@pytest.mark.asyncio
async def test_conversion_drop(client: AsyncClient, sample_event_factory, db_session: AsyncSession):
    """Test today's conversion rate is low compared to 7-day average -> CONVERSION_DROP WARN."""
    store_id = "STORE_CONV_DROP"
    now = datetime.now(timezone.utc)
    
    # 7-day history: 10 visitors, 5 transactions (50% conversion)
    for i in range(10):
        t_past = now - timedelta(days=2, hours=i)
        await db_session.execute(
            text("""
                INSERT INTO events (event_id, store_id, camera_id, visitor_id, event_type, timestamp, is_staff)
                VALUES (:id, :store, 'CAM_1', :visitor, 'ENTRY', :ts, 0)
            """),
            {"id": f"H_ENTRY_{i}", "store": store_id, "visitor": f"VIS_H_{i}", "ts": t_past.strftime('%Y-%m-%dT%H:%M:%SZ')}
        )
    for i in range(5):
        t_past = now - timedelta(days=2, hours=i)
        await db_session.execute(
            text("""
                INSERT INTO pos_transactions (transaction_id, store_id, timestamp, amount)
                VALUES (:id, :store, :ts, 100.0)
            """),
            {"id": f"H_TXN_{i}", "store": store_id, "ts": t_past.strftime('%Y-%m-%dT%H:%M:%SZ')}
        )
        
    # Today's activity: 10 visitors, 1 transaction (10% conversion)
    for i in range(10):
        t_today = now - timedelta(minutes=i*10)
        await db_session.execute(
            text("""
                INSERT INTO events (event_id, store_id, camera_id, visitor_id, event_type, timestamp, is_staff)
                VALUES (:id, :store, 'CAM_1', :visitor, 'ENTRY', :ts, 0)
            """),
            {"id": f"T_ENTRY_{i}", "store": store_id, "visitor": f"VIS_T_{i}", "ts": t_today.strftime('%Y-%m-%dT%H:%M:%SZ')}
        )
    await db_session.execute(
        text("""
            INSERT INTO pos_transactions (transaction_id, store_id, timestamp, amount)
            VALUES ('T_TXN_1', :store, :ts, 100.0)
        """),
        {"store": store_id, "ts": now.strftime('%Y-%m-%dT%H:%M:%SZ')}
    )
    await db_session.commit()
    
    # Check anomalies
    res = await client.get(f"/stores/{store_id}/anomalies")
    assert res.status_code == 200
    data = res.json()
    
    conv_drops = [a for a in data["anomalies"] if a["type"] == "CONVERSION_DROP"]
    assert len(conv_drops) == 1
    assert conv_drops[0]["severity"] == "WARN"

