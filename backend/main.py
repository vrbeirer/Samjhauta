from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

from backend.negotiations import router as negotiations_router

app = FastAPI(title="Samjhauta")
app.include_router(negotiations_router)


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


@app.get("/health")
def health() -> HealthResponse:
    return HealthResponse()
