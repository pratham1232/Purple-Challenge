"""
Purplle Store Intelligence — Structured Logging Middleware
"""

import logging
import time
import uuid
import json
from typing import Callable

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

logger = logging.getLogger(__name__)


class StructuredLoggingMiddleware(BaseHTTPMiddleware):
    """
    Middleware for structured JSON logging of all requests.
    Logs trace_id, store_id (if present), endpoint, latency, and status.
    """

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        trace_id = str(uuid.uuid4())
        start_time = time.time()
        
        # Try to extract store_id from path if present
        store_id = None
        path = request.url.path
        if "/stores/" in path:
            parts = path.split("/")
            try:
                idx = parts.index("stores")
                if len(parts) > idx + 1:
                    store_id = parts[idx + 1]
            except (ValueError, IndexError):
                pass

        try:
            # Process request
            response = await call_next(request)
            
            # Calculate latency
            latency_ms = int((time.time() - start_time) * 1000)
            
            # Try to get event count for ingest endpoint from request state (set by route)
            event_count = getattr(request.state, "event_count", None)
            
            # Log structured data
            log_data = {
                "trace_id": trace_id,
                "endpoint": f"{request.method} {path}",
                "latency_ms": latency_ms,
                "status_code": response.status_code,
            }
            if store_id:
                log_data["store_id"] = store_id
            if event_count is not None:
                log_data["event_count"] = event_count
                
            logger.info(json.dumps(log_data))
            
            # Add trace ID to response headers
            response.headers["X-Trace-ID"] = trace_id
            return response
            
        except Exception as e:
            # Graceful degradation - never expose raw stack traces
            latency_ms = int((time.time() - start_time) * 1000)
            
            log_data = {
                "trace_id": trace_id,
                "endpoint": f"{request.method} {path}",
                "latency_ms": latency_ms,
                "status_code": 503,
                "error": str(e)
            }
            if store_id:
                log_data["store_id"] = store_id
                
            logger.error(json.dumps(log_data))
            
            # Determine error type
            error_msg = "INTERNAL_SERVER_ERROR"
            detail = "An unexpected error occurred"
            
            # Check if it's likely a DB error
            if "database" in str(e).lower() or "sqlite" in str(e).lower() or "connection" in str(e).lower():
                error_msg = "DATABASE_UNAVAILABLE"
                detail = "The database is currently unavailable. Please try again later."
                
            return JSONResponse(
                status_code=503,
                content={
                    "error": error_msg,
                    "detail": detail,
                    "trace_id": trace_id
                },
                headers={"X-Trace-ID": trace_id}
            )
