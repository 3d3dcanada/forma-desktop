"""GaryCAD MCP — codegen provider configuration tools.

Lets you see which code-generation lane is active (NVIDIA NIM cloud vs a local
model) and drop in API keys without leaving the assistant. Keys persist to
~/.config/3d3d/forma.env (chmod 600). Secret values are masked in responses.
"""

import json


def register_provider_tools(server, forma_root):

    @server.tool()
    def gary_provider_status() -> str:
        """Show the code-generation provider status: which lane is active
        (NVIDIA NIM cloud / local Ollama / OpenAI-compatible), the fallback
        chain, each provider's readiness, masked API keys, and locally
        available models. Use this to check what GaryCAD will use when you call
        gary_generate with a 'description' instead of 'code'.
        """
        try:
            from nim import providers, models
            st = providers.status()
            st["local_models"] = models.list_local_models()
            return json.dumps({"ok": True, "result": st}, indent=2)
        except Exception as e:
            return json.dumps({"ok": False, "errors": [f"{type(e).__name__}: {e}"]})

    @server.tool()
    def gary_set_key(name: str, value: str) -> str:
        """Persist a codegen config value to ~/.config/3d3d/forma.env (chmod 600).

        Use for API keys and provider selection, e.g.:
          name='NVIDIA_API_KEY',  value='nvapi-...'   (cloud key for when out of Claude credits)
          name='GARY_AI_URL',    value='https://openrouter.ai/api/v1'   (any service that speaks OpenAI's
                                 way: OpenAI, Claude, Gemini, OpenRouter, LM Studio. Set it before its key:
                                 a new address forgets the old key)
          name='GARY_AI_MODEL',  value='<the model's name there>'
          name='GARY_AI_KEY',    value='<the key for it>'
          name='GARY_PROVIDER',  value='ollama'      (default to a local running model)
          name='GARY_FALLBACK',  value='ollama'      (cloud -> local auto-fallback)
          name='OLLAMA_HOST',     value='http://localhost:11434'
          name='GARY_MODEL',     value='ora-coder'

        Args:
            name: Config/key name.
            value: Value to store.
        """
        try:
            from nim import config
            path = config.set_key(name, value)
            secretish = any(t in name.upper() for t in ("KEY", "TOKEN", "SECRET", "PASSWORD"))
            shown = config.mask(value) if secretish else value
            return json.dumps({
                "ok": True,
                "result": {"name": name, "value": shown, "stored_in": path},
            })
        except Exception as e:
            return json.dumps({"ok": False, "errors": [f"{type(e).__name__}: {e}"]})
