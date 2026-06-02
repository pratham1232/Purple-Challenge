"""
Purplle Store Intelligence — SQLAlchemy ORM Models
Database tables for events and POS transactions.
"""

from datetime import datetime

from sqlalchemy import (
    Boolean, Column, DateTime, Float, Integer, String, Text, Index, JSON
)

from app.database import Base


class Event(Base):
    """Store event table — all events from detection pipeline."""
    __tablename__ = "events"

    # Primary key: event_id (UUID) — ON CONFLICT IGNORE for idempotency
    event_id = Column(String(36), primary_key=True, index=True)
    
    store_id = Column(String(50), nullable=False, index=True)
    camera_id = Column(String(50), nullable=False)
    visitor_id = Column(String(50), nullable=False, index=True)
    event_type = Column(String(30), nullable=False, index=True)
    timestamp = Column(String(30), nullable=False, index=True)
    zone_id = Column(String(50), nullable=True)
    dwell_ms = Column(Integer, default=0)
    is_staff = Column(Boolean, default=False, index=True)
    confidence = Column(Float, default=0.0)
    
    # Metadata stored as JSON
    metadata_json = Column("metadata", JSON, nullable=True)
    
    # Tracking columns
    ingested_at = Column(DateTime, default=datetime.utcnow)

    # Composite indexes for common query patterns
    __table_args__ = (
        Index('ix_events_store_timestamp', 'store_id', 'timestamp'),
        Index('ix_events_store_type', 'store_id', 'event_type'),
        Index('ix_events_store_visitor', 'store_id', 'visitor_id'),
        Index('ix_events_store_zone', 'store_id', 'zone_id'),
        Index('ix_events_store_staff', 'store_id', 'is_staff'),
    )

    def to_dict(self) -> dict:
        return {
            "event_id": self.event_id,
            "store_id": self.store_id,
            "camera_id": self.camera_id,
            "visitor_id": self.visitor_id,
            "event_type": self.event_type,
            "timestamp": self.timestamp,
            "zone_id": self.zone_id,
            "dwell_ms": self.dwell_ms,
            "is_staff": self.is_staff,
            "confidence": self.confidence,
            "metadata": self.metadata_json,
        }


class PosTransaction(Base):
    """POS transaction table for conversion rate calculation."""
    __tablename__ = "pos_transactions"

    transaction_id = Column(String(50), primary_key=True)
    store_id = Column(String(50), nullable=False, index=True)
    timestamp = Column(String(30), nullable=False, index=True)
    amount = Column(Float, default=0.0)
    items = Column(Integer, default=0)
    payment_method = Column(String(20), nullable=True)

    __table_args__ = (
        Index('ix_pos_store_timestamp', 'store_id', 'timestamp'),
    )
