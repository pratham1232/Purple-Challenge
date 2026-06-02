# Architectural Choices & AI Reasoning

This document outlines three major technical decisions made during the development of the Purplle Store Intelligence system, specifically highlighting how AI reasoning was leveraged to arrive at the final choices.

## 1. Model Selection Rationale: YOLOv8 vs. Alternatives
**The Problem**: We needed a robust person detection model capable of running near real-time (15fps) while maintaining high accuracy for multi-object tracking.
**AI Suggestion**: When prompted for the best object detection framework, the AI initially suggested a heavyweight combination of Faster R-CNN for high-accuracy bounding boxes, paired with DeepSORT for tracking, noting that this is the gold standard for accuracy in crowded environments.
**What Was Chosen (and Why)**: I rejected Faster R-CNN in favour of **YOLOv8** (specifically `yolov8n` or `yolov8m`). 
*Reasoning*: The AI's suggestion prioritized absolute accuracy, but failed to account for the real-world computational constraints of deploying multiple streams on edge nodes. YOLOv8 provides a significantly better speed-to-accuracy tradeoff. Furthermore, by pairing YOLOv8 with ByteTrack (which utilizes low-confidence bounding boxes for association rather than discarding them), we achieved the necessary tracking stability in occluded retail environments without the massive GPU overhead of a two-stage detector.

## 2. API Architecture Choice: FastAPI + Async SQLite
**The Problem**: The backend needs to ingest a high volume of events (`JSONL` streams) and serve live dashboard metrics simultaneously, without requiring a massive infrastructure footprint for a simple deployment.
**AI Suggestion**: The AI strongly recommended a standard enterprise stack: Django or Flask, backed by a dedicated PostgreSQL container and Redis for caching the live metrics.
**What Was Chosen (and Why)**: I opted for **FastAPI** coupled with an asynchronous **SQLite** database (`aiosqlite`).
*Reasoning*: While the AI's suggestion of Postgres+Redis is excellent for massive scale, the project requirements specifically favoured a lightweight, easily containerised solution. FastAPI's native `asyncio` support allows it to handle thousands of concurrent ingestion requests. By using `aiosqlite`, we maintain the zero-configuration portability of a local file database while avoiding the blocking I/O issues that traditionally plague standard SQLite in highly concurrent web applications. This choice removed two bulky dependencies (Postgres and Redis) from the `docker-compose.yml`, drastically simplifying deployment.

## 3. Schema Design Rationale: Flat Events vs. Relational Normalisation
**The Problem**: Designing the database schema for the incoming event stream. Events vary from simple `ENTRY` logs to complex `BILLING_QUEUE_JOIN` events with varying metadata.
**AI Suggestion**: The AI suggested a highly normalised relational schema: a `Visitors` table, a `Sessions` table, a `Zones` table, and an `Events` table containing foreign keys linking to all the above.
**What Was Chosen (and Why)**: I chose a heavily denormalised, flat `events` table with a flexible JSON column.
*Reasoning*: Analytics workloads (OLAP) perform poorly on highly normalised schemas when calculating time-series metrics. By storing events in a single table with columns for `visitor_id`, `event_type`, `timestamp`, and a `metadata_json` column, we can query funnel drops and zone heatmaps in a single pass without expensive `JOIN` operations. The `JSON` column allows us to attach event-specific data (like `queue_depth` for billing events) without altering the schema.
