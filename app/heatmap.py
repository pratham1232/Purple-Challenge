"""
Purplle Store Intelligence — Zone Heatmap Endpoint
GET /stores/{store_id}/heatmap
"""

import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.schemas import HeatmapResponse, ZoneHeatmapEntry

logger = logging.getLogger(__name__)

router = APIRouter(tags=["heatmap"])


@router.get("/stores/{store_id}/heatmap", response_model=HeatmapResponse)
async def get_store_heatmap(
    store_id: str,
    db: AsyncSession = Depends(get_db),
):
    """
    Get zone heatmap with visit frequency, average dwell, and normalised scores.
    
    data_confidence: HIGH if >=20 sessions, LOW otherwise.
    normalised_score: 0-100, normalised across all zones in this store.
    """
    res_now = await db.execute(text("SELECT MAX(timestamp) FROM events"))
    max_ts_str = res_now.scalar()
    if max_ts_str:
        now = datetime.fromisoformat(max_ts_str.replace('Z', '+00:00'))
    else:
        now = datetime.now(timezone.utc)
    window_start = (now - timedelta(hours=24)).strftime('%Y-%m-%dT%H:%M:%SZ')
    window_end = now.strftime('%Y-%m-%dT%H:%M:%SZ')

    # Count total sessions for confidence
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
    total_sessions = result.scalar() or 0
    data_confidence = "HIGH" if total_sessions >= 20 else "LOW"

    # Get zone visit frequency (unique visitor sessions per zone)
    result = await db.execute(
        text("""
            SELECT 
                zone_id,
                COUNT(DISTINCT visitor_id) as visit_frequency,
                AVG(dwell_ms) as avg_dwell_ms
            FROM events
            WHERE store_id = :store_id
              AND event_type = 'ZONE_EXIT'
              AND is_staff = 0
              AND zone_id IS NOT NULL
              AND timestamp >= :start AND timestamp <= :end
            GROUP BY zone_id
            ORDER BY visit_frequency DESC
        """),
        {"store_id": store_id, "start": window_start, "end": window_end},
    )

    zones_data = []
    max_frequency = 0
    
    for row in result.fetchall():
        zone_id = row[0]
        visit_frequency = row[1] or 0
        avg_dwell_ms = row[2] or 0
        avg_dwell_seconds = round(avg_dwell_ms / 1000.0, 1)
        
        max_frequency = max(max_frequency, visit_frequency)
        zones_data.append({
            "zone_id": zone_id,
            "visit_frequency": visit_frequency,
            "avg_dwell_seconds": avg_dwell_seconds,
        })

    # Normalise scores (0-100)
    zones = []
    for zd in zones_data:
        normalised = int(round(zd["visit_frequency"] / max_frequency * 100)) if max_frequency > 0 else 0
        zones.append(ZoneHeatmapEntry(
            zone_id=zd["zone_id"],
            visit_frequency=zd["visit_frequency"],
            avg_dwell_seconds=zd["avg_dwell_seconds"],
            normalised_score=normalised,
        ))

    return HeatmapResponse(
        store_id=store_id,
        data_confidence=data_confidence,
        zones=zones,
    )
