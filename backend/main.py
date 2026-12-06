import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from backend import vendor_refresh, worker
from backend.ingress import frontend_origins, trusted_ingress_networks
from backend.negotiations import invites_router
from backend.negotiations import router as negotiations_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    deployment = os.getenv("SAMJHAUTA_DEPLOYMENT", "local")
    render_preview = os.getenv("IS_PULL_REQUEST")
    vercel_environment = os.getenv("VERCEL_ENV")
    vercel_target = os.getenv("VERCEL_TARGET_ENV")

    if (
        deployment not in {"local", "production"}
        or render_preview not in {None, "false"}
        or (os.getenv("RENDER") is not None and render_preview != "false")
        or vercel_environment not in {None, "development", "production"}
        or vercel_target not in {None, "development", "production"}
        or (os.getenv("VERCEL") is not None and vercel_environment != "production")
    ):
        raise RuntimeError(
            "Samjhauta cannot start in preview, staging, or an unknown deployment."
        )
    app.state.trusted_ingress = trusted_ingress_networks()
    if os.getenv("SAMJHAUTA_RUN_JOBS") != "1":
        yield
        return

    wake = asyncio.Event()
    app.state.wake_worker = wake.set
    async with asyncio.TaskGroup() as jobs:
        negotiation_job = jobs.create_task(worker.serve(wake))
        pricing_job = jobs.create_task(vendor_refresh.serve())
        try:
            yield
        finally:
            negotiation_job.cancel()
            pricing_job.cancel()
            del app.state.wake_worker


async def invalid_request(_: Request, error: RequestValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={
            "detail": [
                {
                    "type": item["type"],
                    "loc": item["loc"][:-1]
                    if item["type"] == "extra_forbidden"
                    else item["loc"],
                    "msg": item["msg"],
                }
                for item in error.errors()
            ],
        },
    )


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


def health() -> HealthResponse:
    return HealthResponse()


def create_app() -> FastAPI:
    app = FastAPI(
        title="Samjhauta",
        lifespan=lifespan,
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=frontend_origins(),
        allow_methods=["GET", "POST", "PUT"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Idempotency-Key",
            "Last-Event-ID",
        ],
    )
    app.include_router(negotiations_router)
    app.include_router(invites_router)
    app.add_exception_handler(RequestValidationError, invalid_request)
    app.add_api_route("/health", health, methods=["GET"])
    return app


app = create_app()
