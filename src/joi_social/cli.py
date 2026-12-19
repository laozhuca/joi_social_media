"""`joi` command line: generate -> review/approve -> publish."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

from .drafts import DraftStore, new_draft_id
from .models import Draft
from .persona import DEFAULT_PERSONA_PATH, load_persona

CALENDAR_PATH = Path(__file__).resolve().parents[2] / "content" / "calendar.yaml"


def _generate(args, store: DraftStore) -> int:
    from .generator import PostGenerator  # imported lazily so other commands need no Claude credentials

    gen = PostGenerator(load_persona(args.persona), model=args.model)
    if args.calendar:
        items = yaml.safe_load(Path(args.calendar).read_text(encoding="utf-8")) or []
    elif args.theme:
        items = [{"theme": args.theme, "format": args.format, "slides": args.slides}]
    else:
        print("Give --theme or --calendar", file=sys.stderr)
        return 2
    for item in items:
        post = gen.generate(item["theme"], item.get("format", "single_image"), item.get("slides"), args.direction)
        draft = Draft(id=new_draft_id(item["theme"]), theme=item["theme"], post=post)
        path = store.save(draft)
        print(f"✓ {draft.id}  ({post.format}, {len(post.slides)} slide(s))  -> {path}")
    return 0


def _list(args, store: DraftStore) -> int:
    drafts = [d for d in store.all() if not args.status or d.status == args.status]
    if not drafts:
        print("No drafts.")
    for d in drafts:
        print(f"{d.status:<10} {d.id}  [{d.post.format}] {d.post.hook[:60]}")
    return 0


def _show(args, store: DraftStore) -> int:
    d = store.load(args.id)
    print(f"# {d.id}  ({d.status})\nTheme: {d.theme}\n")
    print(d.post.full_caption())
    for i, s in enumerate(d.post.slides, 1):
        url = d.image_urls[i - 1] if i <= len(d.image_urls) else "(no image yet)"
        print(f"\n--- Slide {i} ---\nPrompt: {s.image_prompt}\nAlt: {s.alt_text}\nImage: {url}")
    print(f"\nReviewer note: {d.post.posting_note}")
    return 0


def _approve(args, store: DraftStore) -> int:
    d = store.load(args.id)
    if d.status == "published":
        print("Already published.", file=sys.stderr)
        return 1
    if len(args.image_url) != len(d.post.slides):
        print(f"Need {len(d.post.slides)} --image-url value(s), one per slide; got {len(args.image_url)}", file=sys.stderr)
        return 2
    d.image_urls, d.status = args.image_url, "approved"
    store.save(d)
    print(f"Approved {d.id}. Publish with: joi publish {d.id}")
    return 0


def _publish(args, store: DraftStore) -> int:
    d = store.load(args.id)
    if args.dry_run:
        print(f"[dry run] would publish {d.id} ({d.status}) with {len(d.image_urls)} image(s):\n")
        print(d.post.full_caption())
        return 0
    from .platforms import InstagramPublisher

    result = InstagramPublisher().publish(d)
    d.status, d.published_media_id = "published", result.media_id
    d.published_at = datetime.now(timezone.utc).isoformat()
    store.save(d)
    print(f"Published {d.id} as media {result.media_id} {result.permalink or ''}".rstrip())
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="joi", description="Joi's social media content pipeline (Instagram)")
    p.add_argument("--drafts-dir", help="where drafts are stored (default: content/drafts)")
    sub = p.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate", help="write new post drafts with Claude")
    g.add_argument("--theme", help="what the post is about")
    g.add_argument("--format", choices=["single_image", "carousel"], default="single_image")
    g.add_argument("--slides", type=int, help="carousel slide count (2-10)")
    g.add_argument("--calendar", nargs="?", const=str(CALENDAR_PATH), help="generate every item in a calendar YAML")
    g.add_argument("--direction", help="extra direction for this batch")
    g.add_argument("--persona", default=str(DEFAULT_PERSONA_PATH))
    g.add_argument("--model", help="Claude model (default: claude-opus-5-5 or $JOI_MODEL)")

    ls = sub.add_parser("list", help="list drafts")
    ls.add_argument("--status", choices=["draft", "approved", "published"])

    sh = sub.add_parser("show", help="show a draft in full")
    sh.add_argument("id")

    a = sub.add_parser("approve", help="attach rendered images and approve a draft")
    a.add_argument("id")
    a.add_argument("--image-url", action="append", default=[], help="public JPEG URL; repeat once per slide, in order")

    pub = sub.add_parser("publish", help="publish an approved draft to Instagram")
    pub.add_argument("id")
    pub.add_argument("--dry-run", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    store = DraftStore(args.drafts_dir) if args.drafts_dir else DraftStore()
    handler = {"generate": _generate, "list": _list, "show": _show, "approve": _approve, "publish": _publish}[args.cmd]
    try:
        return handler(args, store)
    except (FileNotFoundError, RuntimeError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
