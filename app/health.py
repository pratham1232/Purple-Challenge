"""
Purplle Store Intelligence — Health Check Endpoint
GET /health
"""

import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.schemas import HealthResponse, StoreHealth

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health_check(db: AsyncSession = Depends(get_db)):
    """
    Get system health status.
    
    Checks database connectivity and recent event ingestion status per store.
    """
    res_now = await db.execute(text("SELECT MAX(timestamp) FROM events"))
    max_ts_str = res_now.scalar()
    if max_ts_str:
        now = datetime.fromisoformat(max_ts_str.replace('Z', '+00:00'))
    else:
        now = datetime.now(timezone.utc)
    one_hour_ago = (now - timedelta(hours=1)).strftime('%Y-%m-%dT%H:%M:%SZ')
    ten_min_ago = (now - timedelta(minutes=10)).strftime('%Y-%m-%dT%H:%M:%SZ')

    status = "OK"
    stores = {}

    try:
        # Check DB connection by querying stores
        result = await db.execute(
            text("SELECT DISTINCT store_id FROM events")
        )
        all_stores = [row[0] for row in result.fetchall()]

        for store_id in all_stores:
            # Get last event timestamp
            res_last = await db.execute(
                text("""
                    SELECT MAX(timestamp) FROM events
                    WHERE store_id = :store_id
                """),
                {"store_id": store_id}
            )
            last_event = res_last.scalar()

            # Get events in last hour
            res_hour = await db.execute(
                text("""
                    SELECT COUNT(*) FROM events
                    WHERE store_id = :store_id AND timestamp >= :since
                """),
                {"store_id": store_id, "since": one_hour_ago}
            )
            events_hour = res_hour.scalar() or 0

            # Determine feed status
            feed_status = "OK"
            if last_event:
                # If last event is older than 10 minutes -> STALE_FEED
                if last_event < ten_min_ago:
                    feed_status = "STALE_FEED"
            else:
                feed_status = "NO_DATA"

            stores[store_id] = StoreHealth(
                last_event_at=last_event,
                feed_status=feed_status,
                events_last_hour=events_hour,
            )

    except Exception as e:
        logger.error(f"Health check failed: {e}")
        status = "DEGRADED"

    return HealthResponse(
        status=status,
        stores=stores,
    )
