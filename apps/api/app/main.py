"""Listening service ASGI entry point and OpenAPI export."""

import json

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.errors import ErrorCode, UnimplementedRouteError
from app.routers import admin, attempts, audio, auth, progress, results, tests
from app.schemas.http import ErrorEnvelope


def create_app() -> FastAPI:
    service = FastAPI(title="Agentic IELTS Listening API", version="0.1.0")

    @service.exception_handler(UnimplementedRouteError)
    async def unavailable(request: Request, exc: UnimplementedRouteError) -> JSONResponse:
        return JSONResponse(
            {
                "error": {
                    "code": ErrorCode.NOT_IMPLEMENTED,
                    "message": "This operation is not implemented yet.",
                }
            },
            status_code=501,
        )

    @service.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            {"error": {"code": "invalid_request", "message": "Invalid request parameters."}},
            status_code=422,
        )

    for module in (auth, tests, attempts, audio, results, progress, admin):
        service.include_router(
            module.router,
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
