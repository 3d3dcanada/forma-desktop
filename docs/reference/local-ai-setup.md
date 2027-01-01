# Local AI Setup — GaryCAD Fully Offline

## Prerequisites

- Ollama installed on your machine: https://ollama.com
- A GPU with enough VRAM for the recommended model (8 GB+ for 7B models)

## Recommended Model

| Model | Ollama tag | Approx VRAM | Notes |
|-------|-----------|-------------|-------|
| Qwen2.5-Coder | `qwen2.5-coder:7b` | ~8 GB | Best balance of speed and code quality for build123d |
| Qwen3-Coder | `qwen3-coder:7b` | ~8 GB | 2026 successor with longer context |
| DeepSeek-Coder | `deepseek-coder-v2-lite:16b` | ~12 GB | Better quality, needs 16 GB VRAM |

## Setup

1. Install Ollama and start the server:
   ```bash
   ollama serve
   ```

2. Pull the model:
   ```bash
   ollama pull qwen2.5-coder:7b
   ```

3. Verify it is available:
   ```bash
   ollama list
   ```

4. Configure GaryCAD to use the local provider:
   ```bash
   ./.venv/bin/python -m nim config set GARY_PROVIDER ollama
   ./.venv/bin/python -m nim config set GARY_MODEL qwen25-coder
   ```

5. Open the studio. Under Agent the local model is in the list, and `/forma/health` says `is_local: true`.

## Measured Performance

Eval run against `qwen2.5-coder:7b` with tuned prompts (25-prompt harness):
- Pass rate: ~10/25 (40%) — enough for simple boxes, brackets, and gaskets
- Average attempts to success: ~1.8
- Latency: ~6–18s per prompt (depends on part complexity)

**Honest assessment:** A 7B local model handles primitives, cylinders, plates, gasket frames, and simple brackets reliably. It struggles with multi-feature assemblies that need precise hole positioning, fillet ordering, or revolve profiles. Use it for exploration and simple parts; fall back to cloud (NVIDIA NIM) for complex mechanicals.

## Troubleshooting

- **Ollama unreachable**: make sure `ollama serve` is running. Check `OLLAMA_HOST` if not on localhost.
- **Model not found**: run `ollama list` to confirm the exact tag. Use `qwen25-coder` (fora alias) or `qwen2.5-coder:7b` (raw tag).
- **Poor quality / hallucinations**: make sure you pulled the coder variant, not the base chat variant. The prompt tuning in WO-08 strengthens the build123d rules and few-shot examples to compensate for small-model drift.
