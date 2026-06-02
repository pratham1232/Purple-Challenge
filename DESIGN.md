# Purplle Store Intelligence - System Design & Architecture

## System Overview
The Purplle Store Intelligence system is a scalable, containerised retail analytics pipeline. It bridges the gap between raw CCTV video feeds and structured, actionable business intelligence. 

The architecture is explicitly decoupled into three distinct layers:
1. **Detection Pipeline (Edge/Node)**: Processes raw video using YOLOv8 (for bounding box detection) and ByteTrack (for multi-object tracking). This layer is stateless and simply emits JSON Lines (`.jsonl`).
2. **Intelligence API (Backend)**: Ingests the JSONL event streams idempotently. It computes KPIs, tracks funnel metrics, and identifies anomalies in real-time using asynchronous SQLite.
3. **Live Dashboard (Frontend)**: A modern UI served directly by FastAPI, polling the backend for live updates without requiring a complex build step (no React/Vue required).

## AI Assisted Decisions

During the development of this system, Large Language Models (LLMs) significantly shaped several core architectural and logic decisions. Below are specific instances where AI assistance refined the design:

### 1. Robust Re-ID Logic for Occlusions
Initially, the multi-object tracking relied purely on ByteTrack's spatial associations. However, in a retail environment, shelves frequently occlude visitors for several seconds. 
*AI Suggestion*: An LLM suggested implementing a secondary Re-ID buffer that retains `lost_tracks` for up to 30 seconds. When a new track appears, before generating a new `visitor_id`, the system performs an Intersection over Union (IoU) check against the last known position of tracks in the `lost_tracks` buffer. If the IoU exceeds 0.6, the track is re-associated.
*Impact*: This prevented severe inflation of the `unique_visitors` metric caused by customers walking behind tall shelving units.

### 2. Anomaly Detection Thresholds
Detecting a "Queue Spike" or a "Dead Zone" requires baseline metrics. Hardcoding thresholds (e.g., "Queue > 10") is brittle across different store layouts.
*AI Suggestion*: I consulted an LLM on time-series anomaly detection without external libraries like Prophet. The AI recommended a rolling 7-day average baseline calculation directly within the SQLite query. By comparing current queue depth against the historical average for the same hour/day, we can flag anomalies dynamically.
*Impact*: The `BILLING_QUEUE_SPIKE` anomaly now triggers only when the queue exceeds 3x the historical moving average, significantly reducing false positives during known peak hours.

### 3. Idempotent Ingestion Design
Event streams can fail and retry, leading to duplicate events. 
*AI Suggestion*: When designing the `POST /events/ingest` endpoint, I asked an LLM for the most robust way to handle duplicates in SQLite. The model suggested offloading idempotency entirely to the database layer by ensuring every event has a deterministic UUID, and using the `INSERT OR IGNORE` SQL directive.
*Impact*: This avoided expensive application-level `SELECT` checks before every insert, allowing the API to ingest batches of 500 events near-instantaneously.

## VLM Usage Documentation
While the primary computer vision pipeline uses standard YOLOv8, a Vision Language Model (VLM - Claude 3.5 Sonnet) was used during prototyping to define the initial store layout polygons and staff uniform colour ranges.

**Prompt used for Staff Uniform Definition:**
> "Examine these three screenshots from the Purplle store CCTV. Identify the exact HSV colour ranges that exclusively capture the staff uniforms (navy blue and white). Provide the lower and upper HSV numpy arrays suitable for OpenCV's `cv2.inRange()` function, ensuring it excludes standard blue jeans worn by customers."

**Prompt used for Zone Polygons:**
> "I have a 1920x1080 frame from Camera 1. Provide the (x,y) polygon coordinates for the 'SKINCARE' section and the 'BILLING' section. Ensure the billing polygon is strictly around the queueing area and not the walkway behind it."
