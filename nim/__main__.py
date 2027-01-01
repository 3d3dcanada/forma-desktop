"""GaryCAD codegen -- CLI entry point.

Generate:
    python -m nim "50mm calibration cube with 5mm holes on each face"
    python -m nim "waterproof junction box" --model nemotron-ultra
    python -m nim "simple bracket" --provider ollama --model ora-coder
    python -m nim "bracket" --project test --filename bracket.py
    python -m nim --list-models

Configure providers / keys (persisted to ~/.config/3d3d/forma.env, chmod 600):
    python -m nim config show
    python -m nim config set NVIDIA_API_KEY nvapi-xxxxx
    python -m nim config set GARY_PROVIDER ollama
    python -m nim config set GARY_FALLBACK ollama
    python -m nim config path
"""

import argparse
import json
import os
import sys

from . import config, models, providers
from .generate import generate_from_description, _extract_python


def _cmd_config(argv):
    parser = argparse.ArgumentParser(prog="nim config")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("show", help="Show provider status, keys (masked), config file")
    sub.add_parser("path", help="Print the config file path")
    p_set = sub.add_parser("set", help="Set a key (e.g. NVIDIA_API_KEY, GARY_PROVIDER)")
    p_set.add_argument("name")
    p_set.add_argument("value")
    args = parser.parse_args(argv)

    if args.action == "path":
        print(config.GARY_ENV)
        return

    if args.action == "set":
        name = args.name
        # Allow `config set NAME=value` too.
        value = args.value
        if "=" in name and value == "":
            name, _, value = name.partition("=")
        path = config.set_key(name, value)
        shown = config.mask(value) if "KEY" in name or "TOKEN" in name or "SECRET" in name else value
        print(f"Set {name} = {shown}")
        print(f"  -> {path}")
        return

    # show
    st = providers.status()
    print(f"Current provider : {st['current_provider']}")
    print(f"Fallback chain   : {' -> '.join(st['fallback_chain'])}")
    print(f"Config file      : {st['config_file']}")
    print()
    for name, p in st["providers"].items():
        mark = "READY" if p["ready"] else "----"
        print(f"  [{mark:5}] {name:13} {p['label']}")
        print(f"           {p['detail']}")
        print(f"           endpoint: {p['base_url']}")
        if "key" in p:
            src = p.get("key_source") or "not set"
            print(f"           key: {p['key']}  (source: {src})")
    local = models.list_local_models()
    if local:
        print()
        print(f"  Local models available: {', '.join(local)}")


def _cmd_generate(argv):
    parser = argparse.ArgumentParser(
        prog="nim", description="Generate build123d Python from natural language"
    )
    parser.add_argument("description", nargs="?", default="", help="Natural language part description")
    parser.add_argument(
        "--provider", default=None,
        help=f"Provider override ({', '.join(providers.provider_names())}). "
             f"Default from GARY_PROVIDER, then auto-fallback.",
    )
    parser.add_argument(
        "--model", default=None,
        help="Model name. NVIDIA: " + ", ".join(models.list_models().keys())
             + ". Local: pass an Ollama tag or alias (ora-coder, ora-deep, ...).",
    )
    parser.add_argument("--project", default="nim-gen", help="Project name (default: nim-gen)")
    parser.add_argument("--filename", default="part.py", help="Output filename (default: part.py)")
    parser.add_argument("--list-models", action="store_true", help="List available models and exit")
    parser.add_argument("--code-only", action="store_true", help="Print generated code only, no STEP generation")
    parser.add_argument("--expect", default="",
                        help='Target from the spec as JSON, e.g. \'{"bbox":[40,40,40],"volume":60858.4}\'; '
                             'the finished part is measured against it and a mismatch is fed back to the model')
    args = parser.parse_args(argv)

    if args.list_models:
        print("NVIDIA NIM (cloud):")
        for name, label in models.list_models().items():
            marker = " (default)" if name == models.DEFAULT_MODEL else ""
            print(f"  {name}{marker}: {label}")
        local = models.list_local_models()
        print("\nLocal (Ollama):")
        if local:
            for m in local:
                print(f"  {m}")
        else:
            print("  (Ollama not reachable -- start it to use local models)")
        return

    if not args.description:
        parser.error("description is required (unless using --list-models)")

    # nim/__main__.py -> nim/ -> repo root. A third dirname() lands on ~/Desktop/FORMA, which
    # made every CLI run die on FileNotFoundError for <root>/.venv/bin/python. The MCP surface
    # computes its own root and was never affected, which is why this stayed hidden.
    forma_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    expected = _parse_expect(parser, args.expect)
    try:
        from forma_mcp.tools._names import safe_project, generation_paths
        args.project = safe_project(forma_root, args.project)
        generation_paths(os.path.join(forma_root, "projects", args.project), args.filename)
    except ValueError as e:
        parser.error(str(e))
    project_dir = os.path.join(forma_root, "projects", args.project)
    os.makedirs(project_dir, exist_ok=True)

    if args.provider == "mac":
        # WO-120: not a chat provider; a whole pipeline in its own venv. Checked here so the
        # provider probe below does not reject the name.
        from .mac import available as _mac_available
        _mac_ok, _mac_why = _mac_available()
        if not _mac_ok:
            print(f"MAC lane unavailable: {_mac_why}", file=sys.stderr)
            sys.exit(1)
        effective, probe = "mac", []
    else:
        effective, probe = providers.select_effective(args.provider)
    ok, why = (True, "") if effective == "mac" else providers.ready(effective)
    if not ok:
        print("No usable codegen provider:", file=sys.stderr)
        for r in probe:
            print(f"  - {r}", file=sys.stderr)
        print("\nSet one up:  python -m nim config set NVIDIA_API_KEY <key>", file=sys.stderr)
        print("        or:  start Ollama and `python -m nim config set GARY_PROVIDER ollama`", file=sys.stderr)
        sys.exit(1)

    print(f"Provider: {effective}")
    if effective == "mac":
        from .mac import DEFAULT_MODELS as _mac_models
        print(f"Model: {args.model or _mac_models['default']} (every MAC stage)")
    else:
        print(f"Model: {args.model or providers.resolve(effective)['default_model']}")
    print(f"Generating: {args.description}")
    print(f"Project: {args.project}/{args.filename}")
    print("---")

    if args.code_only:
        from .client import chat
        from .prompts import build_system_prompt, for_model
        system = for_model(build_system_prompt(args.description), effective)
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": args.description},
        ]
        code = chat(messages, model_name=args.model, provider=effective)
        print(_extract_python(code))
        return

    result = generate_from_description(
        description=args.description,
        project_dir=project_dir,
        filename=args.filename,
        forma_root=forma_root,
        model_name=args.model,
        provider=args.provider,
        expected=expected,
    )

    if result["ok"]:
        print(f"Generated in {result['attempts']} attempt(s) via {result.get('provider')}")
        print(f"STEP: {result['step_path']}")
        print(f"Source: {os.path.join(project_dir, args.filename)}")
        if result.get("inspection"):
            insp = result["inspection"]
            if isinstance(insp, dict) and "tokens" in insp:
                t = insp["tokens"][0]
                s = t.get("summary", {})
                print(f"Geometry: {s.get('faceCount')} faces, {s.get('edgeCount')} edges")
        m = result.get("measured")
        if m:
            print(f"Measured: {m['size'][0]:g} x {m['size'][1]:g} x {m['size'][2]:g} mm, volume {m['volume']:.2f} mm3")
        if result.get("expected"):
            print(f"Target:   {result['expected']}  ->  assertion {result.get('assertion')}")
    else:
        print(f"FAILED: {result.get('errors', ['unknown'])}", file=sys.stderr)
        if result.get("measured"):
            m = result["measured"]
            print(f"Last measured: {m['size']} mm, volume {m['volume']:.2f} mm3 (target {result.get('expected')})", file=sys.stderr)
        if result.get("code"):
            code_path = os.path.join(project_dir, args.filename)
            print(f"Last attempt saved to: {code_path}", file=sys.stderr)
        sys.exit(1)


def _parse_expect(parser, text):
    if not text:
        return None
    try:
        from .measure import validate_expected
        expected = json.loads(text)
        validate_expected(expected)
        return expected
    except ValueError as e:
        parser.error(f"invalid --expect: {e}")


def main():
    argv = sys.argv[1:]
    if argv and argv[0] == "config":
        _cmd_config(argv[1:])
    else:
        _cmd_generate(argv)


if __name__ == "__main__":
    main()
