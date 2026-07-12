from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import cast

import pytest

import grimoire.pipeline as pipeline
import grimoire.runtime as runtime
from grimoire.boundary import FixtureRequest
from grimoire.fixtures import fixture_registry
from grimoire.model import (
    ActionProposal,
    LogicValue,
    PlannedOperation,
    Refused,
    ResolvedAction,
    ResolvedOperation,
    ResourceLimit,
    ResultKind,
    SourceDocument,
    StageKind,
    ValueProduced,
)
from grimoire.planning import (
    PlanningResult,
    PlanningWorld,
    plan_action,
    plan_location,
    plan_operation,
)
from grimoire.resolution import (
    CheckedForm,
    ResolvedExpressionForm,
    ResolvedUpdateForm,
    check_resolved_form,
    resolve_form,
)
from grimoire.runtime import (
    ResultClassification,
    appraise_action,
    evaluate_operation,
    form_action_proposal,
)
from grimoire.syntax import parse
from grimoire.world import ResultClassifier, RuntimeWorld


def _world(options: Mapping[str, object] | None = None) -> RuntimeWorld:
    return fixture_registry().load(
        FixtureRequest(
            fixture="canonical_messenger",
            fixture_options={} if options is None else options,
        )
    )


def _planned_operation(
    world: RuntimeWorld,
) -> tuple[PlanningResult[PlannedOperation], ResolvedExpressionForm, PlannedOperation]:
    resolved = resolve_form(parse("player.inventory.contains(key)"), world)
    assert isinstance(resolved, ResolvedExpressionForm)
    assert isinstance(resolved.application.target, ResolvedOperation)
    planned = plan_operation(
        resolved.application.target,
        resolved.application.arguments,
        cast(PlanningWorld, world),
    )
    assert planned.artifact is not None
    return planned, resolved, planned.artifact


def _proposal(world: RuntimeWorld) -> ActionProposal:
    resolved = resolve_form(parse("receipt <- do messenger.send(message)"), world)
    assert isinstance(resolved, ResolvedUpdateForm)
    assert isinstance(resolved.application.target, ResolvedAction)
    planned = plan_action(
        resolved.application.target,
        resolved.application.arguments,
        cast(PlanningWorld, world),
    )
    assert planned.artifact is not None
    return form_action_proposal(
        action=planned.artifact,
        inputs=resolved.application.arguments,
        world=world,
        resource_estimates=planned.resource_estimates,
        planning_judgments=planned.obligation_judgments,
    )


@pytest.mark.parametrize(
    ("source", "stage"),
    [
        ("player.health <- player.health.subtract(10)", StageKind.LOCATION_VALIDATED),
        ("receipt <- do messenger.send(message)", StageKind.REPLACEMENT_PREPARED),
        ("do messenger.send(message)", StageKind.ACTION_PROPOSED),
        ("player.inventory.contains(key)", StageKind.REALIZATION_PLANNED),
    ],
)
def test_safe_inspection_halts_at_each_late_preparation_stage(
    source: str, stage: StageKind
) -> None:
    report = pipeline.inspect_working(source, _world(), through=stage)

    assert report.completed_stages[-1] is stage
    assert report.local_changes == ()
    assert report.system_changes == ()


def test_planning_artifact_invariants_are_guarded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _world()
    operation_plan, _resolved, _operation = _planned_operation(world)
    object.__setattr__(operation_plan, "artifact", None)
    monkeypatch.setattr(pipeline, "plan_operation", lambda *_args, **_kwargs: operation_plan)
    with pytest.raises(AssertionError, match="operation planning lost"):
        pipeline.prepare_working("player.inventory.contains(key)", world)

    action_resolved = resolve_form(parse("do messenger.send(message)"), world)
    assert isinstance(action_resolved.application.target, ResolvedAction)
    action_plan = plan_action(
        action_resolved.application.target,
        action_resolved.application.arguments,
        cast(PlanningWorld, world),
    )
    assert action_plan.artifact is not None
    object.__setattr__(action_plan, "artifact", None)
    monkeypatch.setattr(pipeline, "plan_action", lambda *_args, **_kwargs: action_plan)
    with pytest.raises(AssertionError, match="action planning lost"):
        pipeline.prepare_working("do messenger.send(message)", world)


def test_add_planning_omits_resource_stage_when_no_resource_evidence_exists() -> None:
    world = _world()
    resolved = resolve_form(parse("receipt <- do messenger.send(message)"), world)
    assert isinstance(resolved, ResolvedUpdateForm)
    location = plan_location(resolved.location, cast(PlanningWorld, world))
    assert location.resource_estimates == ()
    assert location.resource_judgments == ()
    source = SourceDocument(source_id="test", text="receipt")
    working = pipeline._Working(source=source, world=world, through=None, artifacts=[])
    working.add(StageKind.SOURCE, "SourceDocument", "accepted", source)

    pipeline._add_planning(working, location)

    assert StageKind.REALIZATION_PLANNED in tuple(item.stage for item in working.artifacts)
    assert StageKind.RESOURCE_ESTIMATED not in tuple(item.stage for item in working.artifacts)


def test_fingerprint_handles_unchecked_work_and_anchor_without_definition() -> None:
    world = _world()
    source = SourceDocument(source_id="test", text="x")
    unchecked = pipeline._Working(source=source, world=world, through=None, artifacts=[])

    first = pipeline._fingerprint(unchecked)

    resolved = resolve_form(parse("player.inventory.contains(key)"), world)
    checked = CheckedForm(resolved=resolved, contract=check_resolved_form(resolved))
    original_anchor = resolved.application.trace.anchor
    object.__setattr__(resolved.application.trace, "anchor", object())
    working = pipeline._Working(
        source=source,
        world=world,
        through=None,
        artifacts=[],
        checked=checked,
    )
    try:
        second = pipeline._fingerprint(working)
    finally:
        object.__setattr__(resolved.application.trace, "anchor", original_anchor)

    assert first.data.resolved_meanings == ()
    assert second.data.resolved_meanings


def test_behavior_contract_guard_and_alias_projection_edges() -> None:
    world = _world()
    source = SourceDocument(source_id="test", text="x")
    working = pipeline._Working(source=source, world=world, through=None, artifacts=[])
    with pytest.raises(AssertionError, match="no behavior contract"):
        pipeline._behavior_contract(working)

    assert pipeline._stage("parse") is StageKind.PARSED

    class Token(Enum):
        ITEM = ("value",)

    @dataclass(frozen=True)
    class ProjectionRecord:
        visible: object
        hidden: object = field(default=None, metadata={"serialize": False})

    assert pipeline._project(Token.ITEM) == ["value"]
    assert pipeline._project(ProjectionRecord(visible="yes", hidden="no")) == {
        "$record": "ProjectionRecord",
        "visible": "yes",
    }
    assert runtime._safe_projection(Token.ITEM) == ["value"]


def test_resource_limit_failure_is_recorded_during_appraisal() -> None:
    world = _world()
    proposal = _proposal(world)
    estimate = proposal.resource_estimates[0]
    limit = ResourceLimit(
        dependency=estimate.dependency,
        amount=0,
        unit=estimate.unit,
        policy_id=world.system_policy.identifier,
    )
    limited = replace(
        world,
        system_policy=replace(world.system_policy, resource_limits=(limit,)),
    )

    appraisal = appraise_action(limited, proposal)

    assert isinstance(appraisal, Refused)
    assert estimate.dependency.value in appraisal.failed_conditions


def test_operation_value_case_guard_rejects_corrupted_classification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _world()
    planned, resolved, operation = _planned_operation(world)
    value_case = next(
        case for case in operation.resolved.contract.results if case.kind is ResultKind.VALUE
    )
    classification = ResultClassification(
        result_case=value_case,
        expression_result=ValueProduced(value=LogicValue(value=True)),
    )
    object.__setattr__(classification, "result_case", None)

    def classifier(_raw: object, _realization: str, _proposal: str | None) -> object:
        return classification

    typed_classifier = cast(ResultClassifier, classifier)
    changed = replace(
        world,
        result_classifiers=tuple(
            replace(binding, handler=typed_classifier)
            if binding.identifier == "canonical.classify.contains"
            else binding
            for binding in world.result_classifiers
        ),
    )
    monkeypatch.setattr(runtime, "_validate_classification", lambda **_kwargs: ())

    with pytest.raises(AssertionError, match="lost its case"):
        evaluate_operation(
            operation=operation,
            inputs=resolved.application.arguments,
            world=changed,
            resource_estimates=planned.resource_estimates,
            planning_judgments=planned.obligation_judgments,
        )


def test_result_obligation_guard_rejects_corrupted_action_contract() -> None:
    world = _world()
    proposal = _proposal(world)
    relationship = proposal.action.resolved.contract.relationship
    result = relationship.result
    assert result is not None
    object.__setattr__(relationship, "result", None)
    try:
        with pytest.raises(AssertionError, match="lost its result obligation"):
            runtime._result_judgment(
                proposal=proposal,
                valid=True,
                unknown=False,
                world=world,
            )
    finally:
        object.__setattr__(relationship, "result", result)
