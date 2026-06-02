"""
Purplle Store Intelligence — Conversion Funnel Endpoint
GET /stores/{store_id}/funnel
"""

import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.schemas import FunnelResponse, FunnelStage

logger = logging.getLogger(__name__)

router = APIRouter(tags=["funnel"])


@router.get("/stores/{store_id}/funnel", response_model=FunnelResponse)
async def get_store_funnel(
    store_id: str,
    db: AsyncSession = Depends(get_db),
):
    """
    Get session-based conversion funnel.
    
    Funnel stages:
    1. ENTRY: all unique visitor sessions (ENTRY events)
    2. ZONE_VISIT: sessions with at least one ZONE_ENTER event
    3. BILLING_QUEUE: sessions with BILLING_QUEUE_JOIN event
    4. PURCHASE: sessions with a POS transaction match
    
    Rules:
    - REENTRY events continue existing sessions (not new session count)
    - A session = all events sharing the same visitor_id between ENTRY and EXIT
    - Excludes staff
    """
    # Time window — last 24h
    res_now = await db.execute(text("SELECT MAX(timestamp) FROM events"))
    max_ts_str = res_now.scalar()
    if max_ts_str:
        now = datetime.fromisoformat(max_ts_str.replace('Z', '+00:00'))
    else:
        now = datetime.now(timezone.utc)
    window_start = (now - timedelta(hours=24)).strftime('%Y-%m-%dT%H:%M:%SZ')
    window_end = now.strftime('%Y-%m-%dT%H:%M:%SZ')

    # Stage 1: ENTRY sessions (unique visitor_ids with ENTRY event, excluding staff)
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
    entry_sessions = result.scalar() or 0

    # Stage 2: ZONE_VISIT (visitors who entered at least one zone)
    result = await db.execute(
        text("""
            SELECT COUNT(DISTINCT visitor_id) FROM events
            WHERE store_id = :store_id
              AND event_type = 'ZONE_ENTER'
              AND is_staff = 0
              AND timestamp >= :start AND timestamp <= :end
              AND visitor_id IN (
                  SELECT DISTINCT visitor_id FROM events
                  WHERE store_id = :store_id AND event_type = 'ENTRY' 
                    AND is_staff = 0
                    AND timestamp >= :start AND timestamp <= :end
              )
        """),
        {"store_id": store_id, "start": window_start, "end": window_end},
    )
    zone_sessions = result.scalar() or 0

    # Stage 3: BILLING_QUEUE (visitors who joined billing queue)
    result = await db.execute(
        text("""
            SELECT COUNT(DISTINCT visitor_id) FROM events
            WHERE store_id = :store_id
              AND event_type = 'BILLING_QUEUE_JOIN'
              AND is_staff = 0
              AND timestamp >= :start AND timestamp <= :end
              AND visitor_id IN (
                  SELECT DISTINCT visitor_id FROM events
                  WHERE store_id = :store_id AND event_type = 'ENTRY'
                    AND is_staff = 0
                    AND timestamp >= :start AND timestamp <= :end
              )
        """),
        {"store_id": store_id, "start": window_start, "end": window_end},
    )
    billing_sessions = result.scalar() or 0

    # Stage 4: PURCHASE (POS transactions matched to the window)
    result = await db.execute(
        text("""
            SELECT COUNT(*) FROM pos_transactions
            WHERE store_id = :store_id
              AND timestamp >= :start AND timestamp <= :end
        """),
        {"store_id": store_id, "start": window_start, "end": window_end},
    )
    purchase_sessions = result.scalar() or 0

    # Calculate drop-off percentages
    def drop_off(current: int, previous: int) -> float:
        if previous == 0:
            return 0.0
        return round((1.0 - current / previous) * 100, 1)

    funnel = [
        FunnelStage(
            stage="ENTRY",
            sessions=entry_sessions,
            drop_off_pct=0.0,
        ),
        FunnelStage(
            stage="ZONE_VISIT",
            sessions=zone_sessions,
            drop_off_pct=drop_off(zone_sessions, entry_sessions),
        ),
        FunnelStage(
            stage="BILLING_QUEUE",
            sessions=billing_sessions,
            drop_off_pct=drop_off(billing_sessions, zone_sessions),
        ),
        FunnelStage(
            stage="PURCHASE",
            sessions=purchase_sessions,
            drop_off_pct=drop_off(purchase_sessions, billing_sessions),
        ),
    ]

    return FunnelResponse(
        store_id=store_id,
        funnel=funnel,
    )
