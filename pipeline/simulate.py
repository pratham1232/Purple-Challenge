"""
Purplle Store Intelligence — Event Simulator
Generate realistic synthetic events for demo/testing without real CCTV footage.
"""

import hashlib
import json
import random
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional


# Simulation parameters
STORE_ID = "STORE_BLR_002"
CAMERAS = {
    "entry": "CAM_ENTRY_01",
    "floor1": "CAM_FLOOR_01",
    "floor2": "CAM_FLOOR_02",
    "billing": "CAM_BILLING_01",
}
ZONES = ["SKINCARE", "HAIRCARE", "MAKEUP", "FRAGRANCE"]
BILLING_ZONE = "BILLING"

# Visitor behavior patterns
AVG_VISITORS_PER_HOUR = 18
STAFF_COUNT = 4
ZONE_VISIT_PROBABILITY = 0.85
BILLING_PROBABILITY = 0.55
PURCHASE_PROBABILITY = 0.65  # of those who go to billing
ABANDON_PROBABILITY = 0.12
REENTRY_PROBABILITY = 0.08
AVG_ZONES_PER_VISIT = 2.2
AVG_ZONE_DWELL_SECONDS = {
    "SKINCARE": 90,
    "HAIRCARE": 50,
    "MAKEUP": 75,
    "FRAGRANCE": 40,
}


def generate_visitor_id() -> str:
    """Generate a random visitor ID."""
    h = hashlib.md5(str(uuid.uuid4()).encode()).hexdigest()[:6]
    return f"VIS_{h}"


def generate_staff_events(
    start_time: datetime,
    duration_hours: float = 10,
) -> List[Dict]:
    """Generate staff presence events (they appear throughout the day)."""
    events = []
    
    for i in range(STAFF_COUNT):
        staff_id = f"VIS_staff{i:02d}"
        camera = random.choice(list(CAMERAS.values()))
        
        # Staff ENTRY at start of shift
        entry_time = start_time + timedelta(minutes=random.randint(0, 30))
        events.append(_make_event(
            event_type="ENTRY",
            camera_id=CAMERAS["entry"],
            visitor_id=staff_id,
            timestamp=entry_time,
            is_staff=True,
            confidence=random.uniform(0.85, 0.98),
            session_seq=1,
        ))
        
        # Staff moves between zones periodically
        current_time = entry_time + timedelta(minutes=5)
        seq = 2
        end_time = start_time + timedelta(hours=duration_hours)
        
        while current_time < end_time:
            zone = random.choice(ZONES + [BILLING_ZONE])
            cam = _zone_to_camera(zone)
            
            # Zone enter
            events.append(_make_event(
                event_type="ZONE_ENTER",
                camera_id=cam,
                visitor_id=staff_id,
                timestamp=current_time,
                zone_id=zone,
                is_staff=True,
                confidence=random.uniform(0.80, 0.95),
                session_seq=seq,
            ))
            seq += 1
            
            # Dwell in zone
            dwell = random.randint(120, 600)  # Staff dwells longer
            dwell_count = dwell // 30
            for d in range(1, dwell_count + 1):
                dwell_time = current_time + timedelta(seconds=30 * d)
                if dwell_time < end_time:
                    events.append(_make_event(
                        event_type="ZONE_DWELL",
                        camera_id=cam,
                        visitor_id=staff_id,
                        timestamp=dwell_time,
                        zone_id=zone,
                        dwell_ms=30000 * d,
                        is_staff=True,
                        confidence=random.uniform(0.80, 0.95),
                        session_seq=seq,
                    ))
                    seq += 1
            
            # Zone exit
            exit_time = current_time + timedelta(seconds=dwell)
            if exit_time < end_time:
                events.append(_make_event(
                    event_type="ZONE_EXIT",
                    camera_id=cam,
                    visitor_id=staff_id,
                    timestamp=exit_time,
                    zone_id=zone,
                    dwell_ms=dwell * 1000,
                    is_staff=True,
                    confidence=random.uniform(0.80, 0.95),
                    session_seq=seq,
                ))
                seq += 1
            
            current_time = exit_time + timedelta(minutes=random.randint(2, 15))
        
        # Staff EXIT at end of shift
        events.append(_make_event(
            event_type="EXIT",
            camera_id=CAMERAS["entry"],
            visitor_id=staff_id,
            timestamp=end_time,
            is_staff=True,
            confidence=random.uniform(0.85, 0.98),
            session_seq=seq,
        ))
    
    return events


def generate_customer_session(
    entry_time: datetime,
    billing_queue_depth: int = 0,
) -> tuple:
    """
    Generate a complete customer visit session.
    
    Returns:
        (events, purchased, queue_depth_delta)
    """
    events = []
    visitor_id = generate_visitor_id()
    seq = 0
    current_time = entry_time
    purchased = False
    queue_delta = 0

    # ENTRY event
    seq += 1
    events.append(_make_event(
        event_type="ENTRY",
        camera_id=CAMERAS["entry"],
        visitor_id=visitor_id,
        timestamp=current_time,
        confidence=random.uniform(0.70, 0.98),
        session_seq=seq,
    ))
    current_time += timedelta(seconds=random.randint(5, 20))

    # Visit zones
    if random.random() < ZONE_VISIT_PROBABILITY:
        n_zones = max(1, int(random.gauss(AVG_ZONES_PER_VISIT, 1)))
        visited_zones = random.sample(ZONES, min(n_zones, len(ZONES)))
        
        for zone in visited_zones:
            cam = _zone_to_camera(zone)
            
            # ZONE_ENTER
            seq += 1
            events.append(_make_event(
                event_type="ZONE_ENTER",
                camera_id=cam,
                visitor_id=visitor_id,
                timestamp=current_time,
                zone_id=zone,
                confidence=random.uniform(0.75, 0.95),
                session_seq=seq,
            ))
            
            # Dwell in zone
            avg_dwell = AVG_ZONE_DWELL_SECONDS.get(zone, 60)
            dwell = max(10, int(random.gauss(avg_dwell, avg_dwell * 0.3)))
            
            # Emit ZONE_DWELL events every 30 seconds
            dwell_count = dwell // 30
            for d in range(1, dwell_count + 1):
                seq += 1
                dwell_time = current_time + timedelta(seconds=30 * d)
                events.append(_make_event(
                    event_type="ZONE_DWELL",
                    camera_id=cam,
                    visitor_id=visitor_id,
                    timestamp=dwell_time,
                    zone_id=zone,
                    dwell_ms=30000 * d,
                    confidence=random.uniform(0.75, 0.95),
                    session_seq=seq,
                ))
            
            # ZONE_EXIT
            exit_time = current_time + timedelta(seconds=dwell)
            seq += 1
            events.append(_make_event(
                event_type="ZONE_EXIT",
                camera_id=cam,
                visitor_id=visitor_id,
                timestamp=exit_time,
                zone_id=zone,
                dwell_ms=dwell * 1000,
                confidence=random.uniform(0.75, 0.95),
                session_seq=seq,
            ))
            
            current_time = exit_time + timedelta(seconds=random.randint(10, 45))

    # Billing queue
    if random.random() < BILLING_PROBABILITY:
        seq += 1
        queue_depth = billing_queue_depth + 1
        queue_delta = 1
        
        events.append(_make_event(
            event_type="BILLING_QUEUE_JOIN",
            camera_id=CAMERAS["billing"],
            visitor_id=visitor_id,
            timestamp=current_time,
            zone_id=BILLING_ZONE,
            confidence=random.uniform(0.80, 0.95),
            queue_depth=queue_depth,
            session_seq=seq,
        ))
        
        # Wait in queue
        queue_wait = random.randint(30, 180)
        current_time += timedelta(seconds=queue_wait)
        
        # Abandon or purchase
        if random.random() < ABANDON_PROBABILITY:
            seq += 1
            events.append(_make_event(
                event_type="BILLING_QUEUE_ABANDON",
                camera_id=CAMERAS["billing"],
                visitor_id=visitor_id,
                timestamp=current_time,
                zone_id=BILLING_ZONE,
                confidence=random.uniform(0.80, 0.95),
                session_seq=seq,
            ))
            queue_delta = -1
        else:
            purchased = True
            queue_delta = -1
        
        current_time += timedelta(seconds=random.randint(10, 60))

    # Possible reentry
    if random.random() < REENTRY_PROBABILITY:
        # EXIT first
        seq += 1
        events.append(_make_event(
            event_type="EXIT",
            camera_id=CAMERAS["entry"],
            visitor_id=visitor_id,
            timestamp=current_time,
            confidence=random.uniform(0.70, 0.95),
            session_seq=seq,
        ))
        
        # Come back after a short break
        current_time += timedelta(minutes=random.randint(2, 15))
        seq += 1
        events.append(_make_event(
            event_type="REENTRY",
            camera_id=CAMERAS["entry"],
            visitor_id=visitor_id,
            timestamp=current_time,
            confidence=random.uniform(0.70, 0.95),
            session_seq=seq,
        ))
        
        current_time += timedelta(minutes=random.randint(3, 10))

    # Final EXIT
    seq += 1
    events.append(_make_event(
        event_type="EXIT",
        camera_id=CAMERAS["entry"],
        visitor_id=visitor_id,
        timestamp=current_time,
        confidence=random.uniform(0.70, 0.95),
        session_seq=seq,
    ))

    return events, purchased, queue_delta


def run_simulation(
    duration_hours: float = 10,
    start_time: Optional[datetime] = None,
    output_path: str = "pipeline/output/events.jsonl",
    seed: int = 42,
) -> List[Dict]:
    """
    Run a full store simulation.
    
    Args:
        duration_hours: Hours to simulate
        start_time: Simulation start time (defaults to today 09:00 UTC)
        output_path: Path to write events JSONL
        seed: Random seed for reproducibility
        
    Returns:
        List of all generated events
    """
    random.seed(seed)
    
    if start_time is None:
        today = datetime.now(timezone.utc).replace(hour=9, minute=0, second=0, microsecond=0)
        start_time = today
    
    end_time = start_time + timedelta(hours=duration_hours)
    
    print(f"[STORE] Simulating store {STORE_ID}")
    print(f"[TIME]  {start_time.isoformat()} -> {end_time.isoformat()}")
    print(f"[CAMS]  Cameras: {list(CAMERAS.values())}")
    print()
    
    all_events = []
    
    # Generate staff events
    print("[STAFF] Generating staff events...")
    staff_events = generate_staff_events(start_time, duration_hours)
    all_events.extend(staff_events)
    print(f"   Generated {len(staff_events)} staff events for {STAFF_COUNT} staff members")
    
    # Generate customer sessions
    print("[CUSTOMERS] Generating customer sessions...")
    current_time = start_time
    total_visitors = 0
    total_purchases = 0
    queue_depth = 0
    
    while current_time < end_time:
        # Vary arrival rate by time of day
        hour = current_time.hour
        rate_multiplier = _hourly_rate_multiplier(hour)
        avg_gap = 3600 / (AVG_VISITORS_PER_HOUR * rate_multiplier)
        gap = max(30, int(random.expovariate(1 / avg_gap)))
        
        current_time += timedelta(seconds=gap)
        if current_time >= end_time:
            break
        
        session_events, purchased, queue_delta = generate_customer_session(
            entry_time=current_time,
            billing_queue_depth=max(0, queue_depth),
        )
        all_events.extend(session_events)
        total_visitors += 1
        queue_depth = max(0, queue_depth + queue_delta)
        if purchased:
            total_purchases += 1
    
    print(f"   Generated {total_visitors} customer sessions")
    print(f"   Purchases: {total_purchases} ({total_purchases/max(1,total_visitors)*100:.1f}% conversion)")
    
    # Sort all events by timestamp
    all_events.sort(key=lambda e: e['timestamp'])
    
    # Write to file
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    
    with open(output, 'w', encoding='utf-8') as f:
        for event in all_events:
            f.write(json.dumps(event, separators=(',', ':')) + '\n')
    
    print()
    print(f"[OK] Generated {len(all_events)} total events")
    print(f"[FILE] Written to {output}")
    
    return all_events


def _make_event(
    event_type: str,
    camera_id: str,
    visitor_id: str,
    timestamp: datetime,
    zone_id: Optional[str] = None,
    dwell_ms: int = 0,
    is_staff: bool = False,
    confidence: float = 0.9,
    queue_depth: Optional[int] = None,
    session_seq: int = 1,
) -> Dict:
    """Construct an event dict matching the exact schema."""
    return {
        "event_id": str(uuid.uuid4()),
        "store_id": STORE_ID,
        "camera_id": camera_id,
        "visitor_id": visitor_id,
        "event_type": event_type,
        "timestamp": timestamp.strftime('%Y-%m-%dT%H:%M:%SZ'),
        "zone_id": zone_id,
        "dwell_ms": dwell_ms,
        "is_staff": is_staff,
        "confidence": round(confidence, 4),
        "metadata": {
            "queue_depth": queue_depth,
            "sku_zone": zone_id,
            "session_seq": session_seq,
        }
    }


def _zone_to_camera(zone: str) -> str:
    """Map zone to its camera."""
    if zone in ("SKINCARE", "HAIRCARE"):
        return CAMERAS["floor1"]
    elif zone in ("MAKEUP", "FRAGRANCE"):
        return CAMERAS["floor2"]
    elif zone == "BILLING":
        return CAMERAS["billing"]
    else:
        return CAMERAS["floor1"]


def _hourly_rate_multiplier(hour: int) -> float:
    """Traffic rate multiplier by hour of day (store opens 9am, closes 9pm)."""
    rates = {
        9: 0.5, 10: 0.8, 11: 1.2, 12: 1.5, 13: 1.3,
        14: 1.0, 15: 1.1, 16: 1.4, 17: 1.6, 18: 1.8,
        19: 1.5, 20: 1.0, 21: 0.4,
    }
    return rates.get(hour, 0.6)


if __name__ == "__main__":
    events = run_simulation()
    print(f"\n[SUMMARY]")
    print(f"   Total events: {len(events)}")
    
    by_type = {}
    for e in events:
        t = e['event_type']
        by_type[t] = by_type.get(t, 0) + 1
    
    for t, c in sorted(by_type.items()):
        print(f"   {t}: {c}")
