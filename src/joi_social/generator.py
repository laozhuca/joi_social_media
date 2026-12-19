"""Write Instagram posts in Joi's voice with Claude."""

from __future__ import annotations

import os
from typing import Any

import anthropic

from .models import InstagramPost, PostFormat
from .persona import build_system_prompt

DEFAULT_MODEL = "claude-opus-5-5"


class GenerationError(RuntimeError):
    pass


class PostGenerator:
    def __init__(self, persona: dict[str, Any], client: Any | None = None, model: str | None = None):
        self.persona = persona
        self.client = client or anthropic.Anthropic()
        self.model = model or os.environ.get("JOI_MODEL", DEFAULT_MODEL)
        self.system = build_system_prompt(persona, "instagram")

    def generate(self, theme: str, fmt: PostFormat = "single_image", slides: int | None = None,
                 extra: str | None = None) -> InstagramPost:
        n = 1 if fmt == "single_image" else max(2, min(slides or 3, 10))
        request = (
            f"Write one Instagram {fmt.replace('_', ' ')} post.\n"
            f"Theme: {theme}\n"
            f"Number of slides: exactly {n}.\n"
            "Keep the caption under 2,000 characters. Make the hook specific to this theme."
        )
        if extra:
            request += f"\nExtra direction from the team: {extra}"

        response = self.client.beta.messages.parse(
            model=self.model,
            max_tokens=16000,
            system=self.system,
            messages=[{"role": "user", "content": request}],
            output_format=InstagramPost,
            output_config={"effort": "medium"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if response.stop_reason == "refusal":
            raise GenerationError(f"Claude declined this theme: {theme!r}")
        if response.stop_reason == "max_tokens":
            raise GenerationError("Response was cut off; try a simpler theme")

        post = response.parsed_output
        if post is None:
            raise GenerationError("Claude returned no parsable post")
        return self._enforce(post, fmt, n)

    def _enforce(self, post: InstagramPost, fmt: PostFormat, n: int) -> InstagramPost:
        """Apply the persona's hashtag rules and Instagram's hard limits."""
        cfg = self.persona.get("hashtags", {})
        tags: list[str] = []
        for tag in [*cfg.get("always", []), *post.hashtags]:
            tag = "#" + tag.lstrip("#").replace(" ", "")
            if tag.lower() not in {t.lower() for t in tags}:
                tags.append(tag)
        post.hashtags = tags[: min(cfg.get("max_total", 12), 30)]  # Instagram allows at most 30
        post.format = fmt
        if len(post.slides) != n:
            raise GenerationError(f"Expected {n} slides, got {len(post.slides)}")
        if len(post.full_caption()) > 2200:  # Instagram caption limit
            raise GenerationError("Caption is over Instagram's 2,200-character limit")
        return post
