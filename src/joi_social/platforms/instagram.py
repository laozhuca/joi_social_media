"""Publish to Instagram through the Instagram Graph API (content publishing).

Flow: create a media container per image (plus a CAROUSEL parent for carousels),
wait until the container status is FINISHED, then call media_publish.
Images must be at public URLs (JPEG); Instagram fetches them itself.
"""

from __future__ import annotations

import os
import time

import requests

from ..models import Draft
from .base import Publisher, PublishResult


class InstagramError(RuntimeError):
    pass


class InstagramPublisher(Publisher):
    platform = "instagram"

    def __init__(self, user_id: str | None = None, access_token: str | None = None,
                 base_url: str | None = None, version: str | None = None,
                 session: requests.Session | None = None, poll_interval: float = 3.0, poll_timeout: float = 120.0):
        self.user_id = user_id or os.environ.get("IG_USER_ID", "")
        self.token = access_token or os.environ.get("IG_ACCESS_TOKEN", "")
        if not self.user_id or not self.token:
            raise InstagramError("Set IG_USER_ID and IG_ACCESS_TOKEN (see .env.example)")
        base = base_url or os.environ.get("IG_GRAPH_BASE_URL", "https://graph.facebook.com")
        self.api = f"{base.rstrip('/')}/{version or os.environ.get('IG_GRAPH_VERSION', 'v23.0')}"
        self.http = session or requests.Session()
        self.poll_interval = poll_interval
        self.poll_timeout = poll_timeout

    def _call(self, method: str, path: str, **params) -> dict:
        params["access_token"] = self.token
        resp = self.http.request(method, f"{self.api}/{path}", params=params if method == "GET" else None,
                                 data=params if method != "GET" else None, timeout=60)
        body = resp.json() if resp.content else {}
        if resp.status_code >= 400 or "error" in body:
            msg = body.get("error", {}).get("message", resp.text)
            raise InstagramError(f"Instagram API {method} {path} failed ({resp.status_code}): {msg}")
        return body

    def _container(self, **params) -> str:
        return self._call("POST", f"{self.user_id}/media", **params)["id"]

    def _wait(self, container_id: str) -> None:
        deadline = time.monotonic() + self.poll_timeout
        while True:
            status = self._call("GET", container_id, fields="status_code").get("status_code")
            if status in ("FINISHED", "PUBLISHED"):
                return
            if status in ("ERROR", "EXPIRED"):
                raise InstagramError(f"Media container {container_id} ended with status {status}")
            if time.monotonic() > deadline:
                raise InstagramError(f"Timed out waiting for media container {container_id}")
            time.sleep(self.poll_interval)

    def publish(self, draft: Draft) -> PublishResult:
        post, urls = draft.post, draft.image_urls
        if draft.status != "approved":
            raise InstagramError(f"Draft {draft.id} is '{draft.status}'; approve it first")
        if len(urls) != len(post.slides):
            raise InstagramError(f"Draft has {len(post.slides)} slides but {len(urls)} image URLs")
        caption = post.full_caption()

        if post.format == "single_image":
            creation_id = self._container(image_url=urls[0], caption=caption, alt_text=post.slides[0].alt_text)
        else:
            children = []
            for url, slide in zip(urls, post.slides):
                child = self._container(image_url=url, is_carousel_item="true", alt_text=slide.alt_text)
                self._wait(child)
                children.append(child)
            creation_id = self._container(media_type="CAROUSEL", children=",".join(children), caption=caption)
        self._wait(creation_id)

        media_id = self._call("POST", f"{self.user_id}/media_publish", creation_id=creation_id)["id"]
        permalink = None
        try:
            permalink = self._call("GET", media_id, fields="permalink").get("permalink")
        except InstagramError:
            pass  # the post is live; the permalink is a nice-to-have
        return PublishResult(media_id=media_id, permalink=permalink)
