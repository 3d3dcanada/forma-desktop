"""GaryCAD codegen — provider abstraction.

The code-gen engine speaks the OpenAI /v1/chat/completions shape, and Ollama's own. Three lanes:

  nvidia        NVIDIA NIM cloud  (needs NVIDIA_API_KEY; spends NVIDIA credits)
  ollama        local model on this box (no key, free, "just have a model running")
  openai-compat any service that speaks OpenAI's way (OpenAI, Claude, Gemini, OpenRouter, LM Studio, vLLM…):
                GARY_AI_URL, GARY_AI_MODEL and GARY_AI_KEY

Selection (GARY_PROVIDER, default openai-compat when GARY_AI_URL is set, else 'nvidia') + a fallback chain (GARY_FALLBACK,
default 'ollama') let cloud fall back to local when the key is missing / out of
credits. select_effective() probes readiness BEFORE generating so we never burn a
paid call on an obviously-misconfigured provider.
"""

from urllib.parse import urlsplit

import httpx

from . import config

# ---- provider specs -------------------------------------------------------

PROVIDERS = {
    "nvidia": {
        "label": "NVIDIA NIM (cloud)",
        "base_url_key": None,
        "base_url_default": "https://integrate.api.nvidia.com/v1",
        "key_name": "NVIDIA_API_KEY",
        "requires_key": True,
        "is_cloud": True,
        "extended_sampling": True,   # accepts top_k / repetition_penalty
        "default_model": "nemotron-ultra",
    },
    "ollama": {
        "label": "Ollama (local)",
        "base_url_key": "OLLAMA_HOST",
        "base_url_default": None,    # see ollama_url()
        "key_name": None,
        "requires_key": False,
        "is_cloud": False,
        "extended_sampling": False,
        "default_model": "qwen25-coder",   # dedicated local code model, best for build123d
    },
    "openai-compat": {
        "label": "OpenAI-compatible endpoint",
        "base_url_key": "OPENAI_BASE_URL",      # GARY_AI_URL and GARY_AI_KEY come before these two, see _names()
        "base_url_default": "http://localhost:8000/v1",
        "key_name": "OPENAI_API_KEY",
        "requires_key": False,   # local servers often need no key
        "is_cloud": True,        # but not when its address is this computer
        "extended_sampling": False,
        "default_model": "default",
    },
}

OWN = "openai-compat"
DEFAULT_PROVIDER = "nvidia"
DEFAULT_FALLBACK = "ollama"


def current():
    """The provider of a request that names none."""
    return config.get("GARY_PROVIDER") or (OWN if config.get("GARY_AI_URL") else DEFAULT_PROVIDER)


def _names(name):
    """The settings with the address and the key. They go in pairs: a key for OpenAI that lies around in the
    environment must not be sent to the address somebody typed in GaryCAD."""
    if name == OWN and config.get("GARY_AI_URL"):
        return "GARY_AI_URL", "GARY_AI_KEY"
    return PROVIDERS[name]["base_url_key"], PROVIDERS[name]["key_name"]


def address(text):
    """The address of a service as somebody typed it, with or without https:// and the last part of its path."""
    text = text.strip().rstrip("/").removesuffix("/chat/completions")
    bare = (urlsplit("//" + text).hostname or "").replace(".", "").isdigit()        # a number is a computer at home
    return text if "//" in text else f"{'http' if bare or _here('//' + text) else 'https'}://{text}"


def _here(url):
    host = urlsplit(url).hostname or ""
    return host in ("localhost", "::1", "0.0.0.0") or host.startswith("127.")


def provider_names():
    return list(PROVIDERS.keys())


def ollama_url():
    """Where Ollama answers. OLLAMA_HOST is Ollama's own setting and may be as short as "0.0.0.0"."""
    # Until 2026-12-23 the app saved the address under OLLAMA_BASE_URL, where nothing read it.
    text = (config.get("OLLAMA_HOST") or config.get("OLLAMA_BASE_URL") or "").strip().rstrip("/").removesuffix("/v1")
    bare = "//" not in text
    parts = urlsplit(f"http://{text}" if bare else text)
    host = "localhost" if parts.hostname in (None, "0.0.0.0", "::") else parts.hostname
    port = parts.port or (11434 if bare else None)      # raises ValueError for a port that is none
    return f"{parts.scheme}://{f'[{host}]' if ':' in host else host}{f':{port}' if port else ''}{parts.path}"


def _base_url(name, spec):
    if name == "ollama":
        return ollama_url() + "/v1"      # where it answers the way OpenAI does
    at = _names(name)[0]
    return address((config.get(at) if at else None) or spec["base_url_default"])


def resolve(name=None):
    """Return a fully resolved provider dict ready for the client."""
    name = name or current()
    if name not in PROVIDERS:
        raise ValueError(f"Unknown provider '{name}'. Available: {provider_names()}")
    spec = PROVIDERS[name]
    key_name = _names(name)[1]
    api_key = config.get(key_name) if key_name else None
    base_url = _base_url(name, spec)
    own_model = config.get("GARY_AI_MODEL") if name == OWN else None
    return {
        "name": name,
        "label": spec["label"],
        "base_url": base_url,
        "api_key": api_key,
        "requires_key": spec["requires_key"],
        "is_cloud": spec["is_cloud"] and not (name == OWN and _here(base_url)),
        "extended_sampling": spec["extended_sampling"],
        "default_model": own_model or config.get("GARY_MODEL") or spec["default_model"],
    }


def fallback_chain(primary=None):
    """Ordered list of providers to try: [primary, fallback...] deduped."""
    primary = primary or current()
    chain = [primary]
    fb = config.get("GARY_FALLBACK", DEFAULT_FALLBACK)
    if fb and fb.lower() not in ("off", "none", ""):
        for p in fb.split(","):
            p = p.strip()
            if p and p in PROVIDERS and p not in chain:
                chain.append(p)
    return chain


def ready(name, timeout=3.0):
    """Best-effort readiness WITHOUT running inference.

    Cloud (key-required): key present. Local: /v1/models reachable.
    Returns (ok: bool, reason: str).
    """
    prov = resolve(name)
    if prov["requires_key"] and not prov["api_key"]:
        return False, f"{prov['name']}: {PROVIDERS[name]['key_name']} not set"
    if prov["is_cloud"] and prov["requires_key"]:
        # Don't ping paid clouds (could cost / rate-limit); key presence is enough.
        return True, f"{prov['name']}: key present"
    if name == OWN and config.get("GARY_AI_URL"):
        if not config.get("GARY_AI_MODEL"):
            return False, f"{name}: GARY_AI_MODEL not set"
        if prov["is_cloud"]:
            return True, f"{name}: address and model present"
    # Local / keyless: confirm the endpoint answers a metadata call.
    try:
        headers = {}
        if prov["api_key"]:
            headers["Authorization"] = f"Bearer {prov['api_key']}"
        r = httpx.get(f"{prov['base_url']}/models", headers=headers, timeout=timeout)
        if 200 <= r.status_code < 300:
            return True, f"{prov['name']}: endpoint reachable"
        return False, f"{prov['name']}: endpoint HTTP {r.status_code}"
    except Exception as e:
        return False, f"{prov['name']}: unreachable ({type(e).__name__})"


def select_effective(requested=None):
    """First ready provider in the chain. Falls back to the primary so the
    caller gets a clear downstream error if nothing is ready. One that was asked for by
    name is the only one: words meant for this computer must not go to a cloud."""
    if requested:
        return requested, [ready(requested)[1]]
    chain = fallback_chain()
    reasons = []
    for name in chain:
        ok, why = ready(name)
        reasons.append(why)
        if ok:
            return name, reasons
    return chain[0], reasons


def status(timeout=3.0):
    """Snapshot of all providers for `config show` / the MCP status tool. `timeout` is how long a
    local provider may take to answer. `effective` is the one a request would go to now."""
    cur = current()
    out = {
        "current_provider": cur,
        "fallback_chain": fallback_chain(),
        "config_file": config.GARY_ENV,
        "providers": {},
    }
    for name, spec in PROVIDERS.items():
        ok, why = ready(name, timeout)
        entry = {
            "label": spec["label"],
            "ready": ok,
            "detail": why,
            "base_url": _base_url(name, spec),
        }
        if name == OWN:
            entry["model"] = config.get("GARY_AI_MODEL") or ""
        if key_name := _names(name)[1]:
            entry["key"] = config.mask(config.get(key_name))
            entry["key_source"] = config.source_of(key_name)
        out["providers"][name] = entry
    chain = out["fallback_chain"]
    out["effective"] = next((name for name in chain if out["providers"][name]["ready"]), chain[0])
    return out
