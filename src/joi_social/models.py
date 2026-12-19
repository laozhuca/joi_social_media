"""Data models for generated posts and on-disk drafts."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

PostFormat = Literal["single_image", "carousel"]
DraftStatus = Literal["draft", "approved", "published"]


class Slide(BaseModel):
    image_prompt: str = Field(description="Prompt for rendering this image of Joi")
    alt_text: str = Field(description="Plain screen-reader description of the image")


class InstagramPost(BaseModel):
    """What Claude returns for one Instagram post."""

    format: PostFormat
    hook: str = Field(description="First line of the caption; must stop the scroll")
    caption: str = Field(description="Full caption body in Joi's voice, without hashtags")
    hashtags: list[str] = Field(description="Hashtags, each starting with #")
    slides: list[Slide] = Field(description="1 slide for single_image, 2-10 for carousel")
    posting_note: str = Field(description="Short note for the human reviewer, e.g. best time or idea for a story")

    def full_caption(self) -> str:
        body = self.caption.strip()
        if not body.startswith(self.hook.strip()):
            body = f"{self.hook.strip()}\n\n{body}"
        tags = " ".join(self.hashtags)
        return f"{body}\n\n{tags}".strip()


class Draft(BaseModel):
    """A post on disk, moving draft -> approved -> published."""

    id: str
    platform: Literal["instagram"] = "instagram"
    theme: str
    status: DraftStatus = "draft"
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    post: InstagramPost
    image_paths: list[str] = Field(default_factory=list, description="Rendered JPEGs, one per slide, relative to the repo")
    seeds: list[int] = Field(default_factory=list, description="Render seed per slide, to reproduce an image")
    image_urls: list[str] = Field(default_factory=list, description="Public URLs, one per slide, added at approval")
    published_media_id: str | None = None
    published_at: str | None = None
