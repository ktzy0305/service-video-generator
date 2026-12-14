from collections.abc import Iterator
from typing import Literal
from urllib.parse import urlsplit

import httpx

from config import Config
from domain.exceptions import VideoGenerationError
from domain.video_generation import OpenRouterJob

Origin = Literal[
    "https://openrouter.ai", "https://eu.openrouter.ai", "https://us.openrouter.ai"
]

ORIGINS = {
    "https://openrouter.ai",
    "https://eu.openrouter.ai",
    "https://us.openrouter.ai",
}


class VideoGenerationService:
    def __init__(self, config: Config, client: httpx.Client):
        self.config = config
        self.client = client

    def trusted_url(self, url: str, path: str, origin: str) -> str:
        if url.startswith("/"):
            url = origin + url
        try:
            parts = urlsplit(url)
        except ValueError as exc:
            raise VideoGenerationError(
                502, "OpenRouter returned an invalid job URL"
            ) from exc
        if (
            f"{parts.scheme}://{parts.netloc}" not in ORIGINS
            or parts.path != path
            or parts.username
            or parts.password
            or parts.fragment
        ):
            raise VideoGenerationError(502, "OpenRouter returned an invalid job URL")
        return url

    def request(
        self, method: str, url: str, *, stream=False, headers: dict[str, str] | None = None, **kwargs
    ) -> httpx.Response:
        try:
            request = self.client.build_request(
                method,
                url,
                headers={
                    "Accept-Encoding": "identity",
                    **(headers or {}),
                    "Authorization": f"Bearer {self.config.openrouter_api_key}",
                },
                **kwargs,
            )
            response = self.client.send(request, stream=stream, follow_redirects=False)
        except httpx.TimeoutException as exc:
            raise VideoGenerationError(504, "OpenRouter request timed out") from exc
        except httpx.RequestError as exc:
            raise VideoGenerationError(502, "Unable to reach OpenRouter") from exc
        if not response.is_success:
            response.read()
            try:
                error = response.json().get("error", {})
                message = error.get("message") if isinstance(error, dict) else error
            except (ValueError, AttributeError):
                message = None
            code = (
                response.status_code
                if response.status_code in {400, 402, 404, 409, 410, 413, 416, 422, 429}
                else 502
            )
            headers = (
                {"Retry-After": response.headers["Retry-After"]}
                if "Retry-After" in response.headers
                else None
            )
            if response.status_code == 416 and "Content-Range" in response.headers:
                headers = {**(headers or {}), "Content-Range": response.headers["Content-Range"]}
            response.close()
            raise VideoGenerationError(
                code,
                {
                    "message": message or "OpenRouter request failed",
                    "upstream_status": response.status_code,
                },
                headers=headers,
            )
        return response

    def job(self, response: httpx.Response) -> OpenRouterJob:
        try:
            job = OpenRouterJob.model_validate(response.json())
        except ValueError as exc:
            raise VideoGenerationError(
                502, "OpenRouter returned an invalid job response"
            ) from exc
        job.polling_url = self.trusted_url(
            job.polling_url, f"/api/v1/videos/{job.id}", self.config.origin
        )
        job.unsigned_urls = [
            self.trusted_url(
                url, f"/api/v1/videos/{job.id}/content", self.config.origin
            )
            for url in job.unsigned_urls
        ]
        return job

    def create(self, payload: dict) -> OpenRouterJob:
        payload = {**payload, "model": payload.get("model") or self.config.model}
        return self.job(
            self.request("POST", f"{self.config.origin}/api/v1/videos", json=payload)
        )

    def status(self, job_id: str, origin: str | None = None) -> OpenRouterJob:
        job = self.job(
            self.request(
                "GET", f"{origin or self.config.origin}/api/v1/videos/{job_id}"
            )
        )
        if job.id != job_id:
            raise VideoGenerationError(502, "OpenRouter returned a different job ID")
        return job

    def completed(self, job_id: str, origin: str | None = None) -> OpenRouterJob:
        job = self.status(job_id, origin)
        if job.status != "completed":
            code = 410 if job.status == "expired" else 409
            raise VideoGenerationError(code, {"status": job.status, "error": job.error})
        if not job.unsigned_urls:
            raise VideoGenerationError(502, "Completed job has no video outputs")
        return job

    def content(self, job: OpenRouterJob, index: int, range_header: str | None = None,
                if_range: str | None = None) -> httpx.Response:
        if index >= len(job.unsigned_urls):
            raise VideoGenerationError(404, "Video output index does not exist")
        headers = {}
        if range_header:
            headers["Range"] = range_header
            if if_range:
                headers["If-Range"] = if_range
        return self.request("GET", job.unsigned_urls[index], stream=True, headers=headers)


def video_chunks(response: httpx.Response) -> Iterator[bytes]:
    try:
        yield from response.iter_bytes(chunk_size=64 * 1024)
    finally:
        response.close()
