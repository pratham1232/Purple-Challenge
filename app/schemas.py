"""
Purplle Store Intelligence — Pydantic Schemas
Request/response validation models for the API.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional
from enum import Enum

from pydantic import BaseModel, Field, field_validator


class EventType(str, Enum):
    """Valid event types."""
    ENTRY = "ENTRY"
    EXIT = "EXIT"
    ZONE_ENTER = "ZONE_ENTER"
    ZONE_EXIT = "ZONE_EXIT"
    ZONE_DWELL = "ZONE_DWELL"
    BILLING_QUEUE_JOIN = "BILLING_QUEUE_JOIN"
    BILLING_QUEUE_ABANDON = "BILLING_QUEUE_ABANDON"
    REENTRY = "REENTRY"


class EventMetadata(BaseModel):
    """Event metadata sub-schema."""
    queue_depth: Optional[int] = None
    sku_zone: Optional[str] = None
    session_seq: Optional[int] = Field(default=1, ge=1)


class EventSchema(BaseModel):
    """Schema for a single event — used for ingestion validation."""
    event_id: str = Field(..., min_length=1, max_length=36)
    store_id: str = Field(..., min_length=1, max_length=50)
    camera_id: str = Field(..., min_length=1, max_length=50)
    visitor_id: str = Field(..., min_length=1, max_length=50)
    event_type: EventType
    timestamp: str = Field(..., min_length=1)
    zone_id: Optional[str] = None
    dwell_ms: int = Field(default=0, ge=0)
    is_staff: bool = False
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    metadata: Optional[EventMetadata] = None

    @field_validator('timestamp')
    @classmethod
    def validate_timestamp(cls, v: str) -> str:
        """Validate ISO-8601 timestamp format."""
        try:
            # Try parsing — accept common ISO formats
            if v.endswith('Z'):
                datetime.fromisoformat(v.replace('Z', '+00:00'))
            else:
                datetime.fromisoformat(v)
        except ValueError:
            raise ValueError(f"Invalid ISO-8601 timestamp: {v}")
        return v


class EventBatchRequest(BaseModel):
    """Request schema for batch event ingestion."""
    events: List[EventSchema] = Field(..., max_length=500)


class EventBatchResponse(BaseModel):
    """Response schema for batch event ingestion."""
    accepted: int = 0
    rejected: int = 0
    errors: List[Dict[str, Any]] = Field(default_factory=list)


class MetricsResponse(BaseModel):
    """Response schema for store metrics."""
    store_id: str
    window: str
    unique_visitors: int = 0
    conversion_rate: float = 0.0
    avg_dwell_per_zone: Dict[str, float] = Field(default_factory=dict)
    current_queue_depth: int = 0
    abandonment_rate: float = 0.0


class FunnelStage(BaseModel):
    """Single funnel stage."""
    stage: str
    sessions: int = 0
    drop_off_pct: float = 0.0


class FunnelResponse(BaseModel):
    """Response schema for conversion funnel."""
    store_id: str
    funnel: List[FunnelStage] = Field(default_factory=list)


class ZoneHeatmapEntry(BaseModel):
    """Single zone in the heatmap."""
    zone_id: str
    visit_frequency: int = 0
    avg_dwell_seconds: float = 0.0
    normalised_score: int = 0


class HeatmapResponse(BaseModel):
    """Response schema for zone heatmap."""
    store_id: str
    data_confidence: str = "LOW"
    zones: List[ZoneHeatmapEntry] = Field(default_factory=list)


class AnomalyEntry(BaseModel):
    """Single anomaly."""
    anomaly_id: str
    type: str
    severity: str  # INFO | WARN | CRITICAL
    detected_at: str
    description: str
    suggested_action: str


class AnomaliesResponse(BaseModel):
    """Response schema for anomalies."""
    store_id: str
    anomalies: List[AnomalyEntry] = Field(default_factory=list)


class StoreHealth(BaseModel):
    """Health status for a single store."""
    last_event_at: Optional[str] = None
    feed_status: str = "OK"
    events_last_hour: int = 0


class HealthResponse(BaseModel):
    """Response schema for system health."""
    status: str = "OK"
    stores: Dict[str, StoreHealth] = Field(default_factory=dict)


class ErrorResponse(BaseModel):
    """Standard error response."""
    error: str
    detail: str = ""
