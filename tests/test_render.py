import io
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from PIL import Image

import joi_social.cli as cli
from joi_social.drafts import DraftStore
from joi_social.models import Draft, InstagramPost, Slide
from joi_social.persona import build_system_prompt, load_persona
from joi_social.render import ComfyUIError, ComfyUIRenderer, RenderSettings
from joi_social.render.comfyui import DEFAULT_WORKFLOW, fill_placeholders, to_instagram_jpeg


class FakeComfy(BaseHTTPRequestHandler):
    """Just enough of ComfyUI's HTTP API: /prompt, /history/<id>, /view."""

    queued: list = []
    polls = 0

    def log_message(self, *a):
        pass

    def _json(self, body, code=200):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeComfy.queued.append(body["prompt"])
        self._json({"prompt_id": f"p{len(FakeComfy.queued)}", "number": 1, "node_errors": {}})

    def do_GET(self):
        url = urlparse(self.path)
        if url.path.startswith("/history/"):
            pid = url.path.rsplit("/", 1)[-1]
            FakeComfy.polls += 1
            if FakeComfy.polls % 2:  # first poll: still running
                return self._json({})
            return self._json({pid: {"status": {"status_str": "success", "completed": True},
                                     "outputs": {"9": {"images": [{"filename": "joi_00001_.png", "subfolder": "", "type": "output"}]}}}})
        if url.path == "/view":
            assert parse_qs(url.query)["filename"] == ["joi_00001_.png"]
            buf = io.BytesIO()
            Image.new("RGBA", (896, 1120), (200, 100, 50, 255)).save(buf, "PNG")
            data = buf.getvalue()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        self._json({"error": "not found"}, 404)


@pytest.fixture
def comfy():
    FakeComfy.queued, FakeComfy.polls = [], 0
    server = HTTPServer(("127.0.0.1", 0), FakeComfy)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def settings(url):
    return RenderSettings.from_persona(load_persona(), url=url, poll_interval=0)


def test_default_workflow_matches_the_reference_graph():
    wf = json.loads(Path(DEFAULT_WORKFLOW).read_text())
    assert wf["1"]["inputs"]["ckpt_name"] == "duchaitenPonyXLNo_v52.safetensors"
    assert [wf[n]["inputs"]["lora_name"] for n in ("10", "11", "12")] == [
        "g4n1m3XLP.safetensors", "comicbookpage style.safetensors", "add-detail-xl.safetensors"]
    ks = wf["5"]["inputs"]
    assert (ks["cfg"], ks["sampler_name"], ks["scheduler"]) == (5, "dpmpp_2m", "normal")
    assert wf["3"]["inputs"]["clip"] == ["12", 1] and wf["4"]["inputs"]["clip"] == ["12", 1]


def test_fill_placeholders_types_and_missing():
    out = fill_placeholders({"a": "{{seed}}", "b": ["{{prompt}}", 1], "c": "not {{x}} here"}, {"seed": 7, "prompt": "hi"})
    assert out == {"a": 7, "b": ["hi", 1], "c": "not {{x}} here"}
    with pytest.raises(ComfyUIError):
        fill_placeholders({"a": "{{reference_image}}"}, {"reference_image": None})


def test_prompt_composition_keeps_joi_consistent_and_safe():
    s = RenderSettings.from_persona(load_persona())
    prompt = s.compose_prompt("barista apron, coffee shop, morning light")
    assert prompt.startswith("score_9") and "rating_safe" in prompt and "white hair" in prompt
    assert prompt.endswith("barista apron, coffee shop, morning light")
    assert "nsfw" in s.negative and "child" in s.negative and (s.width, s.height) == (896, 1120)
    assert "booru-style tags" in build_system_prompt(load_persona())
    assert "rain" in s.negative and "turn such a theme into a sunny version" in build_system_prompt(load_persona())


def test_render_end_to_end_against_fake_comfyui(comfy, tmp_path):
    path, seed = ComfyUIRenderer(settings(comfy)).render("reading in a cafe", tmp_path / "x.jpg", seed=42)
    sent = FakeComfy.queued[0]
    assert sent["5"]["inputs"]["seed"] == 42 and sent["6"]["inputs"]["width"] == 896
    assert "reading in a cafe" in sent["3"]["inputs"]["text"] and sent["4"]["inputs"]["text"].startswith("score_6")
    img = Image.open(path)
    assert (img.format, img.size, img.mode, seed) == ("JPEG", (1080, 1350), "RGB", 42)


def test_unreachable_comfyui_gives_clear_error(tmp_path):
    with pytest.raises(ComfyUIError, match="Cannot reach ComfyUI"):
        ComfyUIRenderer(settings("http://127.0.0.1:9")).render("x", tmp_path / "x.jpg")


def test_reference_image_workflow_requires_setting(tmp_path):
    wf = tmp_path / "wf.json"
    wf.write_text(json.dumps({"1": {"class_type": "LoadImage", "inputs": {"image": "{{reference_image}}"}}}))
    r = ComfyUIRenderer(RenderSettings(url="http://127.0.0.1:9", workflow=wf, reference_image=None))
    with pytest.raises(ComfyUIError, match="JOI_REFERENCE_IMAGE"):
        r.build_workflow("x", 1)


def test_to_instagram_jpeg_crops_to_4x5():
    assert to_instagram_jpeg(Image.new("RGB", (800, 1400))).size == (1080, 1350)
    assert to_instagram_jpeg(Image.new("RGB", (1024, 1024))).size == (1080, 1350)


def test_cli_render_then_approve_with_base_url(comfy, tmp_path, monkeypatch):
    monkeypatch.setenv("COMFYUI_URL", comfy)
    monkeypatch.setenv("IMAGE_BASE_URL", "https://cdn.example.com/joi/")
    monkeypatch.setattr(cli, "IMAGES_DIR", tmp_path / "images")
    monkeypatch.setattr("joi_social.render.comfyui.time.sleep", lambda s: None)
    post = InstagramPost(format="carousel", hook="h", caption="c", hashtags=["#a"], posting_note="n",
                         slides=[Slide(image_prompt="p1", alt_text="a1"), Slide(image_prompt="p2", alt_text="a2")])
    store = DraftStore(tmp_path / "drafts")
    store.save(Draft(id="d1", theme="t", post=post))
    base = ["--drafts-dir", str(tmp_path / "drafts")]
    assert cli.main(base + ["render", "d1"]) == 0
    d = store.load("d1")
    assert len(d.image_paths) == 2 and all(Path(p).exists() for p in d.image_paths) and len(d.seeds) == 2
    assert cli.main(base + ["approve", "d1"]) == 0
    assert store.load("d1").image_urls == ["https://cdn.example.com/joi/d1/slide-1.jpg", "https://cdn.example.com/joi/d1/slide-2.jpg"]
    # re-rendering one slide resets the approval
    assert cli.main(base + ["render", "d1", "--slide", "2", "--seed", "5"]) == 0
    d = store.load("d1")
    assert d.status == "draft" and d.seeds[1] == 5 and d.image_urls == []


class FakeCloud(BaseHTTPRequestHandler):
    """Comfy Cloud flavor: /api prefix, /api/jobs/<id>, /api/view redirecting to signed storage."""

    seen: list = []

    def log_message(self, *a):
        pass

    def _send(self, code, body=b"", headers=()):
        self.send_response(code)
        for k, v in headers:
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        FakeCloud.seen.append((self.path, self.headers.get("X-API-Key")))
        self.rfile.read(int(self.headers["Content-Length"]))
        self._send(200, json.dumps({"prompt_id": "job1", "node_errors": {}}).encode())

    def do_GET(self):
        FakeCloud.seen.append((self.path, self.headers.get("X-API-Key")))
        if self.path.startswith("/api/jobs/job1"):
            body = {"id": "job1", "status": "completed", "outputs": {"9": {"images": [
                {"filename": "abc.png", "subfolder": "", "type": "output"}]}}}
            return self._send(200, json.dumps(body).encode())
        if self.path.startswith("/api/view"):
            return self._send(302, headers=[("Location", f"http://127.0.0.1:{self.server.server_port}/signed/abc.png")])
        if self.path.startswith("/signed/"):
            buf = io.BytesIO()
            Image.new("RGB", (896, 1120)).save(buf, "PNG")
            return self._send(200, buf.getvalue())
        self._send(404)


def test_comfy_cloud_flow_keeps_key_off_storage_redirect(tmp_path, monkeypatch):
    FakeCloud.seen = []
    server = HTTPServer(("127.0.0.1", 0), FakeCloud)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        r = ComfyUIRenderer(settings(f"http://127.0.0.1:{server.server_port}"))
        r.cloud, r.api = True, f"{r.base}/api"  # what https://cloud.comfy.org selects automatically
        r.headers = {"X-API-Key": "secret"}
        path, _ = r.render("x", tmp_path / "c.jpg", seed=1)
    finally:
        server.shutdown()
    assert Image.open(path).size == (1080, 1350)
    keys = dict((p.split("?")[0], k) for p, k in FakeCloud.seen)
    assert keys["/api/prompt"] == keys["/api/jobs/job1"] == keys["/api/view"] == "secret"
    assert keys["/signed/abc.png"] is None


def test_cloud_url_selects_api_prefix():
    r = ComfyUIRenderer(RenderSettings(url="https://cloud.comfy.org", api_key="k"))
    assert r.cloud and r.api == "https://cloud.comfy.org/api" and r.headers == {"X-API-Key": "k"}
