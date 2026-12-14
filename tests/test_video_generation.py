import unittest

import httpx
from fastapi.testclient import TestClient

from api.main import app
from api.dependencies import get_video_generation_service
from services.video_generation_service import VideoGenerationService
from config import Config


ORIGIN = "https://openrouter.ai"
JOB = "job-abc123"


def job(status="pending", **extra):
    return {"id": JOB, "status": status, "polling_url": f"{ORIGIN}/api/v1/videos/{JOB}", **extra}


def reference(kind):
    return {"type": f"{kind}_url", f"{kind}_url": {"url": f"https://example.com/input.{kind}"}}


class VideoApiTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.handler = lambda request: httpx.Response(200, json=job())
        def transport(request):
            self.calls.append(request)
            self.assertEqual(request.headers["Authorization"], "Bearer test-key")
            return self.handler(request)
        self.upstream = httpx.Client(transport=httpx.MockTransport(transport))
        self.service = VideoGenerationService(Config("test-key", "bytedance/seedance-2.5"), self.upstream)
        app.dependency_overrides[get_video_generation_service] = lambda: self.service
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        self.client.close()
        self.upstream.close()

    def test_all_five_generation_modes(self):
        import json
        image = reference("image")
        frame = {**image, "frame_type": "first_frame"}
        for options in [{}, {"frame_images": [frame]}, {"input_references": [reference("audio")]},
                        {"input_references": [image, reference("audio")]},
                        {"input_references": [reference("video")]}]:
            with self.subTest(options=options):
                response = self.client.post("/video-generation/create", json={"prompt": "Animate this", **options})
                self.assertEqual(response.status_code, 202, response.text)
                payload = json.loads(self.calls[-1].content)
                self.assertEqual(payload, {"prompt": "Animate this", "model": "bytedance/seedance-2.5", **options})
                self.assertEqual(str(self.calls[-1].url), f"{ORIGIN}/api/v1/videos")
                self.assertEqual(response.headers["location"], response.json()["polling_url"])
                self.assertIn("/status?origin=", response.json()["polling_url"])

    def test_optional_settings_and_model_override(self):
        body = {"prompt": "Hello", "model": "another/model", "duration": 5, "generate_audio": False,
                "aspect_ratio": "9:16", "resolution": "720p", "seed": 0}
        response = self.client.post("/video-generation/create", json=body)
        self.assertEqual(response.status_code, 202)
        import json
        self.assertEqual(json.loads(self.calls[-1].content), body)

    def test_reject_invalid_inputs_without_submitting(self):
        invalid = [{}, {"prompt": " "}, {"prompt": "a", "duration": 0}, {"prompt": "a", "size": "0x10"},
                   {"prompt": "a", "size": "100x100", "resolution": "720p"},
                   {"prompt": "a", "task": "edit"}, {"prompt": "a", "unknown": True},
                   {"prompt": "a", "input_references": [{"type": "audio_url", "video_url": {"url": "https://example.com/v"}}]},
                   {"prompt": "a", "input_references": [{"type": "audio_url", "audio_url": {"url": "http://example.com/a"}}]},
                   {"prompt": "a", "frame_images": [{**reference("image"), "frame_type": "first_frame"}] * 2}]
        for body in invalid:
            with self.subTest(body=body):
                self.assertEqual(self.client.post("/video-generation/create", json=body).status_code, 422)
        self.assertEqual(self.calls, [])

    def test_statuses_and_progress(self):
        for state in ["pending", "in_progress", "completed", "failed", "cancelled", "expired"]:
            self.handler = lambda request: httpx.Response(200, json=job(state, progress=25, error="reason"))
            response = self.client.get(f"/video-generation/{JOB}/status")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["status"], state)
            self.assertEqual(response.json()["progress"], 25)

    def test_result_states(self):
        for state, expected in [("pending", 409), ("in_progress", 409), ("failed", 409), ("cancelled", 409), ("expired", 410)]:
            self.handler = lambda request: httpx.Response(200, json=job(state, error="reason"))
            response = self.client.get(f"/video-generation/{JOB}/result")
            self.assertEqual(response.status_code, expected)
            self.assertEqual(response.json()["detail"]["error"], "reason")

    def test_completed_result_and_stream_multiple_outputs(self):
        urls = [f"{ORIGIN}/api/v1/videos/{JOB}/content?index={i}" for i in range(2)]
        def handler(request):
            if request.url.path.endswith("/content"):
                self.assertEqual(request.url.params["index"], "1")
                return httpx.Response(200, content=b"video-bytes", headers={"Content-Type": "video/mp4"})
            return httpx.Response(200, json=job("completed", unsigned_urls=urls, usage={"cost": 1}))
        self.handler = handler
        response = self.client.get(f"/video-generation/{JOB}/result")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["content_urls"]), 2)
        content = self.client.get(response.json()["content_urls"][1])
        self.assertEqual(content.status_code, 200)
        self.assertEqual(content.content, b"video-bytes")
        self.assertEqual(content.headers["content-type"], "video/mp4")
        self.assertEqual(content.headers["cache-control"], "no-store")
        self.assertEqual(self.client.get(f"/video-generation/{JOB}/content?index=2").status_code, 404)
        self.assertEqual(self.client.get(f"/video-generation/{JOB}/content?index=-1").status_code, 422)

    def test_regional_polling_url_preserved(self):
        self.handler = lambda request: httpx.Response(200, json=job(polling_url=f"https://eu.openrouter.ai/api/v1/videos/{JOB}"))
        response = self.client.post("/video-generation/create", json={"prompt": "Hello"})
        self.client.get(response.json()["polling_url"])
        self.assertEqual(self.calls[-1].url.host, "eu.openrouter.ai")

    def test_relative_polling_url(self):
        self.handler = lambda request: httpx.Response(200, json=job(polling_url=f"/api/v1/videos/{JOB}"))
        self.assertEqual(self.client.get(f"/video-generation/{JOB}/status").status_code, 200)

    def test_untrusted_urls_and_origins_rejected(self):
        for url in [f"https://evil.example/api/v1/videos/{JOB}", f"{ORIGIN}/api/v1/keys"]:
            self.handler = lambda request: httpx.Response(200, json=job(polling_url=url))
            self.assertEqual(self.client.get(f"/video-generation/{JOB}/status").status_code, 502)
        self.assertEqual(self.client.get(f"/video-generation/{JOB}/status?origin=https://evil.example").status_code, 422)

    def test_invalid_job_response(self):
        for data in [{}, job("unknown"), job(id="other"), job("completed")]:
            self.handler = lambda request: httpx.Response(200, json=data)
            self.assertEqual(self.client.get(f"/video-generation/{JOB}/result").status_code, 502)

    def test_upstream_errors(self):
        for code, expected in [(400, 400), (401, 502), (402, 402), (404, 404), (429, 429), (500, 502), (302, 502)]:
            self.handler = lambda request: httpx.Response(code, json={"error": {"message": "Provider error"}}, headers={"Retry-After": "5"})
            response = self.client.get(f"/video-generation/{JOB}/status")
            self.assertEqual(response.status_code, expected)
            self.assertEqual(response.json()["detail"]["upstream_status"], code)
            self.assertEqual(response.headers["retry-after"], "5")

    def test_malformed_json_and_network_errors(self):
        self.handler = lambda request: httpx.Response(200, text="invalid json")
        self.assertEqual(self.client.get(f"/video-generation/{JOB}/status").status_code, 502)
        for error, expected in [(httpx.ConnectError("offline"), 502), (httpx.ReadTimeout("timeout"), 504)]:
            def handler(request):
                raise error
            self.handler = handler
            self.assertEqual(self.client.get(f"/video-generation/{JOB}/status").status_code, expected)

    def test_video_range_request_preserves_partial_response(self):
        def handler(request):
            if request.url.path.endswith('/content'):
                self.assertEqual(request.headers['Range'], 'bytes=0-1')
                self.assertEqual(request.headers['If-Range'], '"video-v1"')
                self.assertEqual(request.headers['Accept-Encoding'], 'identity')
                return httpx.Response(206, content=b'vi', headers={
                    'Content-Type': 'video/mp4', 'Content-Range': 'bytes 0-1/11',
                    'Accept-Ranges': 'bytes', 'ETag': '"video-v1"',
                })
            self.assertNotIn('Range', request.headers)
            return httpx.Response(200, json=job('completed', unsigned_urls=[f'{ORIGIN}/api/v1/videos/{JOB}/content?index=0']))
        self.handler = handler
        response = self.client.get(f'/video-generation/{JOB}/content', headers={'Range': 'bytes=0-1', 'If-Range': '"video-v1"'})
        self.assertEqual(response.status_code, 206)
        self.assertEqual(response.content, b'vi')
        self.assertEqual(response.headers['Content-Length'], '2')
        self.assertEqual(response.headers['Content-Range'], 'bytes 0-1/11')
        self.assertEqual(response.headers['Accept-Ranges'], 'bytes')
        self.assertEqual(response.headers['ETag'], '"video-v1"')

    def test_video_provider_ignores_range(self):
        def handler(request):
            if request.url.path.endswith('/content'):
                return httpx.Response(200, content=b'whole-video', headers={'Content-Type': 'video/mp4'})
            return httpx.Response(200, json=job('completed', unsigned_urls=[f'{ORIGIN}/api/v1/videos/{JOB}/content?index=0']))
        self.handler = handler
        response = self.client.get(f'/video-generation/{JOB}/content', headers={'Range': 'bytes=0-1'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b'whole-video')
        self.assertEqual(response.headers['Content-Length'], '11')
        self.assertNotIn('Content-Range', response.headers)
        self.assertNotIn('Accept-Ranges', response.headers)

    def test_unsatisfiable_video_range_preserves_total_length(self):
        def handler(request):
            if request.url.path.endswith('/content'):
                return httpx.Response(416, headers={'Content-Range': 'bytes */11'})
            return httpx.Response(200, json=job('completed', unsigned_urls=[f'{ORIGIN}/api/v1/videos/{JOB}/content?index=0']))
        self.handler = handler
        response = self.client.get(f'/video-generation/{JOB}/content', headers={'Range': 'bytes=100-'})
        self.assertEqual(response.status_code, 416)
        self.assertEqual(response.headers['Content-Range'], 'bytes */11')

    def test_missing_configuration(self):
        import os
        from unittest.mock import patch
        app.dependency_overrides.clear()
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": ""}):
            self.assertEqual(self.client.get(f"/video-generation/{JOB}/status").status_code, 503)


if __name__ == "__main__":
    unittest.main()
