# PROMPT: Generate pytest cases for the detection pipeline focusing on MultiObjectTracker logic (entry/exit, group entry, reentry) and schema compliance.
# CHANGES MADE: Integrated directly with the Tracker classes written in pipeline/tracker.py and pipeline/emit.py.

import time
from datetime import datetime, timezone

import pytest

from pipeline.detect import Detection
from pipeline.tracker import MultiObjectTracker, TrackState
from pipeline.emit import EventEmitter


def test_entry_exit_count():
    """Test standard ENTRY and EXIT event generation."""
    tracker = MultiObjectTracker(entry_threshold_y=0.6, frame_height=100)
    current_time = time.time()
    
    # 1. Person appears at top (y=20), moving down
    det1 = Detection(bbox=(10, 10, 30, 30), confidence=0.9, track_id=1)
    events1 = tracker.update([det1], frame_idx=1, current_time=current_time)
    assert len(events1) == 0  # Just started tracking, no crossing yet
    
    # 2. Person crosses threshold (y=70) -> ENTRY
    det2 = Detection(bbox=(10, 60, 30, 80), confidence=0.9, track_id=1)
    events2 = tracker.update([det2], frame_idx=2, current_time=current_time + 1)
    assert len(events2) == 1
    assert events2[0]['type'] == 'ENTRY'
    visitor_id = events2[0]['visitor_id']
    
    # 3. Person moves back up across threshold (y=20) -> EXIT
    det3 = Detection(bbox=(10, 10, 30, 30), confidence=0.9, track_id=1)
    events3 = tracker.update([det3], frame_idx=3, current_time=current_time + 10)
    assert len(events3) == 1
    assert events3[0]['type'] == 'EXIT'
    assert events3[0]['visitor_id'] == visitor_id


def test_group_entry():
    """Test group entry (multiple people crossing simultaneously)."""
    tracker = MultiObjectTracker(entry_threshold_y=0.6, frame_height=100)
    current_time = time.time()
    
    # 3 people at top
    dets = [
        Detection(bbox=(10, 10, 30, 30), confidence=0.9, track_id=1),
        Detection(bbox=(40, 10, 60, 30), confidence=0.9, track_id=2),
        Detection(bbox=(70, 10, 90, 30), confidence=0.9, track_id=3),
    ]
    tracker.update(dets, frame_idx=1, current_time=current_time)
    
    # All 3 cross at same time
    dets2 = [
        Detection(bbox=(10, 60, 30, 80), confidence=0.9, track_id=1),
        Detection(bbox=(40, 60, 60, 80), confidence=0.9, track_id=2),
        Detection(bbox=(70, 60, 90, 80), confidence=0.9, track_id=3),
    ]
    events = tracker.update(dets2, frame_idx=2, current_time=current_time + 1)
    
    assert len(events) == 3
    assert all(e['type'] == 'ENTRY' for e in events)
    assert tracker.check_group_entries() == 3


def test_reentry_detection():
    """Test same visitor_id detected after EXIT produces REENTRY."""
    tracker = MultiObjectTracker(entry_threshold_y=0.6, frame_height=100)
    current_time = time.time()
    
    # 1. Enter
    tracker.update([Detection(bbox=(10, 10, 30, 30), confidence=0.9, track_id=1)], 1, current_time)
    e1 = tracker.update([Detection(bbox=(10, 60, 30, 80), confidence=0.9, track_id=1)], 2, current_time + 1)
    assert e1[0]['type'] == 'ENTRY'
    visitor_id = e1[0]['visitor_id']
    
    # 2. Exit
    e2 = tracker.update([Detection(bbox=(10, 10, 30, 30), confidence=0.9, track_id=1)], 3, current_time + 5)
    assert e2[0]['type'] == 'EXIT'
    
    # 3. Track lost (simulate track disappearance)
    current_time += 10
    tracker.update([], 4, current_time)
    
    # 4. Same track re-enters
    tracker.update([Detection(bbox=(10, 10, 30, 30), confidence=0.9, track_id=1)], 5, current_time)
    e3 = tracker.update([Detection(bbox=(10, 60, 30, 80), confidence=0.9, track_id=1)], 6, current_time + 1)
    
    assert len(e3) == 1
    assert e3[0]['type'] == 'REENTRY'
    assert e3[0]['visitor_id'] == visitor_id


def test_schema_compliance():
    """Test EventEmitter generates strictly compliant JSON schemas."""
    emitter = EventEmitter("STORE_TEST", write_to_stdout=False, write_to_file=False)
    
    ts = datetime.now(timezone.utc)
    event = emitter.emit(
        event_type="ENTRY",
        camera_id="CAM_1",
        visitor_id="VIS_123",
        timestamp=ts,
        confidence=0.95,
    )
    
    assert "event_id" in event
    assert len(event["event_id"]) == 36  # UUID
    assert event["store_id"] == "STORE_TEST"
    assert event["event_type"] == "ENTRY"
    assert "metadata" in event
    assert event["metadata"]["session_seq"] == 1
    
    # Test session seq increment
    event2 = emitter.emit(
        event_type="ZONE_ENTER",
        camera_id="CAM_1",
        visitor_id="VIS_123",
        timestamp=ts,
        zone_id="SKINCARE",
    )
    assert event2["metadata"]["session_seq"] == 2


def test_staff_exclusion_flag():
    """Test staff track gets is_staff=True flag correctly."""
    emitter = EventEmitter("STORE_TEST", write_to_stdout=False, write_to_file=False)
    
    event = emitter.emit(
        event_type="ENTRY",
        camera_id="CAM_1",
        visitor_id="VIS_STAFF1",
        timestamp=datetime.now(),
        is_staff=True
    )
    
    assert event["is_staff"] is True
