"""Listening service ASGI entry point and OpenAPI export."""

import json
import os
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.errors import (
    MESSAGES,
    STATUS_CODES,
    ApiError,
    ErrorCode,
    ItemFailure,
    UnimplementedRouteError,
)
from app.routers import (
    admin,
    answers,
    attempts,
    audio,
    audio_files,
    auth,
    feedback,
    progress,
    results,
    tests,
)
from app.schemas.http import ErrorDetail, ErrorEnvelope, ItemError
from app.security import configure_security, limit_submission
from app.services.feedback.worker import stop_feedback_jobs


def envelope(
    status: int,
    code: ErrorCode,
    items: list[ItemFailure] | None = None,
    headers: Mapping[str, str] | None = None,
    *,
    message: str | None = None,
) -> JSONResponse:
    detail = ErrorDetail(
        code=code,
        message=MESSAGES[code] if message is None else message,
        items=None
        if items is None
        else [ItemError(question_id=item.question_id, code=item.code) for item in items],
    )
    body = ErrorEnvelope(error=detail).model_dump(mode="json", exclude_none=True)
    return JSONResponse(body, status_code=status, headers=headers)


@asynccontextmanager
async def lifespan(service: FastAPI) -> AsyncIterator[None]:
    yield
    stop_feedback_jobs()  # never wait for a backlog of LLM jobs on shutdown or reload


def create_app() -> FastAPI:
    service = FastAPI(title="Agentic IELTS Listening API", version="0.1.0", lifespan=lifespan)
    configure_security(
        service, [s.strip() for s in os.getenv("CORS_ORIGINS", "").split(",") if s.strip()]
    )

    @service.exception_handler(UnimplementedRouteError)
    async def unavailable(request: Request, exc: UnimplementedRouteError) -> JSONResponse:
        return envelope(501, ErrorCode.NOT_IMPLEMENTED)

    @service.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        return envelope(422, ErrorCode.INVALID_REQUEST)

    @service.exception_handler(ApiError)
    async def api_error(request: Request, exc: ApiError) -> JSONResponse:
        return envelope(exc.status, exc.code, exc.items, message=exc.message)

    @service.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        code = STATUS_CODES.get(exc.status_code, ErrorCode.INVALID_REQUEST)
        return envelope(exc.status_code, code, headers=exc.headers)

    for module in (
        auth,
        tests,
        attempts,
        answers,
        audio,
        audio_files,
        results,
        feedback,
        progress,
        admin,
    ):
        service.include_router(
            module.router,
            dependencies=[Depends(limit_submission)] if module is results else None,
            prefix="/api/v1",
            responses={
                501: {
                    "model": ErrorEnvelope,
                    "content": {
                        "application/json": {
                            "examples": {
                                "pending": {
                                    "value": {
                                        "error": {
                                            "code": "not_implemented",
                                            "message": "This operation is not implemented yet.",
                                        }
                                    }
                                }
                            }
                        }
                    },
                },
                422: {"model": ErrorEnvelope},
            },
        )

    @service.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @service.get("/ready")
    def ready() -> dict[str, str]:
        return {"status": "ok"}

    return service


app = create_app()

if __name__ == "__main__":
    print(json.dumps(app.openapi(), indent=2, sort_keys=True))
