"""A part that was drawn, brought in or made of triangles, changed in words: a model answers with a short list of steps.

nim/edit.py does the same for a part that is a script. The list goes through forma_cad/hands.py, so what the model does
stands among the steps of the person, as one undo step.
"""
import json

from forma_cad import stop
from forma_cad.errors import OpError
from forma_cad.hands import GUIDE

from . import providers
from .client import chat

TRIES = 3
SYSTEM = f"""You change a part in a CAD program by steps, as a person does with the mouse. Change only what is asked.
Answer with one JSON object and nothing else: {{"steps": [...]}}. If it cannot be done with steps, answer {{"cannot": "why, in one plain sentence"}}.

{GUIDE}

Use only ids that stand in what you are told about the part.
Example, "make the hole 8 mm": {{"steps": [{{"do": "change", "step": "hole_002", "params": {{"diameter": 8}}}}]}}
Example, "a 5 mm hole in the middle of the top": {{"steps": [{{"do": "add", "type": "hole", "params": {{"diameter": 5, "depth": 0}}, "on": ["f6"]}}]}}
Example, "make it 120 mm wide", a part of triangles: {{"steps": [{{"do": "add", "type": "resize", "params": {{"size": [120, null, null]}}}}]}}"""


def _answer(text: str) -> dict:
    """The JSON object in an answer, with or without words and fences around it."""
    start = text.find("{")
    if start < 0:
        raise ValueError("there is no JSON object in it")
    found = json.JSONDecoder().raw_decode(text[start:])[0]
    if not isinstance(found.get("steps"), list) and not isinstance(found.get("cannot"), str):
        raise ValueError('it needs "steps", a list, or "cannot"')
    return found


def steps_from_words(instruction: str, about: str, apply, model_name=None, provider=None) -> dict:
    """`apply` makes the steps, all or none. {ok, done, attempts} or {ok: False, error, attempts}."""
    provider, _ = providers.select_effective(provider)
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": f"{about}\n\nCHANGE REQUESTED: {instruction}"}]
    error = ""
    for attempt in range(1, TRIES + 1):
        stop.say("the model is at work" if attempt == 1 else f"the model is mending it, try {attempt} of {TRIES}")
        said = chat(messages, model_name=model_name, provider=provider, temperature=0.2)
        try:
            found = _answer(said)
            if "steps" not in found:
                return {"ok": False, "cannot": found["cannot"][:300], "attempts": attempt}
            stop.check()
            return {"ok": True, "done": apply(found["steps"]), "attempts": attempt}
        except (OpError, ValueError, TypeError, KeyError, AttributeError) as wrong:      # the last three: a list of another form
            if getattr(wrong, "kind", "") == "conflict":
                raise
            error = ". ".join(filter(None, (str(wrong), getattr(wrong, "hint", None))))
        messages += [{"role": "assistant", "content": said}, {"role": "user", "content": f"That did not work: {error}. Nothing was changed. Answer with the whole corrected JSON object."}]
    return {"ok": False, "error": error, "attempts": TRIES}
