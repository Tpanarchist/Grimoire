# Grimoire V0 Workbench

The V0 package is an executable semantic workbench for the fixed grammar and laws in
[`README.md`](../README.md). It targets regular-GIL CPython 3.13 and keeps canonical behavior in
ordinary fixtures rather than in the parser, resolver, evaluator, or appraiser.

## Set up

```powershell
uv sync --python 3.13
uv run grimoire
```

The interactive commands are:

```text
:load PATH.grim
:scenario success|denied|refused|failed|partial
:through STAGE|all
:show all|syntax|resolutions|provenance|contracts|judgments|outcomes|changes|results|cost
:state
:export PATH.json
:reset
:quit
```

`:through` stops after a reachable stage. If the requested stage does not apply to the selected
branch, the completed report explains that fact and does not manufacture an empty stage artifact.

## Run source and cases

```powershell
uv run grimoire fixtures/canonical_world/contains.grim
uv run grimoire fixtures/canonical_world/subtract.grim
uv run grimoire fixtures/canonical_world/map_at.grim
uv run grimoire fixtures/canonical_world/send.grim --scenario partial
uv run grimoire --case fixtures/canonical_world/success.case.json
```

All three routes—interactive source, `.grim` files, and strict JSON cases—call the same
`run_pipeline` function.

## Demonstrated forms

```text
player.inventory.contains(key)
player.health <- player.health.subtract(10)
record.at(key)
receipt <- do messenger.send(message)
```

The unrelated alternate fixture demonstrates the same kernel without canonical names:

```python
from grimoire.fixtures import load_alternate_world
from grimoire.pipeline import run_pipeline

report = run_pipeline("garden.samples.measure(marker)", load_alternate_world())
```

## Quality gates

```powershell
uv run ruff format --check src tests
uv run ruff check src tests
uv run mypy src tests
uv run coverage run -m pytest
uv run coverage report
uv build
```

The conformance suite covers parser round trips, formatting idempotence, context-order
independence, explicit left-fold resolution, immutable evaluation and replacement, branch-stage
separation, fixture independence, all five Messenger scenarios, and route equivalence.
