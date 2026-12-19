# joi_social_media

Content pipeline for **Joi**, an original virtual influencer. Instagram comes first.

Claude writes each post in Joi's voice from `persona/joi.yaml`: hook, caption, hashtags,
one image prompt per slide, and alt text. A person reviews it, renders and uploads the images,
and approves it. Then the Instagram Graph API publishes it. Nothing gets posted without approval.

```
persona/joi.yaml       Joi's identity, voice, pillars, visual style, hard rules
content/calendar.yaml  optional batch of themes to generate
content/drafts/        one JSON file per post (draft -> approved -> published)
src/joi_social/        generator (Claude), CLI, platform publishers
```

## Setup

```bash
pip install -e ".[dev]"
```

```bash
ant auth login   # or set ANTHROPIC_API_KEY
```

```bash
cp .env.example .env   # then fill in the Instagram values and export them
```

## Workflow

1. Generate drafts:

```bash
joi generate --theme "Rainy night in the city, Joi watching the neon" --format single_image
```

```bash
joi generate --calendar   # every item in content/calendar.yaml
```

2. Review a draft:

```bash
joi list
```

```bash
joi show <draft-id>
```

3. Render each slide's image from its prompt (any image or 3D tool; keep Joi's look consistent),
   upload it to a public HTTPS URL as a JPEG, and approve the draft. Give one URL per slide, in order:

```bash
joi approve <draft-id> --image-url https://cdn.example.com/joi/1.jpg
```

4. Publish:

```bash
joi publish <draft-id> --dry-run
```

```bash
joi publish <draft-id>
```

Draft files are plain JSON, so you can edit a caption by hand before you approve it.

## Instagram requirements

- An Instagram **Business or Creator** account linked to a Facebook Page, and a Meta app with
  the `instagram_basic` and `instagram_content_publish` permissions.
- `IG_USER_ID` (the Instagram account ID) and a long-lived `IG_ACCESS_TOKEN`.
- Images must be JPEGs at public URLs, because Instagram downloads them itself. Carousels take 2 to 10 images.
- The API allows a limited number of published posts per account per day (currently 100).
- If you use Instagram Login instead of Facebook Login, set `IG_GRAPH_BASE_URL=https://graph.instagram.com`.

## Transparency

The persona's hard rules have Joi always present herself as virtual, and every post carries
`#virtualinfluencer` and `#AIart`. Also turn on Instagram's **AI info** label when you post
AI-generated imagery.

## Adding X/Twitter or other platforms

Each platform implements `Publisher` in `src/joi_social/platforms/base.py`. To add X, write
a publisher and a post model with X's length limits, then add a `--platform` option to the CLI.
The persona file is shared across platforms.

## Tests

```bash
pytest
```
