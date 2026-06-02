"""
Purplle Store Intelligence — Event Emitter
Construct and emit structured JSON events to stdout and file.
"""

import csv
import json
import logging
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# Valid event types
EVENT_TYPES = {
    'ENTRY', 'EXIT', 'ZONE_ENTER', 'ZONE_EXIT', 'ZONE_DWELL',
    'BILLING_QUEUE_JOIN', 'BILLING_QUEUE_ABANDON', 'REENTRY',
}

# Output file path
DEFAULT_OUTPUT_PATH = "pipeline/output/events.jsonl"


class EventEmitter:
    """
    Construct and emit structured JSON events matching the schema.
    
    Events are emitted to:
    1. stdout (newline-delimited JSON)
    2. A JSONL file (append mode)
    """

    def __init__(
        self,
        store_id: str,
        output_path: str = DEFAULT_OUTPUT_PATH,
        write_to_stdout: bool = True,
        write_to_file: bool = True,
    ):
        self.store_id = store_id
        self.output_path = Path(output_path)
        self.write_to_stdout = write_to_stdout
        self.write_to_file = write_to_file
        
        # Create output directory
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        
        # Session sequence tracking per visitor
        self.session_sequences: Dict[str, int] = {}
        
        # Queue depth tracking
        self.current_queue_depth: int = 0
        self.billing_zone_visitors: set = set()
        
        # POS correlation for abandonment
        self.pos_transactions: List[Dict] = []
        self._load_pos_data()
        self.pending_abandons: List[Dict] = []
        
        # Emitted event count
        self.event_count: int = 0
        
        # All emitted events (for batch retrieval)
        self.events: List[Dict] = []

    def _load_pos_data(self):
        """Load POS transactions for correlation."""
        pos_path = Path("data/pos_transactions.csv")
        if pos_path.exists():
            try:
                with open(pos_path, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        ts = datetime.fromisoformat(row['timestamp'].replace('Z', '+00:00'))
                        self.pos_transactions.append({
                            'timestamp': ts,
                            'transaction_id': row['transaction_id']
                        })
                # Sort by timestamp
                self.pos_transactions.sort(key=lambda x: x['timestamp'])
                logger.info(f"Loaded {len(self.pos_transactions)} POS transactions for correlation.")
            except Exception as e:
                logger.error(f"Failed to load POS data: {e}")

    def process_pending_abandons(self, current_time: datetime):
        """Check pending abandons against POS data within 5-min window."""
        remaining_pending = []
        for pending in self.pending_abandons:
            abandon_time = pending['timestamp']
            
            # If 5 minutes have passed since they left the queue
            if (current_time - abandon_time) > timedelta(minutes=5):
                window_end = abandon_time + timedelta(minutes=5)
                
                # Check for POS transaction in this window
                has_purchase = False
                for tx in self.pos_transactions:
                    if abandon_time <= tx['timestamp'] <= window_end:
                        has_purchase = True
                        break
                        
                if not has_purchase:
                    # No purchase found in window, emit ABANDON
                    self._emit_raw(pending['event'])
            else:
                remaining_pending.append(pending)
                
        self.pending_abandons = remaining_pending

    def flush_pending_abandons(self):
        """Force emit all remaining pending abandons (e.g. at end of stream)."""
        for pending in self.pending_abandons:
            # We assume no purchase if stream ended
            self._emit_raw(pending['event'])
        self.pending_abandons = []

    def _emit_raw(self, event: Dict):
        """Write fully constructed event."""
        self._write_event(event)
        self.events.append(event)
        self.event_count += 1

    def emit(
        self,
        event_type: str,
        camera_id: str,
        visitor_id: str,
        timestamp: datetime,
        zone_id: Optional[str] = None,
        dwell_ms: int = 0,
        is_staff: bool = False,
        confidence: float = 0.0,
        queue_depth: Optional[int] = None,
        sku_zone: Optional[str] = None,
        session_seq: Optional[int] = None,
    ) -> Dict:
        """
        Construct and emit a single event.
        
        Args:
            event_type: One of the 8 event types
            camera_id: Camera identifier
            visitor_id: Visitor identifier
            timestamp: Event timestamp
            zone_id: Zone identifier (null for ENTRY/EXIT)
            dwell_ms: Duration in milliseconds
            is_staff: Whether the person is staff
            confidence: Detection confidence
            queue_depth: Billing queue depth (for BILLING_QUEUE_JOIN)
            sku_zone: Zone label from store_layout
            session_seq: Session sequence number
            
        Returns:
            The constructed event dict
        """
        if event_type not in EVENT_TYPES:
            logger.error(f"Invalid event type: {event_type}")
            return {}

        # Track session sequence
        if session_seq is None:
            if visitor_id not in self.session_sequences:
                self.session_sequences[visitor_id] = 0
            self.session_sequences[visitor_id] += 1
            session_seq = self.session_sequences[visitor_id]

        # Update queue depth tracking
        if event_type == 'BILLING_QUEUE_JOIN':
            self.billing_zone_visitors.add(visitor_id)
            self.current_queue_depth = len(self.billing_zone_visitors)
            if queue_depth is None:
                queue_depth = self.current_queue_depth
        elif event_type == 'BILLING_QUEUE_ABANDON':
            self.billing_zone_visitors.discard(visitor_id)
            self.current_queue_depth = len(self.billing_zone_visitors)

        # Construct event
        event = {
            "event_id": str(uuid.uuid4()),
            "store_id": self.store_id,
            "camera_id": camera_id,
            "visitor_id": visitor_id,
            "event_type": event_type,
            "timestamp": timestamp.strftime('%Y-%m-%dT%H:%M:%SZ') if isinstance(timestamp, datetime) else timestamp,
            "zone_id": zone_id,
            "dwell_ms": dwell_ms,
            "is_staff": is_staff,
            "confidence": round(confidence, 4),
            "metadata": {
                "queue_depth": queue_depth,
                "sku_zone": sku_zone or zone_id,
                "session_seq": session_seq,
            }
        }

        # Handle abandonment correlation
        if event_type == 'BILLING_QUEUE_ABANDON':
            ts_obj = timestamp if isinstance(timestamp, datetime) else datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
            self.pending_abandons.append({
                'timestamp': ts_obj,
                'event': event
            })
            # Also process any older ones
            self.process_pending_abandons(ts_obj)
        else:
            self._emit_raw(event)
            
            # Periodically process pending
            ts_obj = timestamp if isinstance(timestamp, datetime) else datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
            self.process_pending_abandons(ts_obj)

        return event

    def emit_from_tracker_event(
        self,
        tracker_event: Dict,
        camera_id: str,
        timestamp: datetime,
        zone_id: Optional[str] = None,
    ) -> Dict:
        """
        Emit an event from a tracker-generated event dict.
        
        Args:
            tracker_event: Event dict from MultiObjectTracker
            camera_id: Camera ID
            timestamp: Timestamp
            zone_id: Zone ID
            
        Returns:
            The constructed event dict
        """
        return self.emit(
            event_type=tracker_event['type'],
            camera_id=camera_id,
            visitor_id=tracker_event['visitor_id'],
            timestamp=timestamp,
            zone_id=zone_id,
            is_staff=tracker_event.get('is_staff', False),
            confidence=tracker_event.get('confidence', 0.0),
            session_seq=tracker_event.get('session_seq'),
        )

    def emit_zone_event(
        self,
        zone_event: Dict,
        camera_id: str,
        timestamp: datetime,
        is_staff: bool = False,
        confidence: float = 0.0,
    ) -> Dict:
        """Emit a zone transition event."""
        return self.emit(
            event_type=zone_event['type'],
            camera_id=camera_id,
            visitor_id=zone_event['visitor_id'],
            timestamp=timestamp,
            zone_id=zone_event.get('zone_id'),
            dwell_ms=zone_event.get('dwell_ms', 0),
            is_staff=is_staff,
            confidence=confidence,
            sku_zone=zone_event.get('zone_id'),
        )

    def emit_billing_event(
        self,
        event_type: str,
        camera_id: str,
        visitor_id: str,
        timestamp: datetime,
        queue_depth: int,
        is_staff: bool = False,
        confidence: float = 0.0,
    ) -> Dict:
        """Emit a billing queue event."""
        return self.emit(
            event_type=event_type,
            camera_id=camera_id,
            visitor_id=visitor_id,
            timestamp=timestamp,
            zone_id="BILLING",
            is_staff=is_staff,
            confidence=confidence,
            queue_depth=queue_depth,
        )

    def _write_event(self, event: Dict):
        """Write event to stdout and/or file."""
        json_line = json.dumps(event, separators=(',', ':'))

        if self.write_to_stdout:
            print(json_line, flush=True)

        if self.write_to_file:
            try:
                with open(self.output_path, 'a', encoding='utf-8') as f:
                    f.write(json_line + '\n')
            except IOError as e:
                logger.error(f"Failed to write event to file: {e}")

    def get_all_events(self) -> List[Dict]:
        """Get all emitted events."""
        return self.events

    def get_event_count(self) -> int:
        """Get total number of emitted events."""
        return self.event_count

    def clear_output_file(self):
        """Clear the output file (for testing)."""
        if self.output_path.exists():
            self.output_path.unlink()

    def get_queue_depth(self) -> int:
        """Get current billing queue depth."""
        return self.current_queue_depth
