# Purplle Store Intelligence

A containerised retail analytics pipeline that converts CCTV video feeds into structured events, processes them through a FastAPI intelligence layer, and visualises the data in a live dashboard.

## Setup in 5 Commands

### Linux / macOS (Bash)
```bash
# 1. Create a virtual environment
python -m venv venv && source venv/bin/activate

# 2. Install dependencies (API + Pipeline)
pip install -r requirements.txt -r pipeline/requirements.txt

# 3. Start the Intelligence API & Dashboard
uvicorn app.main:app --host 0.0.0.0 --port 8000 &

# 4. Generate simulated events (or use real CCTV: ./pipeline/run.sh --video clip.mp4)
python -m pipeline.simulate

# 5. Ingest the generated events into the API
python -m pipeline.ingest
```

### Windows (PowerShell)
```powershell
# 1. Create a virtual environment
python -m venv venv; .\venv\Scripts\Activate.ps1

# 2. Install dependencies (API + Pipeline)
pip install -r requirements.txt -r pipeline\requirements.txt

# 3. Start the Intelligence API & Dashboard (in a separate terminal)
uvicorn app.main:app --host 0.0.0.0 --port 8000

# 4. Generate simulated events (in another terminal, with venv activated)
python -m pipeline.simulate

# 5. Ingest the generated events into the API
python -m pipeline.ingest
```

## View Dashboard

Once running, navigate to:
**http://localhost:8000/dashboard**

## System Architecture

1. **Detection Pipeline (`/pipeline`)**: Python computer vision layer using YOLOv8 and ByteTrack to detect persons, assign visitor tokens via Re-ID, detect entry/exit line crossings, determine staff via colour heuristics, and track zone dwells using point-in-polygon checks.
2. **Event Stream (`/pipeline/output`)**: Events emitted as strictly typed JSONL.
3. **Intelligence API (`/app`)**: FastAPI service with an asynchronous SQLite database (via `aiosqlite`) to ingest events idempotently and serve analytics.
4. **Live Dashboard (`/app/static`)**: Premium glassmorphism UI served directly by FastAPI. No build step required.

## API Documentation

Interactive API documentation available at:
**http://localhost:8000/docs**

Key endpoints:
- `POST /events/ingest`: Batch ingestion of up to 500 events
- `GET /stores/{id}/metrics`: KPI metrics (conversion, queue depth, abandonment)
- `GET /stores/{id}/funnel`: Session-based conversion funnel
- `GET /stores/{id}/heatmap`: Zone frequency and dwell scores
- `GET /stores/{id}/anomalies`: Queue spikes, conversion drops, dead zones, and stale feeds
- `GET /health`: System and camera feed health

## Testing

```bash
pip install -r requirements.txt pytest pytest-asyncio pytest-cov httpx
pytest tests/ -v --cov=app --cov=pipeline
```
