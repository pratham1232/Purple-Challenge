"""
Purplle Store Intelligence — Zone Tracking
Polygon-based zone containment and zone transition event generation.
"""

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


@dataclass
class Zone:
    """A named zone defined by a polygon in normalized coordinates."""
    zone_id: str
    label: str
    polygon: List[Tuple[float, float]]  # Normalized coordinates (0-1)
    color: str = "#000000"


def point_in_polygon(x: float, y: float, polygon: List[Tuple[float, float]]) -> bool:
    """
    Ray-casting algorithm to check if a point is inside a polygon.
    
    Args:
        x, y: Point coordinates
        polygon: List of (x, y) vertices
        
    Returns:
        True if point is inside the polygon
    """
    n = len(polygon)
    inside = False
    
    j = n - 1
    for i in range(n):
        xi, yi = polygon[i]
        xj, yj = polygon[j]
        
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    
    return inside


class ZoneManager:
    """
    Manages zone definitions and tracks visitor zone transitions.
    
    Loads zone polygons from store_layout.json and provides
    point-in-zone checks, zone transition detection, and dwell tracking.
    """

    def __init__(self, store_layout_path: str = "data/store_layout.json"):
        self.zones: Dict[str, List[Zone]] = {}  # camera_id -> zones
        self.store_id: str = ""
        self._load_layout(store_layout_path)
        
        # Track zone state per visitor: visitor_id -> {zone_id: enter_time}
        self.visitor_zones: Dict[str, Dict[str, float]] = {}
        
        # Track last dwell emission per visitor per zone
        self.last_dwell_emit: Dict[str, Dict[str, float]] = {}

    def _load_layout(self, path: str):
        """Load zone definitions from store_layout.json."""
        layout_path = Path(path)
        if not layout_path.exists():
            logger.warning(f"Store layout not found at {path}, using empty zones")
            return

        with open(layout_path, 'r') as f:
            layout = json.load(f)

        self.store_id = layout.get("store_id", "UNKNOWN")

        zones_data = layout.get("zones", {})
        for camera_id, camera_zones in zones_data.items():
            self.zones[camera_id] = []
            for z in camera_zones:
                zone = Zone(
                    zone_id=z["zone_id"],
                    label=z.get("label", z["zone_id"]),
                    polygon=[(p[0], p[1]) for p in z["polygon"]],
                    color=z.get("color", "#000000"),
                )
                self.zones[camera_id].append(zone)
                logger.debug(f"Loaded zone {zone.zone_id} for camera {camera_id}")

        logger.info(
            f"Loaded {sum(len(z) for z in self.zones.values())} zones "
            f"across {len(self.zones)} cameras"
        )

    def get_zone_at_point(
        self,
        x: float,
        y: float,
        camera_id: str,
        frame_width: int = 1920,
        frame_height: int = 1080,
    ) -> Optional[str]:
        """
        Check which zone a point (in pixel coordinates) falls in.
        
        Args:
            x, y: Pixel coordinates
            camera_id: Camera to check zones for
            frame_width, frame_height: Frame dimensions for normalization
            
        Returns:
            Zone ID or None if not in any zone
        """
        # Normalize to 0-1
        nx = x / frame_width
        ny = y / frame_height

        camera_zones = self.zones.get(camera_id, [])
        for zone in camera_zones:
            if point_in_polygon(nx, ny, zone.polygon):
                return zone.zone_id
        return None

    def check_zone_transitions(
        self,
        visitor_id: str,
        centroid: Tuple[float, float],
        camera_id: str,
        current_time: float,
        frame_width: int = 1920,
        frame_height: int = 1080,
    ) -> List[Dict]:
        """
        Check for zone enter/exit/dwell events for a visitor.
        
        Args:
            visitor_id: Visitor identifier
            centroid: (x, y) in pixel coordinates
            camera_id: Camera ID
            current_time: Current timestamp
            frame_width, frame_height: Frame dimensions
            
        Returns:
            List of zone event dicts
        """
        events = []
        cx, cy = centroid

        current_zone = self.get_zone_at_point(cx, cy, camera_id, frame_width, frame_height)

        # Initialize visitor state if needed
        if visitor_id not in self.visitor_zones:
            self.visitor_zones[visitor_id] = {}
        if visitor_id not in self.last_dwell_emit:
            self.last_dwell_emit[visitor_id] = {}

        prev_zones = self.visitor_zones[visitor_id]

        # Check for zone exit (was in a zone, no longer in it)
        for zone_id, enter_time in list(prev_zones.items()):
            if zone_id != current_zone:
                dwell_ms = int((current_time - enter_time) * 1000)
                events.append({
                    'type': 'ZONE_EXIT',
                    'visitor_id': visitor_id,
                    'zone_id': zone_id,
                    'dwell_ms': dwell_ms,
                    'time': current_time,
                })
                del prev_zones[zone_id]
                # Clean up dwell tracker
                self.last_dwell_emit[visitor_id].pop(zone_id, None)

        # Check for zone enter
        if current_zone and current_zone not in prev_zones:
            prev_zones[current_zone] = current_time
            self.last_dwell_emit[visitor_id][current_zone] = current_time
            events.append({
                'type': 'ZONE_ENTER',
                'visitor_id': visitor_id,
                'zone_id': current_zone,
                'dwell_ms': 0,
                'time': current_time,
            })

        # Check for zone dwell (30-second intervals)
        if current_zone and current_zone in prev_zones:
            enter_time = prev_zones[current_zone]
            last_emit = self.last_dwell_emit[visitor_id].get(current_zone, enter_time)
            dwell_since_last = current_time - last_emit
            
            if dwell_since_last >= 30.0:
                total_dwell_ms = int((current_time - enter_time) * 1000)
                events.append({
                    'type': 'ZONE_DWELL',
                    'visitor_id': visitor_id,
                    'zone_id': current_zone,
                    'dwell_ms': total_dwell_ms,
                    'time': current_time,
                })
                self.last_dwell_emit[visitor_id][current_zone] = current_time

        return events

    def get_all_zone_ids(self) -> List[str]:
        """Get all unique zone IDs across all cameras."""
        zone_ids = set()
        for camera_zones in self.zones.values():
            for zone in camera_zones:
                zone_ids.add(zone.zone_id)
        return sorted(zone_ids)

    def get_zones_for_camera(self, camera_id: str) -> List[Zone]:
        """Get zone definitions for a specific camera."""
        return self.zones.get(camera_id, [])

    def get_billing_zone(self, camera_id: str) -> Optional[Zone]:
        """Get the billing zone for a camera (if any)."""
        for zone in self.zones.get(camera_id, []):
            if zone.zone_id == "BILLING":
                return zone
        return None
