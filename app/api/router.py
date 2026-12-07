from fastapi import APIRouter

from app.api.routes import app_api, health, telegram

api_router = APIRouter()
api_router.include_router(health.router)

# Фронтенд обращается к {VITE_API_URL}/api/..., поэтому эти маршруты — под /api.
frontend_router = APIRouter()
frontend_router.include_router(app_api.router)
frontend_router.include_router(telegram.router)
