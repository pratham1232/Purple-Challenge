"""
Purplle Store Intelligence — FastAPI Application
Main entry point for the Intelligence API.
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.database import init_db, close_db
from app.pos import load_pos_data
from app.middleware import StructuredLoggingMiddleware
from app.ingestion import router as ingestion_router
from app.metrics import router as metrics_router
from app.funnel import router as funnel_router
from app.heatmap import router as heatmap_router
from app.anomalies import router as anomalies_router
from app.health import router as health_router

# Configure root logger for structlog/JSON-like output
logging.basicConfig(
    level=logging.INFO,
    format='%(message)s'  # Raw message (which will be JSON from our middleware)
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifecycle events for the FastAPI application."""
    logger.info('{"event": "startup", "message": "Initializing database"}')
    await init_db()
    
    logger.info('{"event": "startup", "message": "Loading POS data"}')
    await load_pos_data()
    
    logger.info('{"event": "startup", "message": "Application ready"}')
    yield
    
    logger.info('{"event": "shutdown", "message": "Closing database connections"}')
    await close_db()


# Initialize FastAPI app
app = FastAPI(
    title="Purplle Store Intelligence API",
    description="Real-time retail analytics from CCTV computer vision",
    version="1.0.0",
    lifespan=lifespan,
)

# Add middleware
app.add_middleware(StructuredLoggingMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers
app.include_router(ingestion_router)
app.include_router(metrics_router)
app.include_router(funnel_router)
app.include_router(heatmap_router)
app.include_router(anomalies_router)
app.include_router(health_router)

# Mount static files for dashboard
import os
static_dir = os.path.join(os.path.dirname(__file__), "static")
os.makedirs(static_dir, exist_ok=True)
app.mount("/static", StaticFiles(directory=static_dir), name="static")


@app.get("/", include_in_schema=False)
async def root():
    """Redirect root to dashboard."""
    from fastapi.responses import RedirectResponse
    return RedirectResponse(url="/dashboard")


@app.get("/dashboard", response_class=HTMLResponse, include_in_schema=False)
async def dashboard():
    """Serve the live dashboard HTML."""
    try:
        with open(os.path.join(static_dir, "dashboard.html"), "r", encoding="utf-8") as f:
            content = f.read()
        return HTMLResponse(content=content)
    except FileNotFoundError:
        return HTMLResponse(
            status_code=404,
            content="<h1>Dashboard not found</h1><p>Please ensure dashboard.html exists in app/static/</p>"
        )
