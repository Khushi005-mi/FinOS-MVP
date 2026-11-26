import uuid
import time
import logging
from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import settings
import os
from app.core.security_middleware import RateLimitMiddleware, SecurityHeadersMiddleware
from app.api.router import api_router

# Configure structured JSON logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("finos.main")

app = FastAPI(
    title=settings.PROJECT_NAME,
    version="1.0.0",
    docs_url="/docs",       # Explicitly enable swagger docs at /docs
    redoc_url="/redoc",
)

# 1. Production CORS Middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in os.environ.get("CORS_ORIGINS", "http://localhost:3000,http://localhost:3001").split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RateLimitMiddleware)

# 2. Request Correlation ID & Logging Middleware
@app.middleware("http")
async def add_request_id_and_logging(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    start_time = time.time()
    
    logger.info(f"Incoming request: {request.method} {request.url.path} [ID: {request_id}]")
    response = await call_next(request)
    
    process_time = (time.time() - start_time) * 1000
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Process-Time-Ms"] = f"{process_time:.2f}"
    
    logger.info(f"Completed request: {request.method} {request.url.path} - Status: {response.status_code} [Time: {process_time:.2f}ms] [ID: {request_id}]")
    return response

# 3. Global Exception Handler
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled exception on {request.url.path}: {str(exc)}", exc_info=True)
    origin = request.headers.get("origin", "*")
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "detail": "Internal server error. Our engineering team has been notified.",
            "error_summary": str(exc)
        },
        headers={
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Credentials": "true",
            "Access-Control-Allow-Methods": "*",
            "Access-Control-Allow-Headers": "*",
        }
    )

# 4. Root Welcome Route
@app.get("/", status_code=status.HTTP_200_OK)
async def root():
    return {"message": "Welcome to FinOS Financial Brain API", "docs": "/docs"}

# 5. SRE Liveness & Readiness Probe
@app.get("/healthz", status_code=status.HTTP_200_OK)
async def health_check():
    return {"status": "healthy", "service": "FinOS Financial Brain"}

# 6. Mount API Router under /api/v1
app.include_router(api_router, prefix=settings.API_V1_STR)