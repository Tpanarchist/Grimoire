from __future__ import annotations

import ast
from collections.abc import Mapping
from pathlib import Path
from typing import cast

import pytest
from pydantic import ValidationError

from grimoire.boundary import FixtureRequest, WorkbenchCaseDocument
from grimoire.fixtures import FixtureLoadError, fixture_registry
from grimoire.fixtures.messenger import MessengerState
from grimoire.fixtures.options import CanonicalFixtureOptions
from grimoire.model import (
    ActionSucceeded,
    Admitted,
    CommitmentCommitted,
    CommitmentWithheld,
    Denied,
    IntegerValue,
    LogicValue,
    ObjectValue,
    ObservationEstablished,
    OperationalFailure,
    PartialCompletion,
    PipelineReport,
    RealizationConformanceViolation,
    Refused,
    ResolutionAnchor,
    ResolvedAction,
    ResolvedOperation,
    StageKind,
    StageRequiresPerformance,
    TextValue,
    ValueProduced,
)
from grimoire.pipeline import inspect_working, perform_working, prepare_working
from grimoire.planning import PlanningWorld, plan_action, plan_operation
from grimoire.resolution import (
    ResolvedExpressionForm,
    ResolvedUpdateForm,
    resolve_form,
)
from grimoire.runtime import (
    ActionPerformance,
    appraise_action,
    evaluate_operation,
    form_action_proposal,
    perform_admitted_action,
)
from grimoire.syntax import parse
from grimoire.workbench import execute_case_file
from grimoire.world import RuntimeWorld


def _world(
    fixture: str = "canonical_messenger",
    options: Mapping[str, object] | None = None,
) -> RuntimeWorld:
    return fixture_registry().load(
        FixtureRequest(fixture=fixture, fixture_options={} if options is None else options)
    )


def _evaluate(source: str, world: RuntimeWorld) -> ValueProduced:
    resolved = resolve_form(parse(source), world)
    assert isinstance(resolved, ResolvedExpressionForm)
    assert isinstance(resolved.application.target, ResolvedOperation)
    planned = plan_operation(
        resolved.application.target,
        resolved.application.arguments,
        cast(PlanningWorld, world),
    )
    assert planned.failure is None
    assert planned.artifact is not None
    evaluation = evaluate_operation(
        operation=planned.artifact,
        inputs=resolved.application.arguments,
        world=world,
        resource_estimates=planned.resource_estimates,
        planning_judgments=planned.obligation_judgments,
    )
    assert evaluation.violations == ()
    assert isinstance(evaluation.result, ValueProduced)
    return evaluation.result


def _action(
    world: RuntimeWorld,
) -> tuple[object, ActionPerformance | None]:
    resolved = resolve_form(parse("receipt <- do messenger.send(message)"), world)
    assert isinstance(resolved, ResolvedUpdateForm)
    assert isinstance(resolved.application.target, ResolvedAction)
    planned = plan_action(
        resolved.application.target,
        resolved.application.arguments,
        cast(PlanningWorld, world),
    )
    assert planned.failure is None
    assert planned.artifact is not None
    proposal = form_action_proposal(
        action=planned.artifact,
        inputs=resolved.application.arguments,
        world=world,
        resource_estimates=planned.resource_estimates,
        planning_judgments=planned.obligation_judgments,
    )
    appraisal = appraise_action(world, proposal)
    if not isinstance(appraisal, Admitted):
        return appraisal, None
    return appraisal, perform_admitted_action(
        world=world,
        proposal=proposal,
        appraisal=appraisal,
    )


def test_registry_has_a_generic_default_and_loads_fresh_worlds() -> None:
    registry = fixture_registry()

    first = registry.load(FixtureRequest(fixture=registry.default_fixture, fixture_options={}))
    second = registry.load(FixtureRequest(fixture=registry.default_fixture, fixture_options={}))

    assert registry.default_fixture == "canonical_messenger"
    assert first == second
    assert first is not second


def test_registry_reports_unknown_fixture_without_fallback() -> None:
    with pytest.raises(FixtureLoadError, match="unknown fixture"):
        fixture_registry().load(FixtureRequest(fixture="not_registered", fixture_options={}))


def test_each_fixture_validates_only_its_own_options() -> None:
    canonical = _world(options={"message": "changed"})
    alternate = _world("alternate", {"samples": (5, 5, 1), "marker": 5})

    assert canonical.local_state.get("message") == TextValue(value="changed")
    assert _evaluate("garden.samples.measure(marker)", alternate).value == IntegerValue(value=2)
    with pytest.raises(ValidationError):
        _world(options={"samples": (1, 2)})
    with pytest.raises(ValidationError):
        _world("alternate", {"message": "not-an-alternate-option"})


def test_canonical_options_reject_unknown_faults_and_resource_dimensions() -> None:
    with pytest.raises(ValidationError):
        CanonicalFixtureOptions.from_mapping({"fault": "imaginary"})
    with pytest.raises(ValidationError):
        CanonicalFixtureOptions.from_mapping({"resource_limits": {"delivery_work": 1, "hidden": 2}})


def test_repository_cases_use_v1_generic_fixture_causes() -> None:
    case_directory = Path(__file__).parents[1] / "fixtures" / "canonical_world"
    documents = tuple(
        WorkbenchCaseDocument.model_validate_json(path.read_text(encoding="utf-8"))
        for path in sorted(case_directory.glob("*.case.json"))
    )

    assert len(documents) == 5
    assert {document.fixture for document in documents} == {"canonical_messenger"}
    assert {document.request for document in documents} == {"perform"}
    assert all(document.through is None for document in documents)
    assert all("scenario" not in document.fixture_options for document in documents)
    for document in documents:
        fixture_registry().load(document.fixture_request())


@pytest.mark.parametrize(
    ("filename", "judgment", "outcome", "system_changes", "local_changes"),
    [
        ("success.case.json", Admitted, ActionSucceeded, 1, 1),
        ("denied.case.json", Denied, type(None), 0, 0),
        ("refused.case.json", Refused, type(None), 0, 0),
        ("failed.case.json", Admitted, OperationalFailure, 0, 0),
        ("partial.case.json", Admitted, PartialCompletion, 1, 0),
    ],
)
def test_repository_cases_execute_their_causal_configuration(
    filename: str,
    judgment: type[object],
    outcome: type[object],
    system_changes: int,
    local_changes: int,
) -> None:
    path = Path(__file__).parents[1] / "fixtures" / "canonical_world" / filename

    report = cast(PipelineReport, execute_case_file(path).pipeline_report)

    assert isinstance(report.judgment, judgment)
    assert isinstance(report.functional_outcome, outcome)
    assert len(report.system_changes) == system_changes
    assert len(report.local_changes) == local_changes


def test_canonical_pure_relationship_preserves_provenance_and_value() -> None:
    world = _world()
    resolved = resolve_form(parse("player.inventory.contains(key)"), world)
    assert isinstance(resolved, ResolvedExpressionForm)
    assert isinstance(resolved.application.trace.anchor, ResolutionAnchor)
    assert resolved.application.trace.anchor.binding_provenance
    assert all(step.provenance for step in resolved.application.trace.steps)

    result = _evaluate("player.inventory.contains(key)", world)

    assert result.value == LogicValue(value=True)
    assert result.derivation is not None
    assert result.derivation.invocation.operation.selection.selected_realization_id == (
        "canonical.collection.contains.linear"
    )
    assert world.local_state.get("player") is not None


@pytest.mark.parametrize(
    ("options", "judgment", "outcome", "changes"),
    [
        ({}, Admitted, ActionSucceeded, 1),
        ({"actor_authority": ()}, Denied, type(None), 0),
        ({"message": ""}, Refused, type(None), 0),
        ({"fault": "before_effect"}, Admitted, OperationalFailure, 0),
        ({"fault": "after_effect_before_result"}, Admitted, PartialCompletion, 1),
    ],
)
def test_canonical_action_results_derive_from_fixture_causes(
    options: dict[str, object],
    judgment: type[object],
    outcome: type[object],
    changes: int,
) -> None:
    appraisal, performance = _action(_world(options=options))

    assert isinstance(appraisal, judgment)
    if performance is None:
        assert outcome is type(None)
        return
    assert isinstance(performance.functional_outcome, outcome)
    assert isinstance(performance.observation, ObservationEstablished)
    assert len(performance.observation.system_changes) == changes
    assert isinstance(performance.world_after.system_state, MessengerState)


def test_success_reports_fixture_object_receipt_without_a_kernel_value_kind() -> None:
    _appraisal, performance = _action(_world())
    assert performance is not None
    assert isinstance(performance.functional_outcome, ActionSucceeded)
    receipt = performance.functional_outcome.reported_value
    assert isinstance(receipt, ObjectValue)
    assert receipt.type_name.text == "DeliveryReceipt"
    assert receipt.field("identifier") == TextValue(value="receipt-0001")


def test_inspect_and_prepare_are_noncommitting_but_share_performance_fingerprint() -> None:
    world = _world()
    source = "receipt <- do messenger.send(message)"

    inspected = inspect_working(source, world)
    prepared = prepare_working(source, world)
    performed = perform_working(source, world)

    assert inspected.local_changes == prepared.local_changes == ()
    assert inspected.system_changes == prepared.system_changes == ()
    assert inspected.world_after is prepared.world_after is world
    assert prepared.preparation_fingerprint == performed.preparation_fingerprint
    assert performed.action_report is not None
    assert isinstance(performed.action_report.commitment, CommitmentCommitted)
    assert len(performed.local_changes) == len(performed.system_changes) == 1


def test_through_effect_stage_requires_explicit_performance() -> None:
    world = _world()

    report = inspect_working(
        "receipt <- do messenger.send(message)",
        world,
        through=StageKind.ACTION_EXECUTED,
    )

    assert any(isinstance(record, StageRequiresPerformance) for record in report.records)
    assert report.local_changes == ()
    assert report.system_changes == ()
    assert report.world_after is world


def test_successful_performance_installs_receipt_semantics_with_the_binding() -> None:
    report = perform_working("receipt <- do messenger.send(message)", _world())
    after = cast(RuntimeWorld, report.world_after)

    receipt = after.local_state.get("receipt")
    root = after.root("receipt")
    assert isinstance(receipt, ObjectValue)
    assert root is not None
    assert root.definition.meaning_key.value == "canonical:delivery-receipt"
    assert root.context_id == "canonical.receipt"
    assert root.provenance


@pytest.mark.parametrize(
    ("options", "judgment", "outcome", "system_changes", "local_changes"),
    [
        ({}, Admitted, ActionSucceeded, 1, 1),
        ({"actor_authority": ()}, Denied, type(None), 0, 0),
        ({"message": ""}, Refused, type(None), 0, 0),
        ({"fault": "before_effect"}, Admitted, OperationalFailure, 0, 0),
        ({"fault": "after_effect_before_result"}, Admitted, PartialCompletion, 1, 0),
    ],
)
def test_performance_pipeline_preserves_the_five_causal_result_spaces(
    options: dict[str, object],
    judgment: type[object],
    outcome: type[object],
    system_changes: int,
    local_changes: int,
) -> None:
    report = perform_working(
        "receipt <- do messenger.send(message)",
        _world(options=options),
    )

    assert isinstance(report.judgment, judgment)
    assert isinstance(report.functional_outcome, outcome)
    assert len(report.system_changes) == system_changes
    assert len(report.local_changes) == local_changes


def test_post_effect_violation_preserves_reality_but_withholds_commitment() -> None:
    report = perform_working(
        "receipt <- do messenger.send(message)",
        _world(options={"fault": "undeclared_effect"}),
    )
    after = cast(RuntimeWorld, report.world_after)

    assert isinstance(report.functional_outcome, ActionSucceeded)
    assert len(report.system_changes) == 2
    assert report.local_changes == ()
    assert report.action_report is not None
    assert isinstance(report.action_report.commitment, CommitmentWithheld)
    assert after.local_state.get("receipt") is None
    assert "canonical.messenger.memory.v1" in after.system_policy.disabled_realizations
    assert report.trust_changes


def test_fixture_rebuild_is_the_v0_reset_for_disabled_realization() -> None:
    violated = perform_working(
        "receipt <- do messenger.send(message)",
        _world(options={"fault": "undeclared_resource"}),
    )
    disabled = cast(RuntimeWorld, violated.world_after)
    reset = _world()

    assert disabled.system_policy.disabled_realizations
    assert reset.system_policy.disabled_realizations == frozenset()
    assert reset.trust_conditions == ()


@pytest.mark.parametrize(
    "fault",
    ["undeclared_effect", "undeclared_resource", "inaccurate_resource"],
)
def test_post_effect_conformance_faults_disable_the_selected_realization(
    fault: str,
) -> None:
    _appraisal, performance = _action(_world(options={"fault": fault}))

    assert performance is not None
    assert performance.trust_changes
    assert "canonical.messenger.memory.v1" in (
        performance.world_after.system_policy.disabled_realizations
    )
    assert performance.world_after.trust_conditions
    evidence = (
        *performance.conformance_judgments,
        *performance.resource_judgments,
    )
    assert any(
        isinstance(item, RealizationConformanceViolation)
        or type(item).__name__ == "ResourceAccountingDiscrepancy"
        for item in evidence
    )


def test_fixture_domain_vocabulary_is_absent_from_generic_modules() -> None:
    package = Path(__file__).parents[1] / "src" / "grimoire"
    generic_modules = (
        "model.py",
        "context.py",
        "world.py",
        "resolution.py",
        "planning.py",
        "replacement.py",
        "runtime.py",
        "pipeline.py",
        "boundary.py",
        "workbench.py",
        "cli.py",
    )
    forbidden = {
        "messenger",
        "receipt",
        "delivery",
        "scenario",
        "fault",
        "player",
        "health",
        "message",
    }
    violations: list[str] = []
    for module in generic_modules:
        path = package / module
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and node.value.casefold() in forbidden
            ):
                violations.append(f"{module}:{node.lineno}:{node.value}")
    assert violations == []
