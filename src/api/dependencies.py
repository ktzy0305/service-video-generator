from collections.abc import Iterator

import httpx
from fastapi import HTTPException

from config import load_config
from services.video_generation_service import VideoGenerationService


def get_video_generation_service() -> Iterator[VideoGenerationService]:
    try:
        config = load_config()
    except ValueError as exc:
        raise HTTPException(503, "OpenRouter is not configured") from exc
    with httpx.Client(timeout=httpx.Timeout(60, connect=10)) as client:
        yield VideoGenerationService(config=config, client=client)
