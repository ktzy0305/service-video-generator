from typing import Annotated
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

from api.dependencies import get_video_generation_service
from api.schemas.video_generation import VideoGenerationRequest, VideoJob
from domain.video_generation import OpenRouterJob
from services.video_generation_service import VideoGenerationService, Origin, video_chunks

router = APIRouter(prefix="/video-generation", tags=["Video generation"])
JobId = Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]+$", max_length=256)]


Service = Annotated[VideoGenerationService, Depends(get_video_generation_service)]


def local_job(job: OpenRouterJob, request: Request) -> VideoJob:
    parts = urlsplit(job.polling_url)
    query = urlencode({"origin": f"{parts.scheme}://{parts.netloc}"})
    def link(name: str) -> str:
        return f"{request.url_for(name, job_id=job.id)}?{query}"
    return VideoJob(**(job.model_dump() | {
        "polling_url": link("video_status"),
        "result_url": link("video_result"),
        "content_urls": [f'{link("video_content")}&index={i}' for i in range(len(job.unsigned_urls))],
    }))


@router.post("/create", status_code=202, response_model=VideoJob, response_model_exclude_none=True)
def create(body: VideoGenerationRequest, request: Request, response: Response, service: Service):
    """Submit text, image, audio, image + audio, or video inputs. Returns immediately."""
    job = local_job(service.create(body.model_dump(mode="json", exclude_none=True, exclude_unset=True)), request)
    response.headers["Location"] = job.polling_url
    response.headers["Cache-Control"] = "no-store"
    return job


@router.get("/{job_id}/status", name="video_status", response_model=VideoJob, response_model_exclude_none=True)
def get_status(job_id: JobId, request: Request, response: Response, service: Service, origin: Origin | None = None):
    """Poll once; stop polling on completed, failed, cancelled, or expired."""
    response.headers["Cache-Control"] = "no-store"
    return local_job(service.status(job_id, origin), request)


@router.get("/{job_id}/result", name="video_result", response_model=VideoJob, response_model_exclude_none=True)
def get_result(job_id: JobId, request: Request, response: Response, service: Service, origin: Origin | None = None):
    """Return completed outputs; 409 if unfinished/failed/cancelled, 410 if expired."""
    response.headers["Cache-Control"] = "no-store"
    return local_job(service.completed(job_id, origin), request)


@router.get("/{job_id}/content", name="video_content", response_class=StreamingResponse)
def get_content(
    job_id: JobId,
    service: Service,
    origin: Origin | None = None,
    index: Annotated[int, Query(ge=0)] = 0,
    range_header: Annotated[str | None, Header(alias="Range", max_length=256)] = None,
    if_range: Annotated[str | None, Header(alias="If-Range", max_length=256)] = None,
):
    """Stream a completed output without exposing the OpenRouter API key."""
    upstream = service.content(service.completed(job_id, origin), index, range_header, if_range)
    headers = {"Cache-Control": "no-store"}
    for name in ("Accept-Ranges", "Content-Range", "ETag", "Last-Modified"):
        if name in upstream.headers:
            headers[name] = upstream.headers[name]
    # iter_bytes decodes compressed responses. Preserve byte lengths only for
    # identity encoding, which we explicitly request from OpenRouter.
    if upstream.headers.get("Content-Encoding", "identity") == "identity" and "Content-Length" in upstream.headers:
        headers["Content-Length"] = upstream.headers["Content-Length"]
    return StreamingResponse(
        video_chunks(upstream),
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type", "video/mp4"),
        headers=headers,
        background=BackgroundTask(upstream.close),
    )
