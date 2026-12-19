# joi_social_media

Content pipeline for **Joi**, an original virtual influencer. Instagram comes first.

Claude writes each post in Joi's voice from `persona/joi.yaml`: hook, caption, hashtags,
one image prompt per slide, and alt text. **ComfyUI** renders the images. A person reviews
the post and images and approves it. Then the Instagram Graph API publishes it.
Nothing gets posted without approval.

```
persona/joi.yaml       Joi's identity, voice, pillars, visual style, hard rules
content/calendar.yaml  optional batch of themes to generate
content/drafts/        one JSON file per post (draft -> approved -> published)
content/images/        rendered JPEGs, content/images/<draft-id>/slide-N.jpg
workflows/             ComfyUI workflows in API format, with {{placeholders}}
src/joi_social/        generator (Claude), ComfyUI renderer, CLI, platform publishers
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

3. Render the images with ComfyUI (or add `--render` to `joi generate`):

```bash
joi render <draft-id>
```

   Don't like slide 2? Re-render just that slide, optionally with a fixed seed:

```bash
joi render <draft-id> --slide 2 --seed 12345
```

4. Put `content/images/` somewhere public (S3, a CDN, or this repo if it's public), set
   `IMAGE_BASE_URL` to that location, and approve. The image URLs get filled in for you:

```bash
joi approve <draft-id>
```

   Or pass the URLs yourself, one per slide, in order:

```bash
joi approve <draft-id> --image-url https://cdn.example.com/joi/1.jpg
```

5. Publish:

```bash
joi publish <draft-id> --dry-run
```

```bash
joi publish <draft-id>
```

Draft files are plain JSON, so you can edit a caption by hand before you approve it.

## ComfyUI rendering

`joi render` talks to a running ComfyUI server (`COMFYUI_URL`, default `http://127.0.0.1:8188`)
through its HTTP API: it queues the workflow, waits for it, downloads the result and saves a
1080×1350 (4:5) JPEG for Instagram.

**Comfy Cloud:** set `COMFYUI_URL=https://cloud.comfy.org` and `COMFYUI_API_KEY` (from
platform.comfy.org → Profile → API Keys). Comfy Cloud can only use models in its library or
uploaded to your account:
- The library has `pony-diffusion-v6-xl` and `sdxl_vae`. It doesn't have the duchaiten checkpoint,
  the custom LoRAs or `negativeXL_D`, so upload those to your account first. Comfy Cloud imports
  directly from Civitai or Hugging Face links.
- Until then, `workflows/joi_ponyv6_cloud_preview_api.json` renders the same prompts and sampler settings
  on Pony V6 without LoRAs:

```bash
COMFYUI_WORKFLOW=workflows/joi_ponyv6_cloud_preview_api.json joi render <draft-id>
```

**Default workflow:** `workflows/joi_ponyxl_api.json` is built from Joi's reference
ComfyUI graph. It needs these files in your ComfyUI `models/` folders:

| Kind | File |
|---|---|
| checkpoint | `duchaitenPonyXLNo_v52.safetensors` |
| VAE | `sdxl_vae.safetensors` |
| LoRAs | `g4n1m3XLP.safetensors` (0.4), `comicbookpage style.safetensors` (0.2), `add-detail-xl.safetensors` (0.9) |
| embedding | `negativeXL_D` (used in the negative prompt) |

The sampler is set to 30 steps, cfg 5, `dpmpp_2m` / `normal`, at 896×1120.

**How the prompt is built:** each image gets `render.prefix` + `render.character` + the slide's prompt,
all taken from `persona/joi.yaml`:
- The prefix holds the Pony quality tags and `rating_safe`.
- The character tags hold Joi's fixed look, so she looks the same in every post. Claude
  writes only the scene: outfit, pose, setting, lighting and framing.
- The negative prompt in the same file keeps out NSFW content, minors and the usual anatomy problems.

**Using your own workflow:** build it in ComfyUI and export it with **Export (API)**. Then
put these placeholders in place of the values that change per image:
`{{prompt}}`, `{{negative}}`, `{{seed}}`, `{{width}}`, `{{height}}`, `{{steps}}`.
Point `COMFYUI_WORKFLOW` at the file.
- Use the API export, not the regular **Save**: the UI format that **Save** produces can't be queued.
- For a more consistent face, a workflow can also use `{{reference_image}}` (for example in an
  IPAdapter or image-to-image `LoadImage` node). Set `JOI_REFERENCE_IMAGE` to a picture of Joi
  and it is uploaded to ComfyUI for you.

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
