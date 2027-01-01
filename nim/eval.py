"""GaryCAD NIM — Eval harness for generate loop.

Runs a fixed prompt set against a provider and reports pass rate +
per-prompt attempts-to-success. Pass = valid STEP with non-error inspection.

Run:
    ./.venv/bin/python -m nim.eval [provider_name]
    ./.venv/bin/python -m nim.eval ollama

WO-131 adds the external benchmarks, which are what let GaryCAD be compared to anything but
itself (see nim/bench.py):
    ./.venv/bin/python -m nim.eval --bench cadgenbench [--limit N] [--provider P] [--model M]
    ./.venv/bin/python -m nim.eval --bench cadcoder-sample 20 [--provider P]
"""

import json
import os
import sys
import time

from . import providers
from .generate import generate_from_description


EVAL_PROMPTS = [
    ("easy",   "A 20x20x20 mm cube."),
    ("easy",   "A 40x30x12 mm rectangular plate with two 5 mm through-holes."),
    ("easy",   "A 20 mm diameter solid cylinder, 10 mm tall."),
    ("easy",   "A flat rectangular gasket frame: outer 60x40 mm, inner 40x20 mm, 2 mm thick."),
    ("easy",   "A 44 mm diameter disc wheel, 8 mm wide, with a 4.35 mm center bore."),
    ("easy",   "A 100x60x20 mm block with four 8 mm through-holes arranged in a 70x40 mm rectangle."),
    ("medium", "A tube with 8 mm outer diameter, 40 mm length, and 4.3 mm through-bore."),
    ("medium", "A general triangular gusset with vertices (0,0), (0,14), (10,0), extruded 8 mm wide, with a 6 mm hole at (0,9) and an open-top notch."),
    ("medium", "A round disc, 16 mm diameter, 10 mm thick, with an elliptical swept groove around its perimeter and three 4 mm drilled holes."),
    ("medium", "A L-bracket with a 60x40 mm base plate and a 60x30 mm wall plate, 5 mm thick, with two 5 mm mounting holes and 2 mm fillets on vertical edges."),
    ("medium", "A 220x140x4 mm baseplate with a 30 mm pitch grid of 16 mm blind socket holes and 0.4 mm chamfers on each hole entry."),
    ("medium", "A block 20x20x6 mm with a blind pocket for a 6 mm diameter, 2 mm thick disc magnet, opening from the top face."),
    ("hard",   "A curved half-cylinder section: cylinder radius 30 mm intersected with a 40x60 mm half-box on the +Y side."),
    ("hard",   "A marine light bezel: outer diameter 84 mm tapering to 80 mm over 12 mm height, 2 mm wall, 50.8 mm central bore, and three 5 mm snap bumps on the inner wall."),
    ("hard",   "A junction box body with a curved outer shell, hollow cavity, gasket lip frame, four triangular screw bosses, and four blind screw holes."),
    ("hard",   "A click-together axle: 4 mm shaft, 44 mm span, with snap tips at each end containing a bulb, tapered lead-in, and lengthwise slot."),
    ("hard",   "A track segment 60x56 mm with two 10 mm wide rail grooves cut 4 mm deep."),
    ("hard",   "A beam coupling with two 10 mm diameter bores and a 20 mm overall length."),
    ("hard",   "A piano hinge segment, 100 mm long, 12 mm wide, with 2 mm leaf thickness and 3 mm pin diameter."),
    ("hard",   "A tapered bushing: 30 mm outer diameter at base, 20 mm at top, 15 mm tall, 10 mm bore, with a 2 mm wide flat set screw slot on the side."),
    ("hard",   "A linear actuator envelope: 50 mm stroke, 40 mm diameter body with end caps and mounting lugs."),
    ("hard",   "A quarter-turn latch with a 30 mm cam and two 5 mm screw holes."),
    ("hard",   "A rectangular frame bracket: 80x50x8 mm with reinforcing ribs and 4 mounting holes, 3 mm fillets."),
    ("hard",   "An anti-rotation shaft collar: split clamp with two M4 socket head cap screw holes and a 10 mm bore."),
    ("hard",   "A universal joint yoke: 20 mm bore diameter, 36 mm width, with two 6 mm parallel pin holes and a 10 mm deep center slot."),
]


def _inspection_ok(inspection):
    if inspection is None:
        return False
    if isinstance(inspection, dict):
        if inspection.get("error"):
            return False
        if "result" in inspection and inspection["result"].get("error"):
            return False
    return True


def _flag(argv, name, default=None):
    return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else default


def main():
    forma_root = os.environ.get("GARY_ROOT", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    project_dir = os.path.join(forma_root, "projects", "_eval")
    os.makedirs(project_dir, exist_ok=True)

    argv = sys.argv[1:]
    bench = _flag(argv, "--bench")
    if bench:
        from . import bench as benchmod

        provider = _flag(argv, "--provider")
        model = _flag(argv, "--model")
        limit = _flag(argv, "--limit")
        if bench == "cadgenbench":
            report = benchmod.run_cadgenbench(forma_root, provider, model,
                                              int(limit) if limit else None)
        elif bench == "cadcoder-sample":
            n = argv[argv.index("--bench") + 2] if len(argv) > argv.index("--bench") + 2 else "20"
            n = int(n) if str(n).isdigit() else 20
            report = benchmod.run_cadcoder_sample(forma_root, n, provider, model)
        else:
            print(f"unknown bench {bench!r} (cadgenbench | cadcoder-sample)", file=sys.stderr)
            return 2
        if "error" in report:
            print(report["error"], file=sys.stderr)
            return 1
        summary = {k: v for k, v in report.items() if k != "results"}
        print("\n" + json.dumps(summary, indent=2))
        return 0

    # WO-133: the house prompts take the same --provider / --model flags the benches do, so a
    # local model can be measured on them without editing this file.
    requested = _flag(argv, "--provider") or (argv[0] if argv and not argv[0].startswith("-")
                                              else None)
    model_name = _flag(argv, "--model")
    prov = providers.resolve(requested)
    print(f"Evaluating provider: {prov['label']} ({prov['name']})")
    sys.stdout.flush()

    results = []
    passed = 0
    for i, (difficulty, prompt) in enumerate(EVAL_PROMPTS, 1):
        filename = f"eval_{i:03d}.py"
        t0 = time.time()
        try:
            result = generate_from_description(
                description=prompt,
                project_dir=project_dir,
                filename=filename,
                forma_root=forma_root,
                provider=prov["name"],
                model_name=model_name,
            )
            elapsed = time.time() - t0
            ok = result.get("ok", False)
            attempts = result.get("attempts", 0)
            inspection = result.get("inspection")
            valid = ok and _inspection_ok(inspection)
            if valid:
                passed += 1
                st = "PASS"
            elif ok:
                st = "NO_INSPECT"
            else:
                st = "FAIL"
            results.append({
                "id": i,
                "difficulty": difficulty,
                "prompt": prompt,
                "status": st,
                "ok": ok,
                "attempts": attempts,
                "provider": result.get("provider"),
                "time_s": round(elapsed, 2),
            })
            print(f"  [{st:9s}] {difficulty:8s} attempts={attempts} {elapsed:5.1f}s — {prompt[:65]}")
        except Exception as e:
            elapsed = time.time() - t0
            results.append({
                "id": i,
                "difficulty": difficulty,
                "prompt": prompt,
                "status": "CRASH",
                "ok": False,
                "attempts": 0,
                "error": str(e),
                "time_s": round(elapsed, 2),
            })
            print(f"  [CRASH]    {difficulty:8s} {elapsed:5.1f}s — {prompt[:65]}: {e}")
        sys.stdout.flush()

    total = len(EVAL_PROMPTS)
    rate = passed / total if total else 0.0
    print(f"\n{'='*60}")
    print(f"Provider: {prov['label']}")
    print(f"Result:   {passed}/{total} passed ({rate*100:.0f}%)")
    for r in results:
        print(f"  {r['id']:2d}. [{r['status']:9s}] {r['difficulty']:8s} attempts={r.get('attempts',0)} {r['prompt'][:65]}")
    sys.stdout.flush()

    report = {
        "provider": prov["label"],
        "provider_name": prov["name"],
        "model": model_name or prov.get("default_model"),
        "seconds": round(sum(r["time_s"] for r in results), 1),
        "total": total,
        "passed": passed,
        "rate": round(rate, 4),
        "results": results,
    }
    report_path = os.path.join(project_dir, "eval_report.json")
    with open(report_path, "w") as f:
        json.dump(report, f, indent=2)
    # and beside the benchmark runs, so one directory carries every score
    from . import bench as benchmod
    keep = benchmod._results_path("house", f"{prov['name']}-{(model_name or 'default')}"
                                 .replace(":", "_").replace("/", "_"))
    with open(keep, "w") as f:
        json.dump(report, f, indent=2)
    print(f"\nReport: {report_path}\n         {keep}")
    return 0 if rate >= 0.3 else 1


if __name__ == "__main__":
    raise SystemExit(main())
