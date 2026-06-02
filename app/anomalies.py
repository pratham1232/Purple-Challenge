"""
Purplle Store Intelligence — Anomaly Detection Endpoint
GET /stores/{store_id}/anomalies
"""

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.schemas import AnomaliesResponse, AnomalyEntry

logger = logging.getLogger(__name__)

router = APIRouter(tags=["anomalies"])


@router.get("/stores/{store_id}/anomalies", response_model=AnomaliesResponse)
async def get_store_anomalies(
    store_id: str,
    db: AsyncSession = Depends(get_db),
):
    """
    Detect and return active anomalies for a store.
    
    Anomaly types:
    - BILLING_QUEUE_SPIKE: queue_depth > 2x rolling 7-day avg → WARN; >3x → CRITICAL
    - CONVERSION_DROP: today's conversion < 0.7x rolling 7-day avg → WARN
    - DEAD_ZONE: no ZONE_ENTER for a zone in 30+ minutes → INFO
    - STALE_FEED: no events ingested for 10+ minutes → CRITICAL
    """
    anomalies = []
    res_now = await db.execute(
        text("SELECT MAX(timestamp) FROM events")
    )
    max_ts_str = res_now.scalar()
    if max_ts_str:
        now = datetime.fromisoformat(max_ts_str.replace('Z', '+00:00'))
    else:
        now = datetime.now(timezone.utc)
    now_str = now.strftime('%Y-%m-%dT%H:%M:%SZ')

    # 1. BILLING_QUEUE_SPIKE
    queue_anomaly = await _check_queue_spike(db, store_id, now, now_str)
    if queue_anomaly:
        anomalies.append(queue_anomaly)

    # 2. CONVERSION_DROP
    conversion_anomaly = await _check_conversion_drop(db, store_id, now, now_str)
    if conversion_anomaly:
        anomalies.append(conversion_anomaly)

    # 3. DEAD_ZONE
    dead_zone_anomalies = await _check_dead_zones(db, store_id, now, now_str)
    anomalies.extend(dead_zone_anomalies)

    # 4. STALE_FEED
    stale_anomaly = await _check_stale_feed(db, store_id, now, now_str)
    if stale_anomaly:
        anomalies.append(stale_anomaly)

    return AnomaliesResponse(
        store_id=store_id,
        anomalies=anomalies,
    )


async def _check_queue_spike(
    db: AsyncSession, store_id: str, now: datetime, now_str: str
) -> AnomalyEntry | None:
    """Check for billing queue spike anomaly."""
    # Get current queue depth
    result = await db.execute(
        text("""
            SELECT metadata FROM events
            WHERE store_id = :store_id
              AND event_type = 'BILLING_QUEUE_JOIN'
            ORDER BY timestamp DESC
            LIMIT 1
        """),
        {"store_id": store_id},
    )
    row = result.fetchone()
    if not row or not row[0]:
        return None

    try:
        meta = json.loads(row[0]) if isinstance(row[0], str) else row[0]
        current_depth = meta.get("queue_depth", 0) or 0
    except (json.JSONDecodeError, TypeError):
        return None

    if current_depth == 0:
        return None

    # Get 7-day average queue depth
    seven_days_ago = (now - timedelta(days=7)).strftime('%Y-%m-%dT%H:%M:%SZ')
    result = await db.execute(
        text("""
            SELECT AVG(
                CAST(
                    json_extract(metadata, '$.queue_depth') AS REAL
                )
            ) FROM events
            WHERE store_id = :store_id
              AND event_type = 'BILLING_QUEUE_JOIN'
              AND timestamp >= :start AND timestamp < :now
        """),
        {"store_id": store_id, "start": seven_days_ago, "now": now_str},
    )
    avg_depth = result.scalar() or 0
    
    if avg_depth <= 0:
        avg_depth = 1  # Avoid division by zero

    ratio = current_depth / avg_depth

    if ratio > 3:
        severity = "CRITICAL"
    elif ratio > 2:
        severity = "WARN"
    else:
        return None

    return AnomalyEntry(
        anomaly_id=str(uuid.uuid4()),
        type="BILLING_QUEUE_SPIKE",
        severity=severity,
        detected_at=now_str,
        description=f"Queue depth reached {current_depth} — {ratio:.1f}x above 7-day average of {avg_depth:.1f}",
        suggested_action="Open additional billing counter or redirect customers",
    )


async def _check_conversion_drop(
    db: AsyncSession, store_id: str, now: datetime, now_str: str
) -> AnomalyEntry | None:
    """Check for conversion rate drop anomaly."""
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    today_start_str = today_start.strftime('%Y-%m-%dT%H:%M:%SZ')

    # Today's visitors
    result = await db.execute(
        text("""
            SELECT COUNT(DISTINCT visitor_id) FROM events
            WHERE store_id = :store_id
              AND event_type = 'ENTRY'
              AND is_staff = 0
              AND timestamp >= :start
        """),
        {"store_id": store_id, "start": today_start_str},
    )
    today_visitors = result.scalar() or 0
    
    if today_visitors == 0:
        return None

    # Today's purchases
    result = await db.execute(
        text("""
            SELECT COUNT(*) FROM pos_transactions
            WHERE store_id = :store_id
              AND timestamp >= :start
        """),
        {"store_id": store_id, "start": today_start_str},
    )
    today_purchases = result.scalar() or 0
    today_conversion = today_purchases / today_visitors

    # 7-day average conversion
    seven_days_ago = (now - timedelta(days=7)).strftime('%Y-%m-%dT%H:%M:%SZ')
    result = await db.execute(
        text("""
            SELECT COUNT(DISTINCT visitor_id) FROM events
            WHERE store_id = :store_id
              AND event_type = 'ENTRY'
              AND is_staff = 0
              AND timestamp >= :start AND timestamp < :end
        """),
        {"store_id": store_id, "start": seven_days_ago, "end": today_start_str},
    )
    hist_visitors = result.scalar() or 0

    result = await db.execute(
        text("""
            SELECT COUNT(*) FROM pos_transactions
            WHERE store_id = :store_id
              AND timestamp >= :start AND timestamp < :end
        """),
        {"store_id": store_id, "start": seven_days_ago, "end": today_start_str},
    )
    hist_purchases = result.scalar() or 0

    if hist_visitors == 0:
        return None

    hist_conversion = hist_purchases / hist_visitors

    if hist_conversion <= 0:
        return None

    ratio = today_conversion / hist_conversion
    if ratio < 0.7:
        return AnomalyEntry(
            anomaly_id=str(uuid.uuid4()),
            type="CONVERSION_DROP",
            severity="WARN",
            detected_at=now_str,
            description=(
                f"Today's conversion rate ({today_conversion:.1%}) is "
                f"{ratio:.1%} of 7-day average ({hist_conversion:.1%})"
            ),
            suggested_action="Review store layout, staffing levels, and promotional displays",
        )

    return None


async def _check_dead_zones(
    db: AsyncSession, store_id: str, now: datetime, now_str: str
) -> list[AnomalyEntry]:
    """Check for dead zones (no activity in 30+ minutes)."""
    anomalies = []
    thirty_min_ago = (now - timedelta(minutes=30)).strftime('%Y-%m-%dT%H:%M:%SZ')

    # Get all known zones
    result = await db.execute(
        text("""
            SELECT DISTINCT zone_id FROM events
            WHERE store_id = :store_id
              AND zone_id IS NOT NULL
        """),
        {"store_id": store_id},
    )
    all_zones = [row[0] for row in result.fetchall()]

    # Get zones with recent activity
    result = await db.execute(
        text("""
            SELECT DISTINCT zone_id FROM events
            WHERE store_id = :store_id
              AND event_type = 'ZONE_ENTER'
              AND timestamp >= :since
              AND zone_id IS NOT NULL
        """),
        {"store_id": store_id, "since": thirty_min_ago},
    )
    active_zones = {row[0] for row in result.fetchall()}

    for zone in all_zones:
        if zone not in active_zones and zone != "ENTRANCE":
            anomalies.append(AnomalyEntry(
                anomaly_id=str(uuid.uuid4()),
                type="DEAD_ZONE",
                severity="INFO",
                detected_at=now_str,
                description=f"No visitor activity in zone '{zone}' for 30+ minutes",
                suggested_action=f"Check if zone '{zone}' needs better signage or product placement",
            ))

    return anomalies


async def _check_stale_feed(
    db: AsyncSession, store_id: str, now: datetime, now_str: str
) -> AnomalyEntry | None:
    """Check for stale feed (no events in 10+ minutes)."""
    ten_min_ago = (now - timedelta(minutes=10)).strftime('%Y-%m-%dT%H:%M:%SZ')

    result = await db.execute(
        text("""
            SELECT COUNT(*) FROM events
            WHERE store_id = :store_id
              AND timestamp >= :since
        """),
        {"store_id": store_id, "since": ten_min_ago},
    )
    recent_count = result.scalar() or 0

    # Only flag stale feed if the store has ANY events (otherwise it's just empty)
    result = await db.execute(
        text("""
            SELECT COUNT(*) FROM events WHERE store_id = :store_id
        """),
        {"store_id": store_id},
    )
    total_events = result.scalar() or 0

    if total_events > 0 and recent_count == 0:
        return AnomalyEntry(
            anomaly_id=str(uuid.uuid4()),
            type="STALE_FEED",
            severity="CRITICAL",
            detected_at=now_str,
            description=f"No events received from store {store_id} in the last 10 minutes",
            suggested_action="Check camera connections, network connectivity, and detection pipeline status",
        )

    return None
