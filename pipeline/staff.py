"""
Purplle Store Intelligence — Staff Detection
Colour-based uniform detection + temporal heuristics.
"""

import logging
from typing import Dict, List, Optional, Tuple

import numpy as np

logger = logging.getLogger(__name__)

# Staff uniform colour ranges in HSV
# Navy blue uniform
NAVY_HSV_LOW = np.array([100, 50, 30])
NAVY_HSV_HIGH = np.array([130, 255, 150])

# White uniform  
WHITE_HSV_LOW = np.array([0, 0, 180])
WHITE_HSV_HIGH = np.array([180, 40, 255])

# Branded purple/magenta (Purplle brand color)
BRAND_HSV_LOW = np.array([130, 50, 50])
BRAND_HSV_HIGH = np.array([170, 255, 255])

# Minimum ratio of uniform pixels in upper body crop to classify as staff
UNIFORM_PIXEL_RATIO = 0.25

# Temporal heuristic: present in >80% of frames over 10+ minutes
STAFF_PRESENCE_THRESHOLD = 0.80
STAFF_MIN_DURATION_SECONDS = 600  # 10 minutes


class StaffDetector:
    """
    Detect staff members using colour-based uniform detection
    and temporal presence heuristics.
    """

    def __init__(self):
        # Track presence stats per track_id
        # track_id -> {'first_seen': time, 'last_seen': time, 'frames_seen': int, 'total_frames': int}
        self.track_stats: Dict[int, Dict] = {}
        
        # Cached staff decisions
        self.staff_decisions: Dict[int, bool] = {}
        
        # Colour detection results cache
        self.colour_scores: Dict[int, List[float]] = {}

    def detect_uniform_colour(
        self,
        frame: np.ndarray,
        bbox: Tuple[float, float, float, float],
    ) -> Tuple[bool, float]:
        """
        Detect if the upper-body region contains staff uniform colours.
        
        Args:
            frame: BGR image
            bbox: (x1, y1, x2, y2) bounding box
            
        Returns:
            (is_uniform, confidence_score)
        """
        try:
            import cv2
        except ImportError:
            return False, 0.0

        x1, y1, x2, y2 = [int(v) for v in bbox]
        h, w = frame.shape[:2]
        
        # Clamp to frame bounds
        x1 = max(0, x1)
        y1 = max(0, y1)
        x2 = min(w, x2)
        y2 = min(h, y2)
        
        if x2 <= x1 or y2 <= y1:
            return False, 0.0

        # Upper 40% of bounding box = upper body
        upper_y2 = y1 + int((y2 - y1) * 0.4)
        crop = frame[y1:upper_y2, x1:x2]
        
        if crop.size == 0:
            return False, 0.0

        # Convert to HSV
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        total_pixels = hsv.shape[0] * hsv.shape[1]
        
        if total_pixels == 0:
            return False, 0.0

        # Check each uniform colour
        navy_mask = cv2.inRange(hsv, NAVY_HSV_LOW, NAVY_HSV_HIGH)
        white_mask = cv2.inRange(hsv, WHITE_HSV_LOW, WHITE_HSV_HIGH)
        brand_mask = cv2.inRange(hsv, BRAND_HSV_LOW, BRAND_HSV_HIGH)
        
        navy_ratio = np.count_nonzero(navy_mask) / total_pixels
        white_ratio = np.count_nonzero(white_mask) / total_pixels
        brand_ratio = np.count_nonzero(brand_mask) / total_pixels
        
        max_ratio = max(navy_ratio, white_ratio, brand_ratio)
        is_uniform = max_ratio >= UNIFORM_PIXEL_RATIO
        
        return is_uniform, max_ratio

    def update_presence(
        self,
        track_id: int,
        current_time: float,
        frame_idx: int,
    ):
        """Update presence statistics for a track."""
        if track_id not in self.track_stats:
            self.track_stats[track_id] = {
                'first_seen': current_time,
                'last_seen': current_time,
                'frames_seen': 0,
                'total_frames': 0,
            }
        
        stats = self.track_stats[track_id]
        stats['last_seen'] = current_time
        stats['frames_seen'] += 1
        stats['total_frames'] += 1

    def check_temporal_heuristic(self, track_id: int) -> bool:
        """
        Check if a track meets the temporal staff heuristic:
        Present in >80% of frames across 10+ minutes.
        """
        if track_id not in self.track_stats:
            return False

        stats = self.track_stats[track_id]
        duration = stats['last_seen'] - stats['first_seen']
        
        if duration < STAFF_MIN_DURATION_SECONDS:
            return False

        if stats['total_frames'] == 0:
            return False

        presence_ratio = stats['frames_seen'] / stats['total_frames']
        return presence_ratio >= STAFF_PRESENCE_THRESHOLD

    def is_staff(
        self,
        track_id: int,
        frame: Optional[np.ndarray] = None,
        bbox: Optional[Tuple[float, float, float, float]] = None,
        current_time: float = 0,
    ) -> bool:
        """
        Determine if a track is a staff member.
        
        Combines colour-based detection with temporal heuristic.
        
        Args:
            track_id: Track identifier
            frame: Current video frame (optional, for colour detection)
            bbox: Bounding box (optional, for colour detection)
            current_time: Current time for temporal heuristic
            
        Returns:
            True if classified as staff
        """
        # Check cached decision first
        if track_id in self.staff_decisions:
            return self.staff_decisions[track_id]

        # Update presence
        self.update_presence(track_id, current_time, 0)

        # Try colour detection if frame available
        colour_is_staff = False
        if frame is not None and bbox is not None:
            is_uniform, score = self.detect_uniform_colour(frame, bbox)
            
            if track_id not in self.colour_scores:
                self.colour_scores[track_id] = []
            self.colour_scores[track_id].append(score)
            
            # If we have enough colour samples, make a decision
            scores = self.colour_scores[track_id]
            if len(scores) >= 10:
                avg_score = np.mean(scores)
                colour_is_staff = avg_score >= UNIFORM_PIXEL_RATIO

        # Try temporal heuristic
        temporal_is_staff = self.check_temporal_heuristic(track_id)

        # Combine: either method can flag as staff
        is_staff = colour_is_staff or temporal_is_staff
        
        # Cache decision once we're confident
        if temporal_is_staff or (track_id in self.colour_scores and len(self.colour_scores[track_id]) >= 30):
            self.staff_decisions[track_id] = is_staff
            if is_staff:
                logger.info(
                    f"Track {track_id} classified as STAFF "
                    f"(colour={colour_is_staff}, temporal={temporal_is_staff})"
                )

        return is_staff

    def get_staff_track_ids(self) -> List[int]:
        """Get all track IDs classified as staff."""
        return [tid for tid, is_s in self.staff_decisions.items() if is_s]
