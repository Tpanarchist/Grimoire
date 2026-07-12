from __future__ import annotations

import ast
import json
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import cast

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from grimoire.boundary import CASE_SCHEMA_VERSION
from grimoire.fixtures import load_alternate_world, load_canonical_world
from grimoire.model import (
    Absent,
    ActionSucceeded,
    Admitted,
    Denied,
    IntegerValue,
    LocalChange,
    LogicValue,
    MessengerState,
    Name,
    ObjectValue,
    OperationalFailure,
    PartialCompletion,
    PipelineReport,
    ReceiptValue,
    Refused,
    ResolvedAction,
    ResolvedOperation,
    StageKind,
    SystemChange,
    TextValue,
    ValueProduced,
)
from grimoire.pipeline import Reported, run_pipeline
from grimoire.resolution import (
    CheckedForm,
    ResolvedActionForm,
    ResolvedExpressionForm,
    ResolvedUpdateForm,
)
from grimoire.workbench import execute_case_file, execute_source_file
from grimoire.world import RuntimeWorld, WorldBuilder


def _one[T](report: PipelineReport, record_type: type[T]) -> T:
    records = tuple(record for record in report.records if isinstance(record, record_type))
    assert len(records) == 1
    return records[0]


def _world_after(report: PipelineReport) -> RuntimeWorld:
    return cast(RuntimeWorld, report.world_after)


def _stages(report: PipelineReport) -> frozenset[StageKind]:
    return frozenset(report.completed_stages)


def test_canonical_contains_resolves_every_dot_and_reports_true_without_change() -> None:
    world = load_canonical_world()

    report = run_pipeline("player.inventory.contains(key)", world)

    resolved = _one(report, ResolvedExpressionForm)
    result = _one(report, ValueProduced)
    assert isinstance(resolved.application.target, ResolvedOperation)
    assert tuple(step.exposed_name.text for step in resolved.application.trace.steps) == (
        "inventory",
        "contains",
    )
    assert all(step.provenance for step in resolved.application.trace.steps)
    assert result.value == LogicValue(value=True)
    assert result.cost is not None
    assert result.cost.summary == "at most the collection length in equality comparisons"
    assert report.local_changes == ()
    assert report.system_changes == ()
    assert _world_after(report) is world


def test_canonical_subtract_rebuilds_one_local_path_and_preserves_receiver() -> None:
    world = load_canonical_world()
    player_before = world.local_state.get("player")
    assert isinstance(player_before, ObjectValue)
    inventory_before = player_before.field("inventory")

    report = run_pipeline("player.health <- player.health.subtract(10)", world)

    resolved = _one(report, ResolvedUpdateForm)
    result = _one(report, ValueProduced)
    change = _one(report, LocalChange)
    player_after = _world_after(report).local_state.get("player")
    assert isinstance(player_after, ObjectValue)
    assert tuple(step.exposed_name.text for step in resolved.location.trace.steps) == ("health",)
    assert tuple(step.exposed_name.text for step in resolved.application.trace.steps) == (
        "health",
        "subtract",
    )
    assert all(step.provenance for step in resolved.application.trace.steps)
    assert result.value == IntegerValue(value=90)
    assert change.path == (Name(text="player"), Name(text="health"))
    assert change.before == IntegerValue(value=100)
    assert change.after == IntegerValue(value=90)
    assert player_before.field("health") == IntegerValue(value=100)
    assert player_after.field("health") == IntegerValue(value=90)
    assert player_after.field("inventory") is inventory_before
    assert report.system_changes == ()


def test_canonical_map_lookup_reports_a_value_distinct_from_absence() -> None:
    world = load_canonical_world()

    present = run_pipeline("record.at(key)", world)
    absent_world = world.with_local_state(
        world.local_state.bind(Name(text="key"), TextValue(value="missing"))
    )
    absent = run_pipeline("record.at(key)", absent_world)

    present_form = _one(present, ResolvedExpressionForm)
    assert tuple(step.exposed_name.text for step in present_form.application.trace.steps) == ("at",)
    assert all(step.provenance for step in present_form.application.trace.steps)
    assert _one(present, ValueProduced).value == TextValue(value="stored")
    missing = _one(absent, Absent)
    assert "absent" in missing.reason
    assert missing.cost is not None
    assert present.local_changes == absent.local_changes == ()
    assert world.local_state.get("key") == TextValue(value="key")


def test_canonical_action_update_accounts_for_each_artifact_family() -> None:
    world = load_canonical_world()

    report = run_pipeline("receipt <- do messenger.send(message)", world)

    resolved = _one(report, ResolvedUpdateForm)
    assert isinstance(resolved.application.target, ResolvedAction)
    assert tuple(step.exposed_name.text for step in resolved.application.trace.steps) == ("send",)
    assert all(step.provenance for step in resolved.application.trace.steps)
    assert isinstance(report.judgment, Admitted)
    assert isinstance(report.execution_outcome, ActionSucceeded)
    assert report.execution_outcome.reported_value == ReceiptValue(identifier="receipt-0001")
    assert report.system_changes == (
        SystemChange(
            system=Name(text="messaging"),
            description="recorded a complete delivery",
            before_revision=0,
            after_revision=1,
        ),
    )
    assert report.local_changes == (
        LocalChange(
            path=(Name(text="receipt"),),
            before=None,
            after=ReceiptValue(identifier="receipt-0001"),
        ),
    )
    assert _world_after(report).local_state.get("receipt") == ReceiptValue(
        identifier="receipt-0001"
    )


@pytest.mark.parametrize(
    ("scenario", "judgment_type", "outcome_type", "system_changes", "local_changes"),
    [
        ("success", Admitted, ActionSucceeded, 1, 1),
        ("denied", Denied, type(None), 0, 0),
        ("refused", Refused, type(None), 0, 0),
        ("failed", Admitted, OperationalFailure, 0, 0),
        ("partial", Admitted, PartialCompletion, 1, 0),
    ],
)
def test_all_messenger_scenarios_keep_judgment_outcome_and_changes_separate(
    scenario: str,
    judgment_type: type[object],
    outcome_type: type[object],
    system_changes: int,
    local_changes: int,
) -> None:
    world = load_canonical_world(scenario=scenario)
    local_before = world.local_state
    system_before = cast(MessengerState, world.system_state)

    report = run_pipeline("receipt <- do messenger.send(message)", world)

    assert isinstance(report.judgment, judgment_type)
    assert isinstance(report.execution_outcome, outcome_type)
    assert len(report.system_changes) == system_changes
    assert len(report.local_changes) == local_changes
    after = _world_after(report)
    state = cast(MessengerState, after.system_state)

    if scenario == "success":
        assert isinstance(report.judgment, Admitted)
        assert isinstance(report.execution_outcome, ActionSucceeded)
        assert len(state.deliveries) == 1
        assert state.deliveries[0].complete
        assert after.local_state.get("receipt") == ReceiptValue(identifier="receipt-0001")
    elif scenario == "denied":
        assert isinstance(report.judgment, Denied)
        assert report.judgment.missing_authority == frozenset({"deliver"})
        assert report.execution_outcome is None
        assert state == system_before
        assert after.local_state is local_before
    elif scenario == "refused":
        assert isinstance(report.judgment, Refused)
        assert report.judgment.failed_conditions == ("message must be non-empty",)
        assert report.execution_outcome is None
        assert state == system_before
        assert after.local_state is local_before
    elif scenario == "failed":
        assert isinstance(report.judgment, Admitted)
        assert isinstance(report.execution_outcome, OperationalFailure)
        assert state.deliveries == ()
        assert after.local_state is local_before
    else:
        assert scenario == "partial"
        assert isinstance(report.judgment, Admitted)
        assert isinstance(report.execution_outcome, PartialCompletion)
        assert len(state.deliveries) == 1
        assert not state.deliveries[0].complete
        assert after.local_state.get("receipt") is None


@pytest.mark.parametrize(
    ("source", "reason"),
    [
        ("messenger.send(message)", "an action relationship requires 'do'"),
        (
            "do player.inventory.contains(key)",
            "a pure operation cannot be invoked with 'do'",
        ),
    ],
)
def test_operation_and_action_invocation_modes_are_rejected_during_checking(
    source: str,
    reason: str,
) -> None:
    world = load_canonical_world()

    report = run_pipeline(source, world)

    checked = _one(report, CheckedForm)
    assert not checked.contract.valid
    assert checked.contract.reasons == (reason,)
    assert report.completed_stages == (
        StageKind.SOURCE,
        StageKind.PARSED,
        StageKind.RESOLVED,
        StageKind.CHECKED,
        StageKind.REPORTED,
    )
    assert report.expression_result is None
    assert report.judgment is None
    assert report.execution_outcome is None
    assert _world_after(report) is world


@pytest.mark.parametrize(
    ("source", "required", "forbidden"),
    [
        (
            "player.inventory.contains(key)",
            frozenset({StageKind.VALUE_EVALUATED}),
            frozenset(
                {
                    StageKind.LOCATION_VALIDATED,
                    StageKind.ACTION_PROPOSED,
                    StageKind.APPRAISED,
                    StageKind.ACTION_EXECUTED,
                    StageKind.SYSTEM_OBSERVED,
                    StageKind.LOCAL_REPLACED,
                }
            ),
        ),
        (
            "player.health <- player.health.subtract(10)",
            frozenset(
                {
                    StageKind.LOCATION_VALIDATED,
                    StageKind.VALUE_EVALUATED,
                    StageKind.LOCAL_REPLACED,
                }
            ),
            frozenset(
                {
                    StageKind.ACTION_PROPOSED,
                    StageKind.APPRAISED,
                    StageKind.ACTION_EXECUTED,
                    StageKind.SYSTEM_OBSERVED,
                }
            ),
        ),
        (
            "do messenger.send(message)",
            frozenset(
                {
                    StageKind.ACTION_PROPOSED,
                    StageKind.APPRAISED,
                    StageKind.ACTION_EXECUTED,
                    StageKind.SYSTEM_OBSERVED,
                }
            ),
            frozenset(
                {
                    StageKind.LOCATION_VALIDATED,
                    StageKind.VALUE_EVALUATED,
                    StageKind.LOCAL_REPLACED,
                }
            ),
        ),
        (
            "receipt <- do messenger.send(message)",
            frozenset(
                {
                    StageKind.LOCATION_VALIDATED,
                    StageKind.ACTION_PROPOSED,
                    StageKind.APPRAISED,
                    StageKind.ACTION_EXECUTED,
                    StageKind.SYSTEM_OBSERVED,
                    StageKind.LOCAL_REPLACED,
                }
            ),
            frozenset({StageKind.VALUE_EVALUATED}),
        ),
    ],
)
def test_pipeline_branches_contain_no_empty_or_inapplicable_stages(
    source: str,
    required: frozenset[StageKind],
    forbidden: frozenset[StageKind],
) -> None:
    report = run_pipeline(source, load_canonical_world())

    assert required <= _stages(report)
    assert forbidden.isdisjoint(_stages(report))
    assert all(artifact.records for artifact in report.artifacts)


def test_action_without_update_never_performs_local_replacement() -> None:
    world = load_canonical_world()

    report = run_pipeline("do messenger.send(message)", world)

    assert isinstance(_one(report, ResolvedActionForm), ResolvedActionForm)
    assert isinstance(report.judgment, Admitted)
    assert isinstance(report.execution_outcome, ActionSucceeded)
    assert len(report.system_changes) == 1
    assert report.local_changes == ()
    assert StageKind.LOCAL_REPLACED not in report.completed_stages
    assert _world_after(report).local_state is world.local_state


def test_denial_stops_before_execution_observation_and_local_binding() -> None:
    report = run_pipeline(
        "receipt <- do messenger.send(message)",
        load_canonical_world(scenario="denied"),
    )

    assert isinstance(report.judgment, Denied)
    assert {
        StageKind.ACTION_EXECUTED,
        StageKind.SYSTEM_OBSERVED,
        StageKind.LOCAL_REPLACED,
    }.isdisjoint(_stages(report))


def test_stop_after_returns_only_accumulated_artifacts() -> None:
    parsed = run_pipeline(
        "player.inventory.contains(key)",
        load_canonical_world(),
        stop_after=StageKind.PARSED,
    )
    appraised = run_pipeline(
        "receipt <- do messenger.send(message)",
        load_canonical_world(),
        stop_after=StageKind.APPRAISED,
    )

    assert parsed.completed_stages == (StageKind.SOURCE, StageKind.PARSED)
    assert StageKind.REPORTED not in parsed.completed_stages
    assert appraised.completed_stages[-1] is StageKind.APPRAISED
    assert StageKind.ACTION_EXECUTED not in appraised.completed_stages
    assert StageKind.REPORTED not in appraised.completed_stages


def test_inapplicable_or_unreached_requested_stage_is_explained() -> None:
    inapplicable = run_pipeline(
        "player.inventory.contains(key)",
        load_canonical_world(),
        stop_after=StageKind.APPRAISED,
    )
    unreached = run_pipeline(
        "receipt <- do messenger.send(message)",
        load_canonical_world(scenario="denied"),
        stop_after=StageKind.ACTION_EXECUTED,
    )

    inapplicable_report = _one(inapplicable, Reported)
    unreached_report = _one(unreached, Reported)
    assert inapplicable_report.requested_stage_explanation is not None
    assert "not applicable" in inapplicable_report.requested_stage_explanation
    assert unreached_report.requested_stage_explanation is not None
    assert "was not reached" in unreached_report.requested_stage_explanation


def test_canonical_and_alternate_fixtures_use_the_same_public_builder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed: list[RuntimeWorld] = []
    original_build = WorldBuilder.build

    def observe_build(builder: WorldBuilder) -> RuntimeWorld:
        world = original_build(builder)
        observed.append(world)
        return world

    monkeypatch.setattr(WorldBuilder, "build", observe_build)

    canonical = load_canonical_world()
    alternate = load_alternate_world()

    assert observed == [canonical, alternate]
    assert type(canonical) is type(alternate) is RuntimeWorld
    assert canonical.contexts and alternate.contexts
    assert sum(bool(context.relationships) for context in alternate.contexts) == 2


def test_alternate_fixture_resolves_and_evaluates_without_kernel_changes() -> None:
    world = load_alternate_world()

    report = run_pipeline("garden.samples.measure(marker)", world)

    resolved = _one(report, ResolvedExpressionForm)
    assert tuple(step.exposed_name.text for step in resolved.application.trace.steps) == (
        "samples",
        "measure",
    )
    assert all(step.provenance for step in resolved.application.trace.steps)
    assert _one(report, ValueProduced).value == IntegerValue(value=2)
    assert report.local_changes == ()
    assert report.system_changes == ()


def test_all_trusted_world_state_is_frozen_and_nested_collections_are_immutable() -> None:
    world = load_canonical_world()
    player = world.local_state.get("player")
    state = cast(MessengerState, world.system_state)
    assert isinstance(player, ObjectValue)
    assert isinstance(player.fields, tuple)
    assert isinstance(world.local_state.bindings, tuple)
    assert isinstance(world.acting_context.authority, frozenset)
    assert isinstance(state.deliveries, tuple)

    with pytest.raises(FrozenInstanceError):
        world.local_state = world.local_state  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        player.fields = ()  # type: ignore[misc]


@settings(max_examples=30, deadline=None)
@given(st.integers(min_value=1, max_value=10_000))
def test_subtract_update_property_preserves_input_world(amount: int) -> None:
    world = load_canonical_world()

    report = run_pipeline(
        f"player.health <- player.health.subtract({amount})",
        world,
    )

    before = world.local_state.get("player")
    after = _world_after(report).local_state.get("player")
    assert isinstance(before, ObjectValue)
    assert isinstance(after, ObjectValue)
    assert before.field("health") == IntegerValue(value=100)
    assert after.field("health") == IntegerValue(value=100 - amount)
    assert len(report.local_changes) == 1
    assert report.system_changes == ()


@settings(max_examples=30, deadline=None)
@given(
    st.text(
        alphabet=st.characters(whitelist_categories=("Ll", "Lu", "Nd")),
        min_size=1,
        max_size=8,
    )
)
def test_contains_preserves_false_as_a_valid_logic_result(needle: str) -> None:
    world = load_canonical_world()
    changed = world.with_local_state(
        world.local_state.bind(Name(text="key"), TextValue(value=needle))
    )

    report = run_pipeline("player.inventory.contains(key)", changed)

    result = _one(report, ValueProduced)
    assert result.value == LogicValue(value=needle in {"key", "map"})
    assert report.expression_result is result
    assert report.local_changes == ()


def test_source_and_json_case_routes_are_pipeline_equivalent(tmp_path: Path) -> None:
    source = "receipt <- do messenger.send(message)"
    source_path = tmp_path / "send.grim"
    source_path.write_text(source, encoding="utf-8")
    case_path = tmp_path / "send.json"
    case_path.write_text(
        json.dumps(
            {
                "schema_version": CASE_SCHEMA_VERSION,
                "source": source,
                "scenario": "success",
                "stop_after": None,
            }
        ),
        encoding="utf-8",
    )

    source_execution = execute_source_file(source_path)
    case_execution = execute_case_file(case_path)

    assert source_execution.pipeline_report == case_execution.pipeline_report
    assert source_execution.report_document == case_execution.report_document


def test_kernel_behavior_has_no_canonical_world_switches_or_literal_names() -> None:
    kernel = Path(__file__).parents[1] / "src" / "grimoire"
    behavior_modules = (
        "context.py",
        "world.py",
        "resolution.py",
        "replacement.py",
        "runtime.py",
        "pipeline.py",
    )
    canonical_literals = {
        "player",
        "inventory",
        "health",
        "key",
        "record",
        "messenger",
        "send",
        "message",
        "contains",
        "subtract",
        "receipt",
        "at",
    }
    violations: list[str] = []

    for module_name in behavior_modules:
        path = kernel / module_name
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and node.value.casefold() in canonical_literals
            ):
                violations.append(f"{module_name}:{node.lineno}: literal {node.value!r}")
            if isinstance(node, (ast.If, ast.IfExp)):
                for condition_node in ast.walk(node.test):
                    name_and_line: tuple[str, int] | None = None
                    if isinstance(condition_node, ast.Name):
                        name_and_line = (condition_node.id, condition_node.lineno)
                    elif isinstance(condition_node, ast.Attribute):
                        name_and_line = (condition_node.attr, condition_node.lineno)
                    if (
                        name_and_line is not None
                        and name_and_line[0].casefold() in canonical_literals
                    ):
                        violations.append(
                            f"{module_name}:{name_and_line[1]}: conditional {name_and_line[0]!r}"
                        )

    assert violations == []
