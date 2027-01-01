"""Run one MAC (Multi-Agent CAD) request. Executed by MAC's OWN interpreter, never GaryCAD's.

    ~/Desktop/FORMA/mac/.venv/bin/python nim/mac_driver.py "<request>" <base_url> '<models json>'

MAC (Pan-Chera/Multi-Agent-CAD, MIT, Tsinghua IEI Lab) is a 4-stage LangGraph pipeline on
build123d that benchmarked 116x fewer tokens than GaryCAD's upstream on the same parts. It lives
in its own venv because it drags aider-chat (numpy 1.26 pin) and langgraph<0.3 in, which would
downgrade GaryCAD's kernel numpy. Its configuration is module constants that nodes.py binds at
import time, so everything is patched onto `multi_agent_cad.config` BEFORE the graph imports.

Prints one line `MAC_RESULT {...}` with the STEP path, the code path and the iteration count.
Everything else it prints is MAC's own log, on stdout, for the caller to keep.
"""

from __future__ import annotations

import json
import os
import sys



def _configure_nodes(nodes, cfg, base_url: str) -> None:
    """Fail before the graph can send a request if MAC's private routing contract drifts."""
    patches = {
        "_DS_BASE_URL": base_url,
        "_SP_MODEL": cfg.SPEC_PLANNER_MODEL,
        "_ARCH_MODEL": cfg.ARCHITECT_MODEL,
        "_CODER_MODEL": cfg.CODER_MODEL,
        "_REPAIR_MODEL": cfg.REPAIR_MODEL,
        "_AIDER_MODEL_NAME": cfg.AIDER_MODEL,
        "_SPEC_PLANNER_KWARGS": {},
        "_ARCHITECT_KWARGS": {},
        "_CODER_KWARGS": {},
        "_REPAIR_KWARGS": {},
        "_CFG_CHECKPOINT_INPUT_TIMEOUT": 1,
        "_CFG_INTERVENTION_INPUT_TIMEOUT": 1,
    }
    missing = [name for name in (*patches, "_llm_client") if not hasattr(nodes, name)]
    if missing:
        raise RuntimeError(f"MAC routing contract changed; missing {missing}")
    for name, value in patches.items():
        setattr(nodes, name, value)
    # Creating the real client does not send a request. Check the endpoint consumed by
    # the client factory, not just the globals we assigned, and close it immediately.
    with nodes._llm_client() as client:
        if str(client.base_url).rstrip("/") != base_url.rstrip("/"):
            raise RuntimeError("MAC client endpoint disagrees with the requested provider")


def main(argv: list[str]) -> int:
    request, base_url, models_json = argv[1], argv[2], argv[3]
    models = json.loads(models_json)
    default = models.get("default", "nvidia/nemotron-3-super-120b-a12b")

    # The key. NVIDIA's endpoint is OpenAI-compatible, which is all MAC asks of DashScope.
    if not os.environ.get("DASHSCOPE_API_KEY"):
        os.environ["DASHSCOPE_API_KEY"] = os.environ.get("NVIDIA_API_KEY", "")

    import multi_agent_cad.config as cfg

    cfg.DS_BASE_URL = base_url
    cfg.USER_REQUEST = request
    for stage in ("SPEC_PLANNER", "ARCHITECT", "CODER", "REPAIR"):
        setattr(cfg, f"{stage}_MODEL", models.get(stage.lower(), default))
        # `extra_body: {enable_thinking: ...}` is a DashScope/Qwen switch; NIM does not know it.
        setattr(cfg, f"{stage}_KWARGS", {})
    cfg.AIDER_MODEL = f"openai/{models.get('coder', default)}"
    # No human at the checkpoint: fall through to "auto-iterate" at once.
    cfg.CHECKPOINT_INPUT_TIMEOUT = 1
    cfg.INTERVENTION_INPUT_TIMEOUT = 1

    from multi_agent_cad import graph, nodes

    # nodes.py binds every config value into its own module globals at import, and the
    # package import order already has it loaded by the time config is patched (measured
    # 2026-09-04: nodes._DS_BASE_URL still pointed at DashScope, 401 from Alibaba). The
    # globals are read at call time, so patch them where they are read.
    _configure_nodes(nodes, cfg, base_url)

    app = graph.build_graph()
    state = graph.get_default_initial_state(workflow_id="original")
    state["user_request"] = request
    final = app.invoke(state)
    err = final.get("error_type")
    result = {
        "step": final.get("current_step_path"),
        "stl": final.get("current_stl_path"),
        "iterations": final.get("iteration_count"),
        "cwd": os.getcwd(),
        "error_type": getattr(err, "value", err) if err is not None else None,
        "error_message": final.get("error_message") or final.get("error"),
        "nodes": [str(n) for n in (final.get("node_history") or [])][-12:],
        "execution_log": [str(e)[:300] for e in (final.get("execution_log") or [])][-8:],
    }
    print("MAC_RESULT " + json.dumps(result), flush=True)
    return 0 if result["step"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
