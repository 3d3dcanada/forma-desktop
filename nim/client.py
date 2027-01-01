"""GaryCAD codegen — chat client (provider-aware).

Speaks OpenAI /v1/chat/completions to whichever provider is selected: NVIDIA NIM (cloud)
or any OpenAI-compatible endpoint. Ollama (local) is spoken to in its own way.
"""

import json
import socket
import sys
import time
from urllib.parse import urlsplit

import httpx

from forma_cad import stop

from . import models, providers

MAX_REQUESTS_PER_MINUTE = 40
_request_times: list[float] = []

# Capacity and gateway blips worth a second try; everything else is a real answer.
_RETRY_STATUSES = frozenset({429, 502, 503, 504})
_RETRY_BACKOFF_S: tuple[float, ...] = (10.0, 20.0, 30.0)
ANSWER_S = 600       # a big model on a small machine takes minutes
CONNECT_S = 15
# GaryCAD's instructions are 5,800 tokens, and Ollama allows 4,096 for everything together on a computer without a big
# graphics card: it refused each request. Only its own route takes a wish for more. A model that has less gets less.
OLLAMA_ROOM = 16384
# Tests swap this for a client built on httpx.MockTransport.
_client_factory = httpx.Client


class ProviderError(RuntimeError):
    """A provider can't be used (no key, unreachable, HTTP error). The message is for a log or an
    agent; `plain` says the same to a person, and `hint` what to do about it."""

    def __init__(self, message: str, plain: str = "", hint: str = ""):
        super().__init__(message)
        self.plain, self.hint = plain or message, hint


def _name(prov: dict) -> str:
    return {"nvidia": "NVIDIA", "ollama": "Ollama"}.get(prov["name"]) \
        or (urlsplit(prov["base_url"]).hostname if prov["is_cloud"] else None) or "The model server"


def _refused(prov: dict, model_id: str, status: int, body: str) -> ProviderError:
    name, later = _name(prov), "Wait a minute and try again."
    if status in (401, 403):
        plain, hint = f"{name} did not accept the key", "Save the key again under Models."
    elif status in (404, 410):
        plain, hint = f"{name} has no model called {model_id}", \
            f"Get it with: ollama pull {model_id}" if prov["name"] == "ollama" else "Take another model."
    elif status == 429:
        plain, hint = f"{name} has too many requests just now", later
    elif status >= 500:
        plain, hint = f"{name} has a problem of its own (error {status})", later
    else:
        try:
            told = json.loads(body)["error"]
            told = told["message"] if isinstance(told, dict) else str(told)
        except (ValueError, LookupError, TypeError):
            told = f"error {status}"
        plain, hint = f"{name} refused the request: {told[:200]}", "Take another model."
    return ProviderError(f"{prov['label']} HTTP {status} for model '{model_id}': {body[:300]}", plain, hint)


def _unreachable(prov: dict, error: Exception) -> ProviderError:
    name = _name(prov)
    if isinstance(error, httpx.ReadTimeout):
        plain, hint = f"{name} took longer than {ANSWER_S // 60} minutes", "Ask for less at once, or take a smaller model."
    else:
        plain, hint = f"{name} does not answer", "Look at the internet connection." if prov["is_cloud"] and prov["requires_key"] \
            else f"Start it, or look at its address: {prov['base_url'].removesuffix('/v1')}"
    return ProviderError(f"{prov['label']} request failed: {type(error).__name__}: {error}", plain, hint)


class _Lines:
    """The connections of one request, so that it can be hung up on while it waits for its answer. Closing
    the client from another thread would leave the waiting one where it is; shutting its socket wakes it."""

    def __init__(self):
        self.sockets = []

    def __call__(self, event: str, info: dict) -> None:       # httpcore tells every step it takes
        stream = info.get("return_value")
        if event.endswith((".connect_tcp.complete", ".start_tls.complete")) and stream is not None:
            self.sockets.append(stream.get_extra_info("socket"))
            stop.check()

    def hang_up(self) -> None:
        for one in self.sockets:
            try:
                one.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def _to_ollama(payload: dict) -> dict:
    """The same request the way Ollama's /api/chat takes it."""
    messages = []
    for message in payload["messages"]:
        parts = message["content"] if isinstance(message["content"], list) else [{"type": "text", "text": message["content"]}]
        pictures = [part["image_url"]["url"].split(",", 1)[-1] for part in parts if part["type"] == "image_url"]
        messages.append({"role": message["role"], "content": "".join(part["text"] for part in parts if part["type"] == "text"),
                         **({"images": pictures} if pictures else {})})
    # Half of the room for the answer: a model that thinks first needs more than the code takes.
    return {"model": payload["model"], "messages": messages,
            "options": {"num_ctx": OLLAMA_ROOM, "num_predict": OLLAMA_ROOM // 2,
                        "temperature": payload["temperature"], "top_p": payload["top_p"]}}


def _from_ollama(response) -> tuple[str, dict]:
    """The answer, piece by piece as it is written. So a slow computer may take its time, and one can see it get on."""
    text, said, usage = "", time.monotonic(), {}
    for line in response.iter_lines():
        piece = json.loads(line)
        if piece.get("error"):
            raise ProviderError(f"Ollama stopped: {piece['error']}", f"Ollama stopped: {str(piece['error'])[:200]}", "Take another model, or a smaller one.")
        text += piece["message"].get("content") or ""
        if time.monotonic() - said > 1:
            said, lines = time.monotonic(), text.strip().count("\n") + 1
            stop.say(f"the model has written {lines} line{'s'[:lines > 1]}" if text.strip() else "the model is thinking")
        if piece.get("done"):
            usage = {"prompt_tokens": piece.get("prompt_eval_count"), "completion_tokens": piece.get("eval_count")}
    return text, usage


def _rate_limit():
    now = time.time()
    _request_times[:] = [t for t in _request_times if now - t < 60]
    if len(_request_times) >= MAX_REQUESTS_PER_MINUTE:
        wait = 60 - (now - _request_times[0])
        if wait > 0:
            stop.wait(wait)
    _request_times.append(time.time())


# WO-131: what the loop actually costs. The OpenAI-shaped response carries `usage`, and
# nothing was reading it, so "we can't keep burning tokens like this" had no number behind it.
# Per-process counters; the eval harness snapshots them around each fixture.
TOKENS: dict = {"calls": 0, "prompt": 0, "completion": 0, "total": 0, "byModel": {}}


def _record_tokens(provider: str, model_id: str, usage) -> None:
    if not isinstance(usage, dict):
        TOKENS["calls"] += 1
        return
    p = int(usage.get("prompt_tokens") or 0)
    c = int(usage.get("completion_tokens") or 0)
    TOKENS["calls"] += 1
    TOKENS["prompt"] += p
    TOKENS["completion"] += c
    TOKENS["total"] += int(usage.get("total_tokens") or (p + c))
    row = TOKENS["byModel"].setdefault(f"{provider}:{model_id}",
                                       {"calls": 0, "prompt": 0, "completion": 0})
    row["calls"] += 1
    row["prompt"] += p
    row["completion"] += c


def token_snapshot() -> dict:
    return {"calls": TOKENS["calls"], "prompt": TOKENS["prompt"],
            "completion": TOKENS["completion"], "total": TOKENS["total"]}


def tokens_since(before: dict) -> dict:
    now = token_snapshot()
    return {k: now[k] - before.get(k, 0) for k in now}


def chat(
    messages: list[dict],
    model_name: str | None = None,
    provider: str | None = None,
    temperature: float = 0.7,
    max_tokens: int = 4096,
    top_p: float = 0.8,
    top_k: int = 20,
    repetition_penalty: float = 1.05,
) -> str:
    prov = providers.resolve(provider)

    if prov["requires_key"] and not prov["api_key"]:
        key_name = providers.PROVIDERS[prov["name"]]["key_name"]
        raise ProviderError(
            f"{prov['label']} needs {key_name}. "
            f"Set it with: python -m nim config set {key_name} <value>",
            f"{_name(prov)} needs a key", "Save it under Models."
        )

    model_id = models.resolve_model_id(model_name or prov["default_model"], prov["name"])
    if not model_id:
        raise ProviderError(f"No model resolved for provider '{prov['name']}'.")

    payload = {"model": model_id, "messages": messages}
    # Newer models of OpenAI and Claude refuse a request that sets any of these, and each service has a fitting default.
    if prov["name"] != providers.OWN:
        payload.update(temperature=temperature, max_tokens=max_tokens, top_p=top_p)
    # top_k / repetition_penalty are NVIDIA extensions; OpenAI/Ollama reject them.
    if prov["extended_sampling"]:
        payload["top_k"] = top_k
        payload["repetition_penalty"] = repetition_penalty

    headers = {"Content-Type": "application/json"}
    if prov["api_key"]:
        headers["Authorization"] = f"Bearer {prov['api_key']}"

    if prov["is_cloud"]:
        _rate_limit()

    # Transport retry (WO-115). NVIDIA answers 503 "Service temporarily overloaded" under load
    # often enough that it hit twice in one afternoon on 2026-09-04, and the Ultra lane gave
    # 3 of 4 raw calls a 503 that evening. Before this, one 503 cost a whole repair attempt,
    # or the whole generate. A capacity blip is not a verdict on the code, so the same request
    # goes again after a pause. Anything that is not capacity (400, 401, 404, 410) raises at
    # once, because retrying a dead model id only wastes the caller's time.
    last_error: ProviderError | None = None
    lines = _Lines()
    for attempt, pause in enumerate(_RETRY_BACKOFF_S + (None,)):
        try:
            with stop.during(lines.hang_up), \
                 _client_factory(base_url=prov["base_url"].removesuffix("/v1") if prov["name"] == "ollama" else prov["base_url"], headers=headers, timeout=httpx.Timeout(ANSWER_S, connect=CONNECT_S)) as client:
                if prov["name"] == "ollama":
                    with client.stream("POST", "/api/chat", json=_to_ollama(payload), extensions={"trace": lines}) as response:
                        if response.is_error:
                            response.read()
                        response.raise_for_status()
                        text, usage = _from_ollama(response)
                else:
                    response = client.post("/chat/completions", json=payload, extensions={"trace": lines})
                    response.raise_for_status()
                    data = response.json()
                    text, usage = data["choices"][0]["message"]["content"] or "", data.get("usage")
                _record_tokens(prov["name"], model_id, usage)
                return text
        except httpx.HTTPStatusError as e:
            status = e.response.status_code
            last_error = _refused(prov, model_id, status, e.response.text)
            last_error.__cause__ = e
            if status not in _RETRY_STATUSES or pause is None:
                raise last_error
        except (httpx.ConnectError, httpx.RemoteProtocolError, httpx.ReadError) as e:
            last_error = _unreachable(prov, e)
            last_error.__cause__ = e
            # A server on this computer that is not there will not be there in a minute either.
            if pause is None or isinstance(e, httpx.ConnectError) and not prov["is_cloud"]:
                raise last_error
        except httpx.HTTPError as e:
            raise _unreachable(prov, e) from e
        except (ValueError, LookupError, TypeError, AttributeError) as e:
            raise ProviderError(f"{prov['label']} answered with something that is no chat reply: {e!r}",
                                f"{_name(prov)} answered with something that is no reply", "Look at its address.") from e
        print(f"[nim] {last_error}; retry {attempt + 1}/{len(_RETRY_BACKOFF_S)} in {pause}s", file=sys.stderr)
        stop.say(f"{last_error.plain}, trying again in {pause:g} s")
        stop.wait(pause)
    raise last_error  # unreachable: the final pass either returns or raises above
