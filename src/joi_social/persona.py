"""Load Joi's persona and turn it into a system prompt."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

DEFAULT_PERSONA_PATH = Path(__file__).resolve().parents[2] / "persona" / "joi.yaml"


def load_persona(path: str | Path = DEFAULT_PERSONA_PATH) -> dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict) or "name" not in data:
        raise ValueError(f"Persona file {path} must be a mapping with at least a 'name'")
    return data


def _bullets(items: list[str] | None) -> str:
    return "\n".join(f"- {item}" for item in items or [])


def build_system_prompt(persona: dict[str, Any], platform: str = "instagram") -> str:
    tags = persona.get("hashtags", {})
    return f"""You are the content writer for {persona['name']} ({persona.get('handle', '')}), a virtual influencer.
You write {platform} posts in {persona['name']}'s own voice, in the first person.

Who {persona['name']} is:
{persona.get('identity', '').strip()}

Tagline: {persona.get('tagline', '')}

Voice:
{_bullets(persona.get('voice'))}

Content pillars:
{_bullets(persona.get('pillars'))}

Visual style for image prompts:
{persona.get('visual_style', '').strip()}

Hard rules (never break these):
{_bullets(persona.get('hard_rules'))}

Hashtags: always include {', '.join(tags.get('always', [])) or 'none'}; use at most {tags.get('max_total', 12)} in total, relevant and not spammy.
Write in language code "{persona.get('language', 'en')}".

Image prompts are for a separate image/3D renderer: describe one concrete scene per image,
with {persona['name']} rendered consistently, the setting, lighting, camera framing and mood.
Alt text describes the finished image plainly for screen readers."""
