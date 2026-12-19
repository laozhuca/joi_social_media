"""Store drafts as JSON files under content/drafts/."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

from .models import Draft

DEFAULT_DRAFTS_DIR = Path(__file__).resolve().parents[2] / "content" / "drafts"


def slugify(text: str, max_len: int = 40) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:max_len].rstrip("-") or "post"


def new_draft_id(theme: str) -> str:
    return f"{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}-{slugify(theme)}"


class DraftStore:
    def __init__(self, directory: str | Path = DEFAULT_DRAFTS_DIR):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)

    def path(self, draft_id: str) -> Path:
        return self.dir / f"{draft_id}.json"

    def save(self, draft: Draft) -> Path:
        p = self.path(draft.id)
        p.write_text(draft.model_dump_json(indent=2) + "\n", encoding="utf-8")
        return p

    def load(self, draft_id: str) -> Draft:
        p = self.path(draft_id)
        if not p.exists():
            raise FileNotFoundError(f"No draft named {draft_id} in {self.dir}")
        return Draft.model_validate_json(p.read_text(encoding="utf-8"))

    def all(self) -> list[Draft]:
        return [Draft.model_validate_json(p.read_text(encoding="utf-8")) for p in sorted(self.dir.glob("*.json"))]
