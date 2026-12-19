"""Render Joi's images with ComfyUI through its HTTP API: a local/self-hosted server or Comfy Cloud.

Comfy Cloud (COMFYUI_URL=https://cloud.comfy.org) uses the same API under /api, an API key in
the X-API-Key header (COMFYUI_API_KEY), and only the models in its library or your account.

A workflow is a ComfyUI graph exported in API format ("Save (API)" in the ComfyUI menu).
Any input whose whole value is one of these placeholders is filled in per image:

    {{prompt}} {{negative}} {{seed}} {{width}} {{height}} {{steps}} {{reference_image}}

{{prompt}} is the persona's render prefix + Joi's fixed character tags + the slide's prompt,
so every image shows the same Joi. Models, LoRAs and sampler settings live in the workflow.

{{reference_image}} is optional: if your workflow uses it (e.g. an IPAdapter or
image-to-image graph that keeps Joi's face consistent), the reference picture set in
JOI_REFERENCE_IMAGE is uploaded to ComfyUI first and its name is substituted.
"""

from __future__ import annotations

import copy
import io
import json
import os
import random
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import requests
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_WORKFLOW = REPO_ROOT / "workflows" / "joi_ponyxl_api.json"
DEFAULT_NEGATIVE = (
    "lowres, blurry, deformed, extra fingers, bad hands, bad anatomy, watermark, text, logo, "
    "signature, jpeg artifacts, duplicate, cropped face"
)
# Instagram's portrait feed size (4:5) is 1080x1350; SDXL renders near 1 megapixel and is upscaled.
INSTAGRAM_SIZE = (1080, 1350)


class ComfyUIError(RuntimeError):
    pass


@dataclass
class RenderSettings:
    url: str = field(default_factory=lambda: os.environ.get("COMFYUI_URL", "http://127.0.0.1:8188"))
    workflow: Path = field(default_factory=lambda: Path(os.environ.get("COMFYUI_WORKFLOW", DEFAULT_WORKFLOW)))
    reference_image: str | None = field(default_factory=lambda: os.environ.get("JOI_REFERENCE_IMAGE") or None)
    api_key: str | None = field(default_factory=lambda: os.environ.get("COMFYUI_API_KEY") or None)
    prefix: str = ""
    character: str = ""
    width: int = 896
    height: int = 1120
    steps: int = 30
    negative: str = DEFAULT_NEGATIVE
    timeout: float = 600.0
    poll_interval: float = 2.0

    @classmethod
    def from_persona(cls, persona: dict[str, Any], **overrides: Any) -> "RenderSettings":
        cfg = persona.get("render", {}) or {}
        known = {"prefix", "character", "negative", "width", "height", "steps"}
        return cls(**{k: v for k, v in cfg.items() if k in known}, **overrides)

    def compose_prompt(self, slide_prompt: str) -> str:
        parts = [p.strip().strip(",") for p in (self.prefix, self.character, slide_prompt) if p and p.strip()]
        return ", ".join(parts)


def fill_placeholders(node: Any, values: dict[str, Any]) -> Any:
    """Return a copy of a workflow with every "{{name}}" string swapped for values[name]."""
    if isinstance(node, dict):
        return {k: fill_placeholders(v, values) for k, v in node.items()}
    if isinstance(node, list):
        return [fill_placeholders(v, values) for v in node]
    if isinstance(node, str) and node.startswith("{{") and node.endswith("}}"):
        key = node[2:-2].strip()
        if key not in values or values[key] is None:
            raise ComfyUIError(f"Workflow uses {node} but no value was given for it")
        return values[key]
    return node


class ComfyUIRenderer:
    def __init__(self, settings: RenderSettings | None = None, session: requests.Session | None = None):
        self.s = settings or RenderSettings()
        self.base = self.s.url.rstrip("/")
        self.cloud = "cloud.comfy.org" in self.base
        self.api = f"{self.base}/api" if self.cloud else self.base
        self.http = session or requests.Session()
        self.headers = {"X-API-Key": self.s.api_key} if self.s.api_key else {}
        self.client_id = uuid.uuid4().hex
        try:
            self.workflow = json.loads(Path(self.s.workflow).read_text(encoding="utf-8"))
        except FileNotFoundError as e:
            raise ComfyUIError(f"Workflow file not found: {self.s.workflow}") from e
        self._reference_name: str | None = None

    # -- HTTP helpers -------------------------------------------------------
    def _check(self, resp: requests.Response, what: str) -> requests.Response:
        if resp.status_code >= 400:
            raise ComfyUIError(f"ComfyUI {what} failed ({resp.status_code}): {resp.text[:500]}")
        return resp

    def _get(self, path: str, **params) -> requests.Response:
        try:
            resp = self.http.get(f"{self.api}{path}", params=params, headers=self.headers, timeout=60,
                                 allow_redirects=False)
            if resp.status_code in (301, 302, 303, 307, 308) and resp.headers.get("Location"):
                # Comfy Cloud redirects downloads to a signed storage URL: fetch it without our API key.
                resp = self.http.get(resp.headers["Location"], timeout=120)
            return self._check(resp, f"GET {path}")
        except requests.ConnectionError as e:
            raise ComfyUIError(f"Cannot reach ComfyUI at {self.base}. Is it running? ({e})") from e

    def _uses(self, placeholder: str) -> bool:
        return f'"{{{{{placeholder}}}}}"' in json.dumps(self.workflow)

    def _upload_reference(self) -> str:
        if self._reference_name:
            return self._reference_name
        if not self.s.reference_image:
            raise ComfyUIError("This workflow needs {{reference_image}}: set JOI_REFERENCE_IMAGE to a picture of Joi")
        path = Path(self.s.reference_image)
        with open(path, "rb") as f:
            resp = self.http.post(f"{self.api}/upload/image", files={"image": (path.name, f, "image/png")},
                                  data={"overwrite": "true"}, headers=self.headers, timeout=120)
        body = self._check(resp, "upload").json()
        self._reference_name = f"{body['subfolder']}/{body['name']}" if body.get("subfolder") else body["name"]
        return self._reference_name

    # -- rendering ----------------------------------------------------------
    def build_workflow(self, prompt: str, seed: int) -> dict:
        values = {
            "prompt": self.s.compose_prompt(prompt), "negative": self.s.negative, "seed": seed,
            "width": self.s.width, "height": self.s.height, "steps": self.s.steps,
            "reference_image": self._upload_reference() if self._uses("reference_image") else None,
        }
        return fill_placeholders(copy.deepcopy(self.workflow), values)

    def queue(self, workflow: dict) -> str:
        try:
            resp = self.http.post(f"{self.api}/prompt", json={"prompt": workflow, "client_id": self.client_id},
                                  headers=self.headers, timeout=60)
        except requests.ConnectionError as e:
            raise ComfyUIError(f"Cannot reach ComfyUI at {self.base}. Is it running? ({e})") from e
        if resp.status_code == 402:
            raise ComfyUIError("Comfy Cloud says the account is out of credits (HTTP 402)")
        body = self._check(resp, "queue").json()
        if body.get("node_errors"):
            raise ComfyUIError(f"ComfyUI rejected the workflow: {body['node_errors']}")
        return body["prompt_id"]

    @staticmethod
    def _images(outputs: dict) -> list[dict]:
        return [img for out in (outputs or {}).values() for img in out.get("images", [])
                if img.get("type") == "output"]

    def wait(self, prompt_id: str) -> list[dict]:
        """Wait for a queued prompt and return its output image records."""
        deadline = time.monotonic() + self.s.timeout
        while self.cloud and time.monotonic() < deadline:
            job = self._get(f"/jobs/{prompt_id}").json()
            status = job.get("status")
            if status == "completed":
                images = self._images(job.get("outputs"))
                if not images:
                    raise ComfyUIError(f"Job {prompt_id} finished without saving an image (needs a SaveImage node)")
                return images
            if status in ("failed", "error", "cancelled"):
                err = job.get("execution_error") or job.get("error_message") or status
                raise ComfyUIError(f"Comfy Cloud job {prompt_id} {status}: {err}")
            time.sleep(self.s.poll_interval)
        while not self.cloud and time.monotonic() < deadline:
            entry = self._get(f"/history/{prompt_id}").json().get(prompt_id)
            if entry:
                status = entry.get("status", {})
                if status.get("status_str") == "error":
                    raise ComfyUIError(f"ComfyUI failed on prompt {prompt_id}: {status.get('messages')}")
                images = self._images(entry.get("outputs"))
                if images:
                    return images
                if status.get("completed"):
                    raise ComfyUIError(f"Prompt {prompt_id} finished without saving an image (needs a SaveImage node)")
            time.sleep(self.s.poll_interval)
        raise ComfyUIError(f"Timed out after {self.s.timeout:.0f}s waiting for ComfyUI prompt {prompt_id}")

    def download(self, image: dict) -> Image.Image:
        resp = self._get("/view", filename=image["filename"], subfolder=image.get("subfolder", ""),
                         type=image.get("type", "output"))
        return Image.open(io.BytesIO(resp.content))

    def render(self, prompt: str, out_path: str | Path, seed: int | None = None) -> tuple[Path, int]:
        """Render one image and save it as an Instagram-ready 1080x1350 JPEG. Returns (path, seed)."""
        seed = seed if seed is not None else random.randint(0, 2**32 - 1)
        prompt_id = self.queue(self.build_workflow(prompt, seed))
        image = self.download(self.wait(prompt_id)[0])
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        to_instagram_jpeg(image).save(out, "JPEG", quality=92, optimize=True)
        return out, seed


def to_instagram_jpeg(image: Image.Image, size: tuple[int, int] = INSTAGRAM_SIZE) -> Image.Image:
    """Center-crop to the target aspect ratio, resize, and flatten to RGB."""
    w, h = image.size
    target = size[0] / size[1]
    if w / h > target:
        new_w = round(h * target)
        image = image.crop(((w - new_w) // 2, 0, (w - new_w) // 2 + new_w, h))
    elif w / h < target:
        new_h = round(w / target)
        image = image.crop((0, (h - new_h) // 2, w, (h - new_h) // 2 + new_h))
    return image.convert("RGB").resize(size, Image.LANCZOS)
