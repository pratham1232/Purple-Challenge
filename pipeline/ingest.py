"""
Purplle Store Intelligence - Event Ingestion Script
Reads events.jsonl and POSTs them in batches to the API.
"""

import json
import sys
import time
from pathlib import Path

try:
    import httpx
except ImportError:
    print("httpx not installed. Run: pip install httpx")
    sys.exit(1)


API_URL = "http://localhost:8000/events/ingest"
BATCH_SIZE = 100
EVENTS_FILE = "pipeline/output/events.jsonl"


def ingest_events():
    path = Path(EVENTS_FILE)
    if not path.exists():
        print(f"[ERROR] Events file not found: {EVENTS_FILE}")
        print("Run the simulator first: python -m pipeline.simulate")
        sys.exit(1)

    # Read all events
    events = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                events.append(json.loads(line))

    print(f"[INGEST] Loaded {len(events)} events from {EVENTS_FILE}")
    print(f"[INGEST] Sending in batches of {BATCH_SIZE} to {API_URL}")
    print()

    total_accepted = 0
    total_rejected = 0
    total_batches = 0
    start_time = time.time()

    client = httpx.Client(timeout=30.0)

    for i in range(0, len(events), BATCH_SIZE):
        batch = events[i:i + BATCH_SIZE]
        total_batches += 1

        try:
            response = client.post(API_URL, json={"events": batch})
            if response.status_code == 200:
                data = response.json()
                total_accepted += data.get("accepted", 0)
                total_rejected += data.get("rejected", 0)
                print(f"  Batch {total_batches}: {data.get('accepted', 0)} accepted, {data.get('rejected', 0)} rejected")
            else:
                print(f"  Batch {total_batches}: HTTP {response.status_code} - {response.text[:200]}")
        except Exception as e:
            print(f"  Batch {total_batches}: ERROR - {e}")

    client.close()
    elapsed = time.time() - start_time

    print()
    print(f"[DONE] Ingestion complete in {elapsed:.1f}s")
    print(f"  Total accepted: {total_accepted}")
    print(f"  Total rejected: {total_rejected}")
    print(f"  Batches sent: {total_batches}")
    print()
    print(f"[INFO] Dashboard: http://localhost:8000/dashboard")
    print(f"[INFO] API Docs: http://localhost:8000/docs")


if __name__ == "__main__":
    ingest_events()
