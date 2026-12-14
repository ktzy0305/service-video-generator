from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from api.video_generation.router import router as video_generation_router
from domain.exceptions import VideoGenerationError

app = FastAPI()
app.include_router(video_generation_router)


@app.exception_handler(VideoGenerationError)
def video_generation_error_handler(
    request: Request, exc: VideoGenerationError
) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
        headers=exc.headers,
    )
