"""GaryCAD codegen — model registry.

NVIDIA NIM cloud models are enumerated below. Local (Ollama) and OpenAI-compatible
models are resolved dynamically: pass the raw model tag (e.g. 'ora-coder:latest')
or one of the friendly LOCAL_ALIASES.
"""

import httpx

from . import config

# --- NVIDIA NIM cloud models (provider: nvidia) ---
# Every id below was probed with a real 1-token completion on 2026-09-04, not read off the
# catalogue listing and not remembered. That matters twice over: a listed model can still 404
# on /v1/chat/completions, and NVIDIA retires ids on a schedule. That sweep found EIGHT of the
# ten ids this registry used to carry were dead -- qwen3.5-397b-a17b (the old DEFAULT_MODEL),
# qwen3-next-80b-a3b-instruct, llama-3.3-nemotron-super-49b-v1, deepseek-v4-flash,
# deepseek-v4-pro, mistral-medium-3.5-128b and nemotron-nano-12b-v2-vl all answer 410 Gone,
# codestral-22b answers 404. The two deepseek lanes came back as dated ids.
# Re-probe before trusting any of this; do not substitute an id from memory.
MODELS = {
    "nemotron-120b": {
        "id": "nvidia/nemotron-3-super-120b-a12b",
        "context": 131072,
        "label": "Nemotron 3 Super 120B -- fast lane, 5/6 with the repair loop",
    },
    "nemotron-ultra": {
        "id": "nvidia/nemotron-3-ultra-550b-a55b",
        "context": 131072,
        "label": "Nemotron 3 Ultra 550B -- 6/6 first-attempt on measured parts (DEFAULT)",
    },
    "nemotron-lightning": {
        "id": "nvidia/nemotron-3.5-lightning-30b-a3b",
        "context": 131072,
        "label": "Nemotron 3.5 Lightning 30B -- fast lane for quick edits",
    },
    "deepseek-flash": {
        "id": "deepseek-ai/deepseek-v4-flash-0731",
        "context": 131072,
        "label": "DeepSeek V4 Flash -- fast coding with long context",
    },
    "deepseek-pro": {
        "id": "deepseek-ai/deepseek-v4-pro-0813",
        "context": 131072,
        "label": "DeepSeek V4 Pro -- complex multi-part assemblies",
    },
    "kimi": {
        "id": "moonshotai/kimi-k3",
        "context": 131072,
        "label": "Kimi K3 -- alternate reasoning lane",
    },
    # Vision, for reading a drawing and building the part it describes (WO-73).
    "vision": {
        "id": "meta/llama-3.2-90b-vision-instruct",
        "context": 128000,
        "label": "Llama 3.2 90B Vision -- reads a dimensioned drawing and writes the part",
    },
    "vision-fast": {
        "id": "meta/llama-3.2-11b-vision-instruct",
        "context": 128000,
        "label": "Llama 3.2 11B Vision -- faster vision, lighter on a drawing",
    },
}

# Reading a drawing needs a model that can see. Anything else in MODELS will happily accept the
# request and then describe the image back to you instead of building it.
VISION_MODELS = {"vision", "vision-fast"}
DEFAULT_VISION_MODEL = "vision"

# Nemotron 3 is the standard since 2026-09-04: it earned it on measurement. Eight NVIDIA models wrote build123d for two parts; the code was executed in this
# venv and graded on bounding box and volume; three trials each through a 3-attempt repair loop.
# Nemotron 3 Ultra built every part right on the FIRST attempt (6/6). Super needed the repair
# loop (1/6 first attempt, 5/6 within three). deepseek-v4-pro managed 1/6 in three attempts.
# Ultra is the codegen default; Super stays the fast lane for edits and the kilo agent loop.
DEFAULT_MODEL = "nemotron-ultra"

# Friendly names for known local Ollama coder models on this computer.
# Anything not listed is passed through to the provider as a raw model tag.
LOCAL_ALIASES = {
    "ora-coder": "ora-coder:latest",
    "ora-deep": "ora-deep:latest",
    "qwen25-coder": "qwen2.5-coder:7b",   # dedicated local code model
    "qwen-local": "hf.co/unsloth/Qwen3.6-35B-A3B-GGUF:UD-IQ2_XXS",
    "ministral": "ministral-chat:latest",
}


def get_model(name=None):
    """NVIDIA cloud lookup (kept for back-compat)."""
    name = name or DEFAULT_MODEL
    if name not in MODELS:
        raise ValueError(f"Unknown model '{name}'. Available: {list(MODELS.keys())}")
    return MODELS[name]


def resolve_model_id(name, provider="nvidia"):
    """Map a friendly name to the provider's actual model id.

    nvidia  -> registry lookup (validated)
    ollama / openai-compat -> alias map, else pass the raw tag through.
    """
    if provider == "nvidia":
        return get_model(name)["id"]
    if not name:
        return None
    return LOCAL_ALIASES.get(name, name)


def list_models():
    """NVIDIA cloud models (friendly name -> label)."""
    return {k: v["label"] for k, v in MODELS.items()}


def list_local_models(timeout=3.0):
    """Best-effort list of locally available Ollama model tags. Metadata only;
    does NOT load or run any model. Returns [] if Ollama isn't reachable."""
    from .providers import ollama_url
    try:
        r = httpx.get(f"{ollama_url()}/v1/models", timeout=timeout)
        r.raise_for_status()
        return [m["id"] for m in r.json().get("data", [])]
    except Exception:
        return []
