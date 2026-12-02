from fastapi import FastAPI

from nvtracker.api.health import router as health_router
from nvtracker.api.v1.admin import router as admin_router
from nvtracker.api.v1.billing import router as billing_router
from nvtracker.api.v1.chat import router as chat_router
from nvtracker.api.v1.integrations import router as integrations_router
from nvtracker.api.v1.models import router as models_router
from nvtracker.config import settings
from nvtracker.logging import configure_logging


def create_app() -> FastAPI:
    configure_logging(settings.log_level)
    app = FastAPI(title="NVTracker Inference Billing API", version="0.1.0")
    app.include_router(health_router)
    app.include_router(models_router)
    app.include_router(chat_router)
    app.include_router(admin_router)
    app.include_router(billing_router)
    app.include_router(integrations_router)
    return app


app = create_app()
