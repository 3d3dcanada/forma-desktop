# forma_cad: the engine

Builds the parts and answers the studio, on this computer only.

```bash
GARY_CAD_PORT=4193 ./.venv/bin/python -m forma_cad.service      # then open http://127.0.0.1:4193/
./.venv/bin/python -m forma_cad.selfcheck
```

A project is one document, `projects/<name>/scene.json`: bodies, and each body a list of steps or a build123d script. Nothing is
baked: changing a number builds what comes after it again. The routes are in `docs/CONTRACT.md`,
and what each POST takes in `routes.py`. A POST needs the header `X-Forma-Client: forma-studio`.

| File | What it does |
|---|---|
| `service.py`, `routes.py` | the HTTP service, and the studio's pages |
| `document.py` | a project: its bodies, every change to it, undo, files in and out |
| `scene.py` | the steps of one body, played back into one shape |
| `ops.py`, `bevel.py`, `hollow.py`, `split.py`, `lettering.py` | cuts, joins, fillets, shells, splits, letters |
| `worker.py`, `stop.py` | builds in a process of its own, and ends one that is not wanted any more |
| `checks.py`, `printcheck.py`, `dfm.py`, `lint.py` | is it right to print |
| `step_in.py`, `mesh_in.py`, `exchange.py`, `step_out.py` | files in and out |
| `catalogue.py`, `templates.py` | every shape and tool, with its sizes |
| `kernel.py`, `light.py`, `occt.py` | loading OCCT and build123d, quickly, and what changed in OCCT 8 |
