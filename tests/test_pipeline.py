from types import SimpleNamespace

import pytest

from joi_social.cli import main
from joi_social.drafts import DraftStore
from joi_social.generator import GenerationError, PostGenerator
from joi_social.models import Draft, InstagramPost, Slide
from joi_social.persona import build_system_prompt, load_persona
from joi_social.platforms.instagram import InstagramError, InstagramPublisher


def make_post(n=1, fmt="single_image", tags=None):
    return InstagramPost(
        format=fmt, hook="Coffee I can't taste ☕", caption="Coffee I can't taste ☕\n\nStill my favorite ritual. What's yours?",
        hashtags=tags or ["#coffee", "AIart"], slides=[Slide(image_prompt=f"p{i}", alt_text=f"a{i}") for i in range(n)],
        posting_note="Post at 8am",
    )


class FakeClient:
    def __init__(self, post, stop_reason="end_turn"):
        self.calls = []
        outer = self

        class Messages:
            def parse(self, **kw):
                outer.calls.append(kw)
                return SimpleNamespace(stop_reason=stop_reason, parsed_output=post)

        self.beta = SimpleNamespace(messages=Messages())


def test_persona_prompt_mentions_rules():
    prompt = build_system_prompt(load_persona())
    assert "Joi" in prompt and "virtual" in prompt.lower() and "#virtualinfluencer" in prompt


def test_generator_enforces_hashtags_and_sends_request():
    client = FakeClient(make_post())
    post = PostGenerator(load_persona(), client=client).generate("coffee")
    assert post.hashtags[:2] == ["#virtualinfluencer", "#AIart"]
    assert len([t for t in post.hashtags if t.lower() == "#aiart"]) == 1
    kw = client.calls[0]
    assert kw["model"] == "claude-opus-5-5" and kw["output_format"] is InstagramPost and kw["fallbacks"] == "default"


def test_generator_rejects_wrong_slide_count_and_refusal():
    with pytest.raises(GenerationError):
        PostGenerator(load_persona(), client=FakeClient(make_post(1))).generate("x", "carousel", 3)
    with pytest.raises(GenerationError):
        PostGenerator(load_persona(), client=FakeClient(make_post(), "refusal")).generate("x")


class FakeHTTP:
    def __init__(self):
        self.calls, self.n = [], 0

    def request(self, method, url, params=None, data=None, timeout=None):
        self.calls.append((method, url, params or data))
        self.n += 1
        if method == "GET":
            body = {"status_code": "FINISHED", "permalink": "https://instagram.com/p/x"}
        else:
            body = {"id": f"id{self.n}"}
        return SimpleNamespace(status_code=200, content=b"1", json=lambda: body, text="")


def approved(n, fmt):
    return Draft(id="d1", theme="t", status="approved", post=make_post(n, fmt), image_urls=[f"https://img/{i}.jpg" for i in range(n)])


def test_instagram_single_and_carousel_flow():
    http = FakeHTTP()
    pub = InstagramPublisher("123", "tok", session=http, poll_interval=0)
    res = pub.publish(approved(1, "single_image"))
    assert res.permalink and [c[1].rsplit("/", 1)[-1] for c in http.calls if c[0] == "POST"] == ["media", "media_publish"]

    http = FakeHTTP()
    InstagramPublisher("123", "tok", session=http, poll_interval=0).publish(approved(3, "carousel"))
    posts = [c for c in http.calls if c[0] == "POST"]
    assert len(posts) == 5  # 3 children + parent + publish
    assert posts[3][2]["media_type"] == "CAROUSEL" and posts[3][2]["children"].count(",") == 2


def test_instagram_refuses_unapproved():
    d = approved(1, "single_image")
    d.status = "draft"
    with pytest.raises(InstagramError):
        InstagramPublisher("123", "tok", session=FakeHTTP()).publish(d)


def test_cli_approve_and_dry_run(tmp_path, capsys):
    store = DraftStore(tmp_path)
    store.save(Draft(id="d1", theme="t", post=make_post(2, "carousel")))
    assert main(["--drafts-dir", str(tmp_path), "approve", "d1", "--image-url", "u1"]) == 2
    assert main(["--drafts-dir", str(tmp_path), "approve", "d1", "--image-url", "u1", "--image-url", "u2"]) == 0
    assert store.load("d1").status == "approved"
    assert main(["--drafts-dir", str(tmp_path), "publish", "d1", "--dry-run"]) == 0
    assert "#virtualinfluencer" not in capsys.readouterr().out  # dry run shows the stored caption as-is
