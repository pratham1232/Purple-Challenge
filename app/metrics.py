"""
Purplle Store Intelligence — Metrics Endpoint
GET /stores/{store_id}/metrics
"""

import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.schemas import MetricsResponse

logger = logging.getLogger(__name__)

router = APIRouter(tags=["metrics"])


@router.get("/stores/{store_id}/metrics", response_model=MetricsResponse)
async def get_store_metrics(
    store_id: str,
    db: AsyncSession = Depends(get_db),
):
    """
    Get store metrics for today (or last 24h if no data today).
    
    Returns: unique visitors, conversion rate, avg dwell per zone,
    current queue depth, and abandonment rate.
    All metrics EXCLUDE staff (is_staff=true).
    """
    # Determine time window
    res_now = await db.execute(
        text("SELECT MAX(timestamp) FROM events")
    )
    max_ts_str = res_now.scalar()
    if max_ts_str:
        now = datetime.fromisoformat(max_ts_str.replace('Z', '+00:00'))
    else:
        now = datetime.now(timezone.utc)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    today_start_str = today_start.strftime('%Y-%m-%dT%H:%M:%SZ')
    today_end_str = now.strftime('%Y-%m-%dT%H:%M:%SZ')

    # Check if there's data for today
    result = await db.execute(
        text("""
            SELECT COUNT(*) FROM events 
            WHERE store_id = :store_id AND timestamp >= :start AND is_staff = 0
        """),
        {"store_id": store_id, "start": today_start_str},
    )
    count_today = result.scalar() or 0

    if count_today == 0:
        # Fall back to last 24 hours
        window_start = (now - timedelta(hours=24)).strftime('%Y-%m-%dT%H:%M:%SZ')
        window_end = today_end_str
    else:
        window_start = today_start_str
        window_end = today_end_str

    window = f"{window_start}/{window_end}"

    # 1. Unique visitors (ENTRY events, is_staff=false, deduplicated by visitor_id)
    result = await db.execute(
        text("""
            SELECT COUNT(DISTINCT visitor_id) FROM events
            WHERE store_id = :store_id 
              AND event_type = 'ENTRY' 
              AND is_staff = 0
              AND timestamp >= :start AND timestamp <= :end
        """),
        {"store_id": store_id, "start": window_start, "end": window_end},
    )
    unique_visitors = result.scalar() or 0

    # 2. Conversion rate (visitors with POS match / unique_visitors)
    result = await db.execute(
        text("""
            SELECT COUNT(*) FROM pos_transactions
            WHERE store_id = :store_id 
              AND timestamp >= :start AND timestamp <= :end
        """),
        {"store_id": store_id, "start": window_start, "end": window_end},
    )
    pos_count = result.scalar() or 0
    conversion_rate = round(pos_count / unique_visitors, 4) if unique_visitors > 0 else 0.0

    # 3. Average dwell per zone
    result = await db.execute(
        text("""
            SELECT zone_id, AVG(dwell_ms) as avg_dwell
            FROM events
            WHERE store_id = :store_id 
              AND event_type = 'ZONE_EXIT'
              AND is_staff = 0
              AND zone_id IS NOT NULL
              AND timestamp >= :start AND timestamp <= :end
            GROUP BY zone_id
        """),
        {"store_id": store_id, "start": window_start, "end": window_end},
    )
    avg_dwell_per_zone = {}
    for row in result.fetchall():
        zone_id = row[0]
        avg_ms = row[1] or 0
        avg_dwell_per_zone[zone_id] = round(avg_ms / 1000.0, 1)  # Convert ms to seconds

    # 4. Current queue depth (latest from BILLING_QUEUE_JOIN events)
    result = await db.execute(
        text("""
            SELECT metadata FROM events
            WHERE store_id = :store_id 
              AND event_type = 'BILLING_QUEUE_JOIN'
              AND timestamp >= :start AND timestamp <= :end
            ORDER BY timestamp DESC
            LIMIT 1
        """),
        {"store_id": store_id, "start": window_start, "end": window_end},
    )
    row = result.fetchone()
    current_queue_depth = 0
    if row and row[0]:
        import json
        try:
            meta = json.loads(row[0]) if isinstance(row[0], str) else row[0]
            current_queue_depth = meta.get("queue_depth", 0) or 0
        except (json.JSONDecodeError, TypeError):
            pass

    # 5. Abandonment rate
    result = await db.execute(
        text("""
            SELECT 
                SUM(CASE WHEN event_type = 'BILLING_QUEUE_JOIN' THEN 1 ELSE 0 END) as joins,
                SUM(CASE WHEN event_type = 'BILLING_QUEUE_ABANDON' THEN 1 ELSE 0 END) as abandons
            FROM events
            WHERE store_id = :store_id 
              AND event_type IN ('BILLING_QUEUE_JOIN', 'BILLING_QUEUE_ABANDON')
              AND is_staff = 0
              AND timestamp >= :start AND timestamp <= :end
        """),
        {"store_id": store_id, "start": window_start, "end": window_end},
    )
    row = result.fetchone()
    joins = (row[0] or 0) if row else 0
    abandons = (row[1] or 0) if row else 0
    abandonment_rate = round(abandons / joins, 4) if joins > 0 else 0.0

    return MetricsResponse(
        store_id=store_id,
        window=window,
        unique_visitors=unique_visitors,
        conversion_rate=conversion_rate,
        avg_dwell_per_zone=avg_dwell_per_zone,
        current_queue_depth=current_queue_depth,
        abandonment_rate=abandonment_rate,
    )
