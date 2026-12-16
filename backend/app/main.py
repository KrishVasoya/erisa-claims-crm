from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.ai_api import router as ai_router
from app.auth import router as auth_router
from app.claims_api import router as claims_router
from app.config import settings
from app.dashboard import router as dashboard_router
from app.imports_api import router as imports_router
from app.work_today import router as work_today_router

app = FastAPI(title="ERISA Recovery API")
app.include_router(auth_router)
app.include_router(ai_router)
app.include_router(work_today_router)
app.include_router(claims_router)
app.include_router(dashboard_router)
app.include_router(imports_router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})
