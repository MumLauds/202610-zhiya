import re

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.services.health import is_ready
from app.services.image_generation import image_generation_settings

router = APIRouter(prefix="/api/v1")


@router.get("/health")
def health(request: Request, includeIllustration: bool = False):
    request_id = request.state.request_id
    if is_ready():
        data = {"status": "ok"}
        if includeIllustration:
            settings = image_generation_settings()
            capability = {"status": "NOT_CONFIGURED"}
            if settings is not None:
                capability = {"status": "AVAILABLE"}
                if re.fullmatch(r"qwen-image-\d+\.\d+(?:-turbo|-pro)?", settings.model):
                    capability["model"] = settings.model
            return JSONResponse(
                content={"data": {**data, "illustration": capability}, "requestId": request_id},
                headers={"Cache-Control": "no-store"},
            )
        return {"data": data, "requestId": request_id}
    return JSONResponse(
        status_code=503,
        content={
            "error": {
                "code": "DEPENDENCY_UNAVAILABLE",
                "message": "服务暂不可用",
                "retryable": True,
            },
            "requestId": request_id,
        },
    )
