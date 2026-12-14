# TikTok video generation API

A FastAPI wrapper around OpenRouter's asynchronous video API. OpenRouter queues and executes generation, so this service needs no worker, broker, or background polling loop. Jobs live in OpenRouter and remain accessible across API restarts using their ID and regional origin.

## Application structure

The layout follows `~/Playground/no-ai-fastapi-backend`:

```text
src/
├── api/
│   ├── main.py                       # App setup and service error responses
│   ├── dependencies.py               # Configuration and HTTP client injection
│   ├── schemas/video_generation.py    # Request validation and response schemas
│   └── video_generation/router.py     # HTTP endpoints and frontend URLs
├── config/
│   ├── __init__.py                    # OpenRouter settings
│   └── helpers.py                     # Environment validation
├── domain/
│   ├── video_generation.py            # Upstream job model and statuses
│   └── exceptions.py                  # Service errors
└── services/
    └── video_generation_service.py    # OpenRouter requests and job operations
```

Routers use the service through `api/dependencies.py`. The service has no FastAPI or API-schema imports; the API serializes validated inputs and translates service errors into HTTP responses. Database, repository, cache, and worker layers are unnecessary for the current wrapper.

## Run

```sh
uv sync
cp .env.example .env
# Set OPENROUTER_API_KEY in .env
uv run uvicorn api.main:app --app-dir src --env-file .env --reload
```

Interactive API documentation: http://localhost:8000/docs.

The default model is `bytedance/seedance-2.5`. Override it with `OPENROUTER_MODEL` or the request's `model`. `OPENROUTER_API_ORIGIN` optionally selects global, EU, or US routing. Availability and accepted settings depend on the selected model/provider.

## Endpoints

| Endpoint | Behavior |
| --- | --- |
| `POST /video-generation/create` | Validate inputs, submit once, return `202` with job ID and local polling/result URLs. |
| `GET /video-generation/{job_id}/status` | Fetch current status, progress, errors, usage, and available outputs. |
| `GET /video-generation/{job_id}/result` | Return completed job metadata and frontend-ready `content_urls`. |
| `GET /video-generation/{job_id}/content?index=0` | Stream the selected completed video through this API. |

Follow the returned URLs: they retain the job's regional origin. If constructing a URL yourself, append `origin=https://eu.openrouter.ai` (or the correct global/US origin) for a job in that region. Only OpenRouter origins are accepted. No arbitrary polling URL is accepted from a caller.

Poll `polling_url` every 5–30 seconds. Stop on `completed`, `failed`, `cancelled`, or `expired`. On completion fetch `result_url`, then use an entry from `content_urls` in a video player or download request. These URLs stream through this service; the OpenRouter key stays on the server. `unsigned_urls` are upstream URLs that still require OpenRouter authentication. Optional upstream `urls` are signed links that expire; treat them as secrets.

The result/content endpoints return `409` while a job is pending/in progress or if it failed/was cancelled, with the status/error in `detail`. Expired jobs return `410`. Unknown jobs and missing output indexes return `404`. Provider input, credit, and rate-limit errors retain their applicable HTTP status; connection errors and malformed upstream responses return `502`, timeouts `504`, missing configuration `503`.

This service has no end-user authentication or job ownership database. Run it behind your trusted application's authentication layer before exposing it publicly. The content proxy forwards browser Range/If-Range requests and preserves partial-response status and media headers when OpenRouter supports them. Some providers ignore ranges and omit file length; the React player buffers a complete file as a fallback for those streams. Persistent local video storage is not implemented. Download outputs before OpenRouter/provider retention expires. A submission timeout can occur after OpenRouter accepts a job; do not automatically retry paid submissions.

## All five input types

Send JSON to the same create endpoint. Media must already be hosted at provider-accessible HTTPS URLs; file uploads and base64 input are not implemented. Every request includes a prompt. Replace the example media URLs with real assets.

Prompt to video:

```json
{
  "prompt": "A serene mountain landscape at sunset with clouds drifting by",
  "duration": 5,
  "aspect_ratio": "9:16",
  "resolution": "720p"
}
```

Image to video, anchored to the first frame:

```json
{
  "prompt": "Bring this photo to life with a slow cinematic push-in",
  "frame_images": [
    {"type": "image_url", "image_url": {"url": "https://example.com/photo.png"}, "frame_type": "first_frame"}
  ]
}
```

A second frame can use `frame_type: "last_frame"`. Each frame type can appear only once.

Audio to video:

```json
{
  "prompt": "A barista speaks to the camera, lip-synced to the reference voiceover",
  "input_references": [
    {"type": "audio_url", "audio_url": {"url": "https://example.com/voiceover.mp3"}}
  ],
  "generate_audio": true
}
```

Image and audio to video (both assets as references):

```json
{
  "prompt": "Animate this storefront as a short ad with the reference voiceover as narration",
  "input_references": [
    {"type": "image_url", "image_url": {"url": "https://example.com/storefront.png"}},
    {"type": "audio_url", "audio_url": {"url": "https://example.com/voiceover.mp3"}}
  ],
  "generate_audio": true
}
```

Video to video:

```json
{
  "prompt": "Turn this scene into a snowy winter night, preserving the original camera movement",
  "input_references": [
    {"type": "video_url", "video_url": {"url": "https://example.com/source.mp4"}}
  ]
}
```

Video references guide generation using the selected provider's default behavior. Explicit `task: "edit"` or `"extend"` is also accepted by this wrapper, but requires a video reference and a model/provider advertising that task. Model-specific duration, resolution, reference count, and modality limits are enforced by OpenRouter. `generate_audio: true` requests an output audio track; audio input itself goes in `input_references`.

Other supported settings: `seed`, `generate_audio`, and exact pixel `size` such as `"720x1280"`. Use either `size` or `resolution`/`aspect_ratio`. Unspecified settings use provider defaults. The API accepts JSON, not multipart form data.

Example submission:

```sh
curl -X POST http://localhost:8000/video-generation/create \
  -H 'Content-Type: application/json' \
  -d '{"prompt":"A serene mountain landscape at sunset","duration":5}'
```

## Tests

```sh
PYTHONPATH=src uv run python -m unittest discover -s tests -v
```

Tests mock OpenRouter, cover all five modes, regional polling, completed downloads, validation, terminal states, and upstream failures. They make no paid generation requests.

References: [Seedance 2.5](https://openrouter.ai/bytedance/seedance-2.5), [video API guide](https://openrouter.ai/docs/guides/overview/multimodal/video-generation), [status schema](https://openrouter.ai/docs/api/api-reference/video-generation/poll-video-generation-status).
