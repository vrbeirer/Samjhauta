import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from backend.negotiations import invites_router
from backend.negotiations import router as negotiations_router


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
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
    yield


app = FastAPI(
    title="Samjhauta",
    lifespan=lifespan,
    openapi_url=None,
    docs_url=None,
    redoc_url=None,
)
app.include_router(negotiations_router)
app.include_router(invites_router)


@app.exception_handler(RequestValidationError)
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


@app.get("/health")
def health() -> HealthResponse:
    return HealthResponse()
