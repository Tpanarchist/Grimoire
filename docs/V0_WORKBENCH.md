# Grimoire V0 Workbench

The package is an executable workbench for the fixed grammar and semantic laws in
[`README.md`](../README.md). It targets regular-GIL CPython 3.13 and keeps demonstration behavior
in removable fixtures.

## Set up

```powershell
uv sync --python 3.13
uv run grimoire
```

Interactive commands:

```text
:load PATH.grim
:fixture NAME
:configure JSON | @PATH.json
:through STAGE|all
:inspect
:prepare [REQUIREMENT ...]
:perform [REQUIREMENT ...]
:show all|syntax|resolution|provenance|contracts|judgments|outcomes|changes|results|resources
:state
:export PATH.json
:reset
:quit
```

`:through` is always non-committing. Asking it to reach execution, observation, or local
commitment returns `StageRequiresPerformance`. Interactive `:perform` recomputes preparation; a
changed preparation must be displayed once and repeated unchanged before it is authorized.

## Source and case routes

```powershell
uv run grimoire fixtures/canonical_world/contains.grim
uv run grimoire inspect fixtures/canonical_world/contains.grim
uv run grimoire prepare fixtures/canonical_world/send.grim
uv run grimoire prepare fixtures/canonical_world/send.grim --planning-requirement audited
uv run grimoire perform fixtures/canonical_world/send.grim
uv run grimoire --case fixtures/canonical_world/success.case.json
```

Opening `grimoire FILE.grim` stops after checking and never performs effects. `perform` always runs
the mandatory execution → observation → conformance → commitment → trust accounting tail.

Strict JSON cases use `grimoire.workbench.case.v1`:

```json
{
  "schema_version": "grimoire.workbench.case.v1",
  "source": "receipt <- do messenger.send(message)",
  "fixture": "canonical_messenger",
  "fixture_options": {
    "actor_authority": ["deliver"],
    "message": "hello",
    "fault": "none",
    "resource_limits": {"delivery_work": 10}
  },
  "request": "perform",
  "through": null,
  "planning_requirements": []
}
```

`through` is invalid when `request` is `perform`.

## Demonstrated forms

```text
player.inventory.contains(key)
player.health <- player.health.subtract(10)
record.at(key)
receipt <- do messenger.send(message)
```

The unrelated alternate fixture uses the same generic registry and semantic transitions:

```python
from grimoire.boundary import FixtureRequest
from grimoire.fixtures import fixture_registry
from grimoire.pipeline import inspect_working

world = fixture_registry().load(
    FixtureRequest(
        fixture="alternate",
        fixture_options={"samples": [2, 3, 2], "marker": 2},
    )
)
report = inspect_working("garden.samples.measure(marker)", world)
```

## Quality gates

```powershell
uv run ruff format --check .
uv run ruff check .
uv run mypy
uv run coverage erase
uv run coverage run --branch -m pytest
uv run coverage report
uv build
```

The suite covers source evidence, meaning identity, context linking, typed resolution, explicit
realization planning, structured obligations, result/effect/resource conformance, immutable local
commitment, incomplete observation, safe host occurrences, visible trust disabling, deterministic
fingerprints, generic fixture loading, route equivalence, and all canonical causal outcomes. The
configured gate requires 100% statement and branch coverage.

Preparation fingerprints use a content-addressed source identifier and include caller planning
requirements and resource estimates, so materially different preparations cannot compare equal.
A requirement-aware preparation must be complete; it cannot be combined with `through`.
