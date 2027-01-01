"""GaryCAD — NVIDIA-hosted Trellis image-to-3D harness.

TRELLIS (microsoft/TRELLIS-image-large) turns a single image OR a text prompt
into a textured 3D mesh exported as GLB or STL. The NVIDIA-hosted preview API
(`/v1/genai/microsoft/trellis`) is free with a NVIDIA_API_KEY.

Hosted-preview contract (empirically verified 2026-07-04):
  - Direct image input accepts ONLY the four preset example_ids 0..3, as
    `data:image/png;example_id,N`. Any real base64 PNG is rejected with
    HTTP 422 `"Expected: example_id, got: base64"`.
  - Text input (`mode` field OMITTED; prompt present) returns 200 with a
    base64-encoded GLB in `artifacts[0].base64`. Setting `mode:"text"` or
    `mode:"image"` causes a server-side HTTP 500; the server auto-detects
    mode from whichever of {image, prompt} is provided.
  - Runtime ~15s for default 25-step sampling.

So to reconstruct a REAL user image (not one of the four presets) we use the
verified two-stage pipeline:

    user image --[NVIDIA VLM]--> descriptive text prompt --[Trellis text]--> GLB

The VLM is `meta/llama-3.2-90b-vision-instruct` on the integrate OpenAI-compat
endpoint, which accepts arbitrary base64 PNGs (the Trellis endpoint does not).
Returned text is reshaped into a TRELLIS-optimized prompt (<=77 chars per the
Trellis spec; modest over-length still works — the spec notes "length <= 77"
for the documented preview parameter but does not hard-reject longer prompts).

PROD (not this box): swap describe_image() to local microsoft/TRELLIS-image-large
on HuggingFace for direct image conditioning and bypass the VLM stage entirely.
The HF model accepts arbitrary images; the NVIDIA preview endpoint does not.

All NVIDIA calls reuse the existing provider key from nim.config/providers —
never hardcode; never log the bearer.
"""

from __future__ import annotations

import base64
import json
import os
import time
from dataclasses import dataclass, field
from typing import Optional

import httpx

from . import config, providers

# ---- endpoints -------------------------------------------------------------
TRELLIS_URL = "https://ai.api.nvidia.com/v1/genai/microsoft/trellis"
VLM_BASE_URL = "https://integrate.api.nvidia.com/v1"
VLM_DEFAULT_MODEL = "meta/llama-3.2-90b-vision-instruct"  # verified 200 on 2026-07-04
VLM_FALLBACK_MODEL = "meta/llama-3.2-11b-vision-instruct"

# ---- general probe-timeout contract ---------------------------------------
TRELLIS_TIMEOUT = 900.0   # generation can run ~15s but allow generous headroom
VLM_TIMEOUT = 180.0


class TrellisError(RuntimeError):
    """Raised on any Trellis/VLM call failure (auth, network, bad response)."""


# ---------------------------------------------------------------------------
# data
# ---------------------------------------------------------------------------

@dataclass
class TrellisResult:
    """Container for one Trellis generation. `glb_bytes` is the raw GLB blob
    ready to feed straight into the existing mesh_import.load_stl_shape path
    (it accepts .glb — see forma_cad/mesh_import.load_import_shape)."""
    glb_bytes: bytes
    mime: str = "model/gltf-binary"
    artifact_index: int = 0
    prompt_used: str = ""              # the text prompt (TRELLIS text mode)
    description: str = ""               # the VLM description (image mode only)
    seed: int = 0
    metadata: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# VLM stage: image -> descriptive text (TRELLIS-ready prompt)
# ---------------------------------------------------------------------------

VLM_PROMPT = (
    "Describe this object so a 3D mesh generator (TRELLIS) can recreate it as a "
    "single solid piece. Be specific and concrete about: overall shape, wings/"
    "fuselage/body proportions, any holes or openings through the body, flat vs "
    "rounded, symmetry, approximate length-to-width ratio, and resting "
    "orientation. Keep it under 70 words. Output only the description, no "
    "preamble, no headers, no markdown."
)

@dataclass
class _VLMAttempt:
    model: str
    status: int
    content: Optional[str]
    error: Optional[str] = None


def _vlm_describe(image_path: str, api_key: str, model: str) -> _VLMAttempt:
    """One VLM call attempt. Returns _VLMAttempt; never raises."""
    try:
        with open(image_path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode()
    except OSError as e:
        return _VLMAttempt(model, 0, None, f"read image: {e}")
    ext = os.path.splitext(image_path)[1].lower().lstrip(".") or "png"
    if ext == "jpg":
        ext = "jpeg"
    data_uri = f"data:image/{ext};base64,{b64}"

    payload = {
        "model": model,
        "messages": [
            {"role": "user", "content": [
                {"type": "text", "text": VLM_PROMPT},
                {"type": "image_url", "image_url": {"url": data_uri}},
            ]}
        ],
        "max_tokens": 200,
        "temperature": 0.4,
    }
    headers = {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}
    try:
        with httpx.Client(base_url=VLM_BASE_URL, headers=headers, timeout=VLM_TIMEOUT) as c:
            r = c.post("/chat/completions", json=payload)
            if r.status_code != 200:
                return _VLMAttempt(model, r.status_code, None, r.text[:300])
            data = r.json()
            content = data["choices"][0]["message"]["content"]
            return _VLMAttempt(model, 200, content.strip() if isinstance(content, str) else None)
    except Exception as e:
        return _VLMAttempt(model, 0, None, f"{type(e).__name__}: {e}")


def describe_image(image_path: str, *, model: str | None = None) -> str:
    """Image -> TRELLIS-optimized text description via NVIDIA VLM.

    Resolves NVIDIA_API_KEY through the existing provider config (same key
    shared with the codegen provider). Tries the primary VLM model then a
    documented fallback. Raises TrellisError if both fail.
    """
    key = config.get("NVIDIA_API_KEY")
    if not key:
        raise TrellisError(
            "NVIDIA_API_KEY not set. Add it with: "
            "python -m nim config set NVIDIA_API_KEY nvapi-..."
        )
    if not os.path.isfile(image_path):
        raise TrellisError(f"image not found: {image_path!r}")

    primary = model or config.get("GARY_TRELLIS_VLM_MODEL") or VLM_DEFAULT_MODEL
    attempts: list[_VLMAttempt] = []
    for mdl in (primary, VLM_FALLBACK_MODEL):
        if mdl in {a.model for a in attempts}:
            continue   # don't retry the same model if it's also the fallback
        a = _vlm_describe(image_path, key, mdl)
        attempts.append(a)
        if a.status == 200 and a.content:
            return a.content
    reasons = " | ".join(f"{a.model}:{a.status or 'net'}:{a.error}" for a in attempts)
    raise TrellisError(f"VLM describe failed ({reasons})")


# ---------------------------------------------------------------------------
# Trellis stage: text prompt -> GLB
# ---------------------------------------------------------------------------

def _extract_glb(body: dict) -> bytes:
    """Pull the base64 GLB out of the NVIDIA response envelope.

    Verified shape: {"artifacts": [{"base64": "<glTF...>", ...}]}
    Some NVIDIA genai models embed the artifact differently; we tolerate either
    artifacts[].base64 or a top-level base64/uri for forward-compat.
    """
    arts = body.get("artifacts") or []
    if arts and isinstance(arts, list) and isinstance(arts[0], dict):
        for art in arts:
            b = art.get("base64")
            if b:
                raw = base64.b64decode(b)
                if raw[:4] == b"glTF":
                    return raw
            # some envelopes pass a data URI instead
            u = art.get("uri") or art.get("url")
            if u and isinstance(u, str) and u.startswith("data:"):
                payload = u.split(",", 1)[-1]
                try:
                    raw = base64.b64decode(payload)
                    if raw[:4] == b"glTF":
                        return raw
                except Exception:
                    pass
    # try a flat envelope
    fb = body.get("base64")
    if fb:
        raw = base64.b64decode(fb)
        if raw[:4] == b"glTF":
            return raw
    raise TrellisError(
        f"no GLB artifact in response. top-level keys: {list(body.keys())}"
    )


def generate_text(
    prompt: str,
    *,
    seed: int = 0,
    output_format: str = "glb",
    samples: int = 1,
    slat_cfg_scale: float | None = None,
    ss_cfg_scale: float | None = None,
    slat_sampling_steps: int | None = 25,
    ss_sampling_steps: int | None = 25,
) -> TrellisResult:
    """TRELLIS text mode: a text prompt -> GLB bytes.

    `mode` is intentionally NOT sent — the server rejects explicit mode=
    with HTTP 500 (verified); it auto-detects from the prompt field.
    `samples` must be 1 (Trellis restricts >1). Sampling-step params are
    only sent when provided so callers can request the documented defaults
    (10..50) without forcing them on every call.
    """
    key = config.get("NVIDIA_API_KEY")
    if not key:
        raise TrellisError("NVIDIA_API_KEY not set")
    if samples != 1:
        raise TrellisError("TRELLIS preview endpoint requires samples=1")
    if output_format not in ("glb", "stl"):
        raise TrellisError(f"output_format must be glb or stl, got {output_format!r}")

    payload = {
        "prompt": prompt,
        "output_format": output_format,
        "samples": 1,
        "seed": int(seed),
    }
    if slat_cfg_scale is not None:
        payload["slat_cfg_scale"] = slat_cfg_scale
    if ss_cfg_scale is not None:
        payload["ss_cfg_scale"] = ss_cfg_scale
    if slat_sampling_steps is not None:
        if not 10 <= int(slat_sampling_steps) <= 50:
            raise TrellisError("slat_sampling_steps must be 10..50")
        payload["slat_sampling_steps"] = int(slat_sampling_steps)
    if ss_sampling_steps is not None:
        if not 10 <= int(ss_sampling_steps) <= 50:
            raise TrellisError("ss_sampling_steps must be 10..50")
        payload["ss_sampling_steps"] = int(ss_sampling_steps)

    headers = {"Authorization": f"Bearer {key}", "Accept": "application/json"}
    # The NVIDIA preview endpoint intermittently 500s during degradation windows
    # and a single 500 can hang ~90s (server-side timeout). Fail fast on that
    # so we don't burn a whole generation sitting on one bad request; let the
    # outer retry loop find a healthy window.
    timeout = httpx.Timeout(TRELLIS_TIMEOUT, connect=10.0, read=45.0)
    last_err = None
    for attempt in range(4):
        try:
            with httpx.Client(timeout=timeout) as c:
                r = c.post(TRELLIS_URL, headers=headers, json=payload)
            if r.status_code == 422:
                # hard client error — don't retry
                raise TrellisError(f"Trellis 422: {r.text[:300]}")
            if r.status_code >= 500:
                # preview endpoint intermittently 500s under load; long backoff
                last_err = f"HTTP {r.status_code}: {r.text[:200]}"
                backoff = (5, 15, 30)[attempt]
                time.sleep(backoff)
                continue
            if r.status_code != 200:
                raise TrellisError(f"Trellis HTTP {r.status_code}: {r.text[:300]}")
            body = r.json()
            glb = _extract_glb(body)
            return TrellisResult(
                glb_bytes=glb,
                artifact_index=0,
                prompt_used=prompt,
                seed=int(seed),
                metadata={"http": 200, "attempt": attempt + 1,
                          "bytes": len(glb)},
            )
        except httpx.HTTPError as e:
            last_err = f"{type(e).__name__}: {e}"
            time.sleep((5, 15, 30, 30)[attempt])
            continue
    raise TrellisError(f"Trellis generation failed after retries: {last_err}")


def generate_image(
    image_path_or_example_id,
    *,
    seed: int = 0,
    output_format: str = "glb",
) -> TrellisResult:
    """TRELLIS image mode -> GLB bytes.

    `image_path_or_example_id` may be:
      - an int 0..3 -> the four NVIDIA-preset demo images
      - the literal string "data:image/png;example_id,N"
      - a filesystem path to a PNG -> THIS PATH IS NOT USABLE on the NVIDIA
        preview endpoint; we route a real file through describe_image() +
        generate_text() instead. If you pass a real file here we raise with
        a clear message so callers don't silently hit the 422.
    """
    key = config.get("NVIDIA_API_KEY")
    if not key:
        raise TrellisError("NVIDIA_API_KEY not set")
    if isinstance(image_path_or_example_id, int):
        if image_path_or_example_id not in (0, 1, 2, 3):
            raise TrellisError("example_id must be 0..3")
        image_field = f"data:image/png;example_id,{image_path_or_example_id}"
    elif isinstance(image_path_or_example_id, str) and image_path_or_example_id.startswith("data:image/png;example_id,"):
        image_field = image_path_or_example_id
    elif isinstance(image_path_or_example_id, str) and os.path.isfile(image_path_or_example_id):
        raise TrellisError(
            "NVIDIA-hosted Trellis only accepts the four preset example_ids "
            "0..3 — not custom images. For a real image use "
            "generate_from_image_file() (image -> VLM describe -> Trellis text). "
            "For prod-grade direct image conditioning run the HuggingFace "
            "microsoft/TRELLIS-image-large model locally."
        )
    else:
        raise TrellisError(f"unrecognized image input: {image_path_or_example_id!r}")

    # Image-mode on the preview endpoint is brittle: it 500s if `samples`
    # or `seed` is present and 500s if `output_format` is missing. The single
    # verified 200 shape is {image, output_format} only. Retry 500s in case
    # the flakiness is transient.
    payload = {"image": image_field, "output_format": output_format}
    headers = {"Authorization": f"Bearer {key}", "Accept": "application/json"}
    last_err = None
    for attempt in range(3):
        try:
            with httpx.Client(timeout=TRELLIS_TIMEOUT) as c:
                r = c.post(TRELLIS_URL, headers=headers, json=payload)
            if r.status_code == 422:
                raise TrellisError(f"Trellis 422: {r.text[:300]}")
            if r.status_code >= 500:
                last_err = f"HTTP {r.status_code}: {r.text[:200]}"
                time.sleep((5, 15, 30, 30)[attempt])
                continue
            if r.status_code != 200:
                raise TrellisError(f"Trellis image HTTP {r.status_code}: {r.text[:300]}")
            body = r.json()
            glb = _extract_glb(body)
            return TrellisResult(
                glb_bytes=glb, artifact_index=0, seed=int(seed),
                metadata={"http": 200, "mode": "image", "bytes": len(glb),
                          "attempt": attempt + 1},
            )
        except httpx.HTTPError as e:
            last_err = f"{type(e).__name__}: {e}"
            time.sleep(2.0 * (attempt + 1))
    raise TrellisError(f"Trellis image generation failed after retries: {last_err}")


def generate_from_image_file(
    image_path: str,
    *,
    seed: int = 0,
    vlm_model: str | None = None,
    extra_prompt_hint: str | None = None,
) -> TrellisResult:
    """The canonical path for a REAL user image on this box:

        image -> [NVIDIA VLM describe_image] -> prompt -> [Trellis text-mode] -> GLB

    `extra_prompt_hint` is appended to the VLM description to inject any
    domain knowledge the caller has (e.g. "fabricated as one piece, scale 30mm").
    """
    desc = describe_image(image_path, model=vlm_model)
    prompt = desc if not extra_prompt_hint else f"{desc} {extra_prompt_hint}".strip()
    # Trellis docs say prompt <= 77 chars; in practice longer works, but trim
    # trailing whitespace and collapse whitespace for cleanliness.
    prompt = " ".join(prompt.split())
    result = generate_text(prompt, seed=seed)
    result.description = desc
    return result


# ---------------------------------------------------------------------------
# io helpers
# ---------------------------------------------------------------------------

def save_glb(result: TrellisResult, out_path: str) -> str:
    """Write the GLB to disk and return the path. Verifies magic bytes."""
    if result.glb_bytes[:4] != b"glTF":
        raise TrellisError("refusing to write non-GLB blob")
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(result.glb_bytes)
    return out_path


def generate_trellis2(image_path: str, resolution: int = 1024, seed: Optional[int] = None,
                      timeout_s: float = 480.0) -> TrellisResult:
    """Real image->3D via fal.ai `fal-ai/trellis-2` (Microsoft TRELLIS.2, PAID).

    Submits the image to the fal queue, polls to completion, downloads the GLB.
    `FAL_KEY` loads via the same nim.config channel as NVIDIA_API_KEY. Costs
    ~$0.25 / $0.30 / $0.35 per 512 / 1024 / 1536 run — the caller meters it.
    Unlike the NVIDIA preview path this conditions DIRECTLY on the image (no VLM
    detour), so it actually resembles the input.
    """
    key = config.get("FAL_KEY")
    if not key:
        raise TrellisError("FAL_KEY not set — `python -m nim config set FAL_KEY …`")
    if not os.path.isfile(image_path):
        raise TrellisError(f"image not found: {image_path!r}")
    with open(image_path, "rb") as f:
        raw = f.read()
    ext = os.path.splitext(image_path)[1].lower()
    mime = "image/jpeg" if ext in (".jpg", ".jpeg") else "image/png"
    data_uri = f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")
    headers = {"Authorization": f"Key {key}"}
    body = {"image_url": data_uri, "resolution": int(resolution)}
    if seed is not None:
        body["seed"] = int(seed)
    base = "https://queue.fal.run/fal-ai/trellis-2"
    with httpx.Client(timeout=90.0) as client:
        sub = client.post(base, headers=headers, json=body)
        if sub.status_code not in (200, 201):
            raise TrellisError(f"fal submit failed ({sub.status_code}): {sub.text[:300]}")
        j = sub.json()
        status_url = j.get("status_url")
        response_url = j.get("response_url")
        if not (status_url and response_url):
            raise TrellisError(f"fal submit missing status/response urls: {j}")
        deadline = time.time() + timeout_s
        while True:
            if time.time() > deadline:
                raise TrellisError(f"fal generation timed out after {timeout_s:.0f}s")
            st = client.get(status_url, headers=headers).json()
            status = st.get("status")
            if status == "COMPLETED":
                break
            if status in ("FAILED", "ERROR", "CANCELLED"):
                raise TrellisError(f"fal generation {status}: {str(st)[:300]}")
            time.sleep(3.0)
        result = client.get(response_url, headers=headers).json()
        mesh = result.get("model_glb") or {}
        glb_url = mesh.get("url")
        if not glb_url:
            raise TrellisError(f"fal result missing model_glb.url: {str(result)[:300]}")
        glb = client.get(glb_url, follow_redirects=True, timeout=180.0).content
    if not glb:
        raise TrellisError("fal returned an empty mesh")
    return TrellisResult(glb_bytes=glb, seed=int(seed or 0),
                         metadata={"provider": "trellis2", "resolution": int(resolution), "glb_url": glb_url})
