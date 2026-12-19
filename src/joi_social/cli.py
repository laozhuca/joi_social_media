"""`joi` command line: generate -> review/approve -> publish."""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

from .drafts import DraftStore, new_draft_id
from .models import Draft
from .persona import DEFAULT_PERSONA_PATH, load_persona

REPO_ROOT = Path(__file__).resolve().parents[2]
CALENDAR_PATH = REPO_ROOT / "content" / "calendar.yaml"
IMAGES_DIR = REPO_ROOT / "content" / "images"


def _render_draft(draft: Draft, persona_path: str, slides: list[int] | None = None, seed: int | None = None) -> None:
    """Render a draft's slides with ComfyUI (all, or the 1-based numbers given) and record them on the draft."""
    from .render import ComfyUIRenderer, RenderSettings

    renderer = ComfyUIRenderer(RenderSettings.from_persona(load_persona(persona_path)))
    n = len(draft.post.slides)
    paths = (draft.image_paths + [""] * n)[:n]
    seeds = (draft.seeds + [0] * n)[:n]
    for i in slides or range(1, n + 1):
        if not 1 <= i <= n:
            raise ValueError(f"Draft has slides 1-{n}; there is no slide {i}")
        out = IMAGES_DIR / draft.id / f"slide-{i}.jpg"
        print(f"  rendering slide {i}/{n} ...", flush=True)
        path, used_seed = renderer.render(draft.post.slides[i - 1].image_prompt, out, seed=seed)
        paths[i - 1] = str(path.relative_to(REPO_ROOT)) if path.is_relative_to(REPO_ROOT) else str(path)
        seeds[i - 1] = used_seed
        print(f"  ✓ {paths[i - 1]}  (seed {used_seed})")
    draft.image_paths, draft.seeds = paths, seeds
    if draft.status == "approved":  # new images invalidate the old approval
        draft.status, draft.image_urls = "draft", []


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
        if args.render:
            _render_draft(draft, args.persona)
            store.save(draft)
    return 0


def _render(args, store: DraftStore) -> int:
    d = store.load(args.id)
    if d.status == "published":
        print("Already published; not re-rendering.", file=sys.stderr)
        return 1
    _render_draft(d, args.persona, args.slide or None, args.seed)
    store.save(d)
    print(f"Rendered {d.id}. Review the images, then: joi approve {d.id}")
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
        local = d.image_paths[i - 1] if i <= len(d.image_paths) and d.image_paths[i - 1] else "(not rendered)"
        url = d.image_urls[i - 1] if i <= len(d.image_urls) else "(no public URL yet)"
        print(f"\n--- Slide {i} ---\nPrompt: {s.image_prompt}\nAlt: {s.alt_text}\nRendered: {local}\nURL: {url}")
    print(f"\nReviewer note: {d.post.posting_note}")
    return 0


def _approve(args, store: DraftStore) -> int:
    d = store.load(args.id)
    if d.status == "published":
        print("Already published.", file=sys.stderr)
        return 1
    urls = args.image_url
    base = os.environ.get("IMAGE_BASE_URL", "").rstrip("/")
    if not urls and base and d.image_paths and all(d.image_paths):
        # content/images/<id>/slide-N.jpg is served at IMAGE_BASE_URL/<id>/slide-N.jpg
        urls = [f"{base}/{Path(p).parent.name}/{Path(p).name}" for p in d.image_paths]
    if len(urls) != len(d.post.slides):
        hint = " (or render the draft and set IMAGE_BASE_URL)" if not base else ""
        print(f"Need {len(d.post.slides)} --image-url value(s), one per slide; got {len(urls)}{hint}", file=sys.stderr)
        return 2
    d.image_urls, d.status = urls, "approved"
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
    g.add_argument("--render", action="store_true", help="render images with ComfyUI right after writing")
    g.add_argument("--persona", default=str(DEFAULT_PERSONA_PATH))
    g.add_argument("--model", help="Claude model (default: claude-opus-5-5 or $JOI_MODEL)")

    ls = sub.add_parser("list", help="list drafts")
    ls.add_argument("--status", choices=["draft", "approved", "published"])

    sh = sub.add_parser("show", help="show a draft in full")
    sh.add_argument("id")

    r = sub.add_parser("render", help="render a draft's images with ComfyUI")
    r.add_argument("id")
    r.add_argument("--slide", type=int, action="append", help="re-render only this slide number (repeatable)")
    r.add_argument("--seed", type=int, help="fixed seed (default: random; the seed used is saved on the draft)")
    r.add_argument("--persona", default=str(DEFAULT_PERSONA_PATH))

    a = sub.add_parser("approve", help="attach rendered images and approve a draft")
    a.add_argument("id")
    a.add_argument("--image-url", action="append", default=[], help="public JPEG URL; repeat once per slide, in order (default: built from IMAGE_BASE_URL)")

    pub = sub.add_parser("publish", help="publish an approved draft to Instagram")
    pub.add_argument("id")
    pub.add_argument("--dry-run", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    store = DraftStore(args.drafts_dir) if args.drafts_dir else DraftStore()
    handler = {"generate": _generate, "render": _render, "list": _list, "show": _show, "approve": _approve, "publish": _publish}[args.cmd]
    try:
        return handler(args, store)
    except (FileNotFoundError, RuntimeError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
