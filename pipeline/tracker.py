"""
Purplle Store Intelligence — Multi-Object Tracker
ByteTrack integration + Re-ID visitor token assignment + entry/exit detection.
"""

import hashlib
import logging
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

from pipeline.detect import Detection

logger = logging.getLogger(__name__)

# Re-ID settings
IOU_REASSOCIATION_THRESHOLD = 0.6
REAPPEAR_WINDOW_SECONDS = 30
GROUP_ENTRY_WINDOW_SECONDS = 2


@dataclass
class TrackState:
    """State for a single tracked person."""
    track_id: int
    visitor_id: str
    first_seen_frame: int
    last_seen_frame: int
    first_seen_time: float
    last_seen_time: float
    centroids: List[Tuple[float, float]] = field(default_factory=list)
    last_bbox: Optional[Tuple[float, float, float, float]] = None
    last_confidence: float = 0.0
    has_exited: bool = False
    has_entered: bool = False
    is_staff: bool = False
    current_zone: Optional[str] = None
    zone_enter_time: Dict[str, float] = field(default_factory=dict)
    session_seq: int = 0
    frames_seen: int = 0
    total_frames_in_range: int = 0
    crossed_entry_line: bool = False
    entry_direction: Optional[str] = None  # 'inbound' or 'outbound'


def generate_visitor_id(track_id: int, timestamp: float) -> str:
    """Generate a stable visitor ID from track features."""
    seed = f"{track_id}_{timestamp}"
    hash_val = hashlib.md5(seed.encode()).hexdigest()[:6]
    return f"VIS_{hash_val}"


class MultiObjectTracker:
    """
    ByteTrack-based multi-object tracker with Re-ID and entry/exit detection.
    
    Handles:
    - Track assignment and visitor ID generation
    - Re-association of lost tracks within 30s window
    - Entry/exit detection via threshold line crossing
    - Group entry handling
    - Reentry detection
    """

    def __init__(
        self,
        entry_threshold_y: float = 0.6,
        frame_height: int = 1080,
        frame_width: int = 1920,
    ):
        self.entry_threshold_y = entry_threshold_y
        self.frame_height = frame_height
        self.frame_width = frame_width
        self.threshold_y_px = entry_threshold_y * frame_height

        # Active tracks: track_id -> TrackState
        self.active_tracks: Dict[int, TrackState] = {}
        
        # Lost tracks: track_id -> TrackState (for re-association)
        self.lost_tracks: Dict[int, TrackState] = {}
        
        # Exited visitor IDs (for reentry detection)
        self.exited_visitors: Set[str] = set()
        
        # All visitor IDs ever seen
        self.all_visitors: Dict[str, TrackState] = {}
        
        # Recent entry timestamps for group detection
        self.recent_entries: List[float] = []
        
        # Frame counter
        self.frame_count: int = 0
        
        # Timestamp tracker
        self.current_time: float = time.time()

    def update(
        self,
        detections: List[Detection],
        frame_idx: int,
        current_time: float,
    ) -> List[Dict]:
        """
        Update tracker with new detections and return events.
        
        Args:
            detections: Person detections for current frame
            frame_idx: Current frame index
            current_time: Current timestamp (epoch seconds)
            
        Returns:
            List of event dicts generated from this frame update
        """
        self.frame_count += 1
        self.current_time = current_time
        events = []

        # Apply confidence degradation for partial occlusion
        self._apply_occlusion_degradation(detections)

        # Try to re-associate with lost tracks first
        self._try_reassociate_lost_tracks(detections, current_time)

        # Process each detection
        for det in detections:
            track_id = det.track_id if det.track_id is not None else id(det) % 100000

            if track_id in self.active_tracks:
                # Update existing track
                track = self.active_tracks[track_id]
                prev_centroid = track.centroids[-1] if track.centroids else None
                track.centroids.append(det.centroid)
                track.last_seen_frame = frame_idx
                track.last_seen_time = current_time
                track.last_bbox = det.bbox
                track.last_confidence = det.confidence
                track.frames_seen += 1

                # Check for entry/exit line crossing
                if prev_centroid is not None:
                    crossing_events = self._check_line_crossing(
                        track, prev_centroid, det.centroid, current_time
                    )
                    events.extend(crossing_events)

            else:
                # Check if this is a reappearance of a lost track
                reassociated = False
                for lost_id, lost_track in list(self.lost_tracks.items()):
                    if (current_time - lost_track.last_seen_time) <= REAPPEAR_WINDOW_SECONDS:
                        if lost_track.last_bbox and det.iou(
                            Detection(bbox=lost_track.last_bbox, confidence=0, frame_idx=0)
                        ) > IOU_REASSOCIATION_THRESHOLD:
                            # Re-associate with lost track
                            lost_track.centroids.append(det.centroid)
                            lost_track.last_seen_frame = frame_idx
                            lost_track.last_seen_time = current_time
                            lost_track.last_bbox = det.bbox
                            lost_track.last_confidence = det.confidence
                            lost_track.frames_seen += 1
                            self.active_tracks[track_id] = lost_track
                            del self.lost_tracks[lost_id]
                            reassociated = True
                            break

                if not reassociated:
                    # Create new track
                    visitor_id = generate_visitor_id(track_id, current_time)
                    track = TrackState(
                        track_id=track_id,
                        visitor_id=visitor_id,
                        first_seen_frame=frame_idx,
                        last_seen_frame=frame_idx,
                        first_seen_time=current_time,
                        last_seen_time=current_time,
                        centroids=[det.centroid],
                        last_bbox=det.bbox,
                        last_confidence=det.confidence,
                        frames_seen=1,
                    )
                    self.active_tracks[track_id] = track
                    self.all_visitors[visitor_id] = track

        # Move stale tracks to lost
        stale_ids = []
        for tid, track in self.active_tracks.items():
            if (current_time - track.last_seen_time) > 2.0:
                self.lost_tracks[tid] = track
                stale_ids.append(tid)
        for tid in stale_ids:
            del self.active_tracks[tid]

        # Clean up old lost tracks
        expired = [
            tid for tid, t in self.lost_tracks.items()
            if (current_time - t.last_seen_time) > REAPPEAR_WINDOW_SECONDS
        ]
        for tid in expired:
            del self.lost_tracks[tid]

        # Update total frames in range for all active tracks (for staff detection)
        for track in self.active_tracks.values():
            track.total_frames_in_range += 1

        return events

    def _check_line_crossing(
        self,
        track: TrackState,
        prev_centroid: Tuple[float, float],
        curr_centroid: Tuple[float, float],
        current_time: float,
    ) -> List[Dict]:
        """Check if centroid crossed the entry threshold line."""
        events = []
        prev_y = prev_centroid[1]
        curr_y = curr_centroid[1]

        # Crossing detection
        if prev_y < self.threshold_y_px and curr_y >= self.threshold_y_px:
            # Top → Bottom = ENTRY (inbound)
            if not track.has_entered or track.has_exited:
                event_type = 'ENTRY'
                if track.visitor_id in self.exited_visitors:
                    event_type = 'REENTRY'
                    self.exited_visitors.discard(track.visitor_id)
                
                track.has_entered = True
                track.has_exited = False
                track.session_seq += 1
                self.recent_entries.append(current_time)
                
                events.append({
                    'type': event_type,
                    'track_id': track.track_id,
                    'visitor_id': track.visitor_id,
                    'confidence': track.last_confidence,
                    'centroid': curr_centroid,
                    'time': current_time,
                    'is_staff': track.is_staff,
                    'session_seq': track.session_seq,
                })

        elif prev_y >= self.threshold_y_px and curr_y < self.threshold_y_px:
            # Bottom → Top = EXIT (outbound)
            if track.has_entered and not track.has_exited:
                track.has_exited = True
                self.exited_visitors.add(track.visitor_id)
                track.session_seq += 1
                
                events.append({
                    'type': 'EXIT',
                    'track_id': track.track_id,
                    'visitor_id': track.visitor_id,
                    'confidence': track.last_confidence,
                    'centroid': curr_centroid,
                    'time': current_time,
                    'is_staff': track.is_staff,
                    'session_seq': track.session_seq,
                })

        return events

    def _try_reassociate_lost_tracks(
        self, detections: List[Detection], current_time: float
    ):
        """Try to re-associate detections with recently lost tracks."""
        # This is handled in the main update loop for simplicity
        pass

    def _apply_occlusion_degradation(self, detections: List[Detection]):
        """
        Apply confidence degradation for partial occlusion.
        Reduces confidence if person is at the frame boundary (partially visible)
        or heavily overlapping with another detection.
        """
        margin = 15  # pixels from edge to consider partially visible
        
        for i, det in enumerate(detections):
            x1, y1, x2, y2 = det.bbox
            
            # Boundary occlusion check
            at_edge = (
                x1 <= margin or 
                y1 <= margin or 
                x2 >= self.frame_width - margin or 
                y2 >= self.frame_height - margin
            )
            
            if at_edge:
                det.confidence *= 0.8  # 20% penalty for edge occlusion
                logger.debug(f"Degraded confidence for edge occlusion (track {det.track_id})")
                
            # Inter-person occlusion check (overlap > 50%)
            for j, other_det in enumerate(detections):
                if i != j:
                    if det.iou(other_det) > 0.5:
                        det.confidence *= 0.9  # 10% penalty for overlap occlusion
                        break

    def get_active_track(self, track_id: int) -> Optional[TrackState]:
        """Get an active track by ID."""
        return self.active_tracks.get(track_id)

    def get_all_active_tracks(self) -> List[TrackState]:
        """Get all currently active tracks."""
        return list(self.active_tracks.values())

    def get_track_count(self) -> int:
        """Get the number of currently active tracks."""
        return len(self.active_tracks)

    def check_group_entries(self, window_seconds: float = GROUP_ENTRY_WINDOW_SECONDS) -> int:
        """Count entries within the group detection window."""
        now = self.current_time
        recent = [t for t in self.recent_entries if (now - t) <= window_seconds]
        return len(recent)
