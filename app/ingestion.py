"""
Purplle Store Intelligence — Event Ingestion Endpoint
POST /events/ingest with batch processing, validation, and idempotency.
"""

import logging
from typing import List

from fastapi import APIRouter, Depends, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Event
from app.schemas import EventBatchRequest, EventBatchResponse, EventSchema

logger = logging.getLogger(__name__)

router = APIRouter(tags=["ingestion"])


@router.post("/events/ingest", response_model=EventBatchResponse)
async def ingest_events(
    batch: EventBatchRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """
    Ingest a batch of events (up to 500).
    
    - Validates each event against the Pydantic schema
    - Deduplicates by event_id (idempotent — ON CONFLICT IGNORE)
    - Skips invalid events, collects errors
    - Returns partial success response
    """
    accepted = 0
    rejected = 0
    errors = []
    
    # Store event count for middleware logging
    request.state.event_count = len(batch.events)

    for idx, event_data in enumerate(batch.events):
        try:
            # Build the ORM object
            event = Event(
                event_id=event_data.event_id,
                store_id=event_data.store_id,
                camera_id=event_data.camera_id,
                visitor_id=event_data.visitor_id,
                event_type=event_data.event_type.value,
                timestamp=event_data.timestamp,
                zone_id=event_data.zone_id,
                dwell_ms=event_data.dwell_ms,
                is_staff=event_data.is_staff,
                confidence=event_data.confidence,
                metadata_json=event_data.metadata.model_dump() if event_data.metadata else None,
            )

            # Use INSERT OR IGNORE for idempotency
            res = await db.execute(
                text(
                    """INSERT OR IGNORE INTO events 
                    (event_id, store_id, camera_id, visitor_id, event_type, 
                     timestamp, zone_id, dwell_ms, is_staff, confidence, metadata, ingested_at)
                    VALUES 
                    (:event_id, :store_id, :camera_id, :visitor_id, :event_type,
                     :timestamp, :zone_id, :dwell_ms, :is_staff, :confidence, :metadata, datetime('now'))"""
                ),
                {
                    "event_id": event.event_id,
                    "store_id": event.store_id,
                    "camera_id": event.camera_id,
                    "visitor_id": event.visitor_id,
                    "event_type": event.event_type,
                    "timestamp": event.timestamp,
                    "zone_id": event.zone_id,
                    "dwell_ms": event.dwell_ms,
                    "is_staff": event.is_staff,
                    "confidence": event.confidence,
                    "metadata": _serialize_metadata(event.metadata_json),
                },
            )
            if res.rowcount > 0:
                accepted += 1

        except Exception as e:
            rejected += 1
            errors.append({
                "index": idx,
                "event_id": event_data.event_id if hasattr(event_data, 'event_id') else None,
                "error": str(e),
            })
            logger.warning(f"Event {idx} rejected: {e}")

    await db.commit()
    
    logger.info(f"Ingestion complete: accepted={accepted}, rejected={rejected}")
    return EventBatchResponse(
        accepted=accepted,
        rejected=rejected,
        errors=errors,
    )


def _serialize_metadata(metadata) -> str:
    """Serialize metadata to JSON string for storage."""
    import json
    if metadata is None:
        return "{}"
    if isinstance(metadata, str):
        return metadata
    return json.dumps(metadata)
