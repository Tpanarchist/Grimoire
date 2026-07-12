"""Focused defensive coverage for the last model and planning branches."""

from __future__ import annotations

from dataclasses import replace
from typing import cast

import pytest

from grimoire.boundary import FixtureRequest
from grimoire.fixtures import fixture_registry
from grimoire.model import (
    CollectionValue,
    CostExplanation,
    DefinitionKind,
    Dependency,
    InputObligation,
    IntegerValue,
    MeaningKey,
    ModelInvariantError,
    Name,
    NoApplicableRealization,
    PipelineArtifact,
    PipelineReport,
    PlannedLocation,
    PlannedPathStep,
    PreparedReplacement,
    RealizationEligibility,
    ResolutionTrace,
    ResolvedAction,
    ResolvedOperation,
    ResultCase,
    ResultKind,
    SemanticDefinition,
    SourceDocument,
    StageKind,
    ValueKind,
    ValueProduced,
    ValueRequirement,
    create_meaning_key,
)
from grimoire.pipeline import prepare_working
from grimoire.planning import (
    PlanningError,
    PlanningWorld,
    _materialize_step,
    plan_action,
    plan_location,
    plan_operation,
)
from grimoire.resolution import (
    ResolvedActionForm,
    ResolvedExpressionForm,
    ResolvedUpdateForm,
    resolve_form,
)
from grimoire.syntax import parse
from grimoire.world import RuntimeWorld


def _world() -> RuntimeWorld:
    return fixture_registry().load(
        FixtureRequest(fixture="canonical_messenger", fixture_options={})
    )


def _key(label: str) -> MeaningKey:
    return create_meaning_key(namespace="coverage", name=label)


def test_model_rejects_mutable_host_collections() -> None:
    with pytest.raises(ModelInvariantError, match="immutable tuple"):
        CollectionValue(items=[])  # type: ignore[arg-type]
    with pytest.raises(ModelInvariantError, match="immutable frozenset"):
        InputObligation(
            meaning_key=_key("input"),
            label=Name(text="input"),
            accepted_kinds=frozenset({ValueKind.INTEGER}),
            accepted_definitions=set(),  # type: ignore[arg-type]
        )


def test_remaining_contract_value_and_eligibility_branches() -> None:
    requirement = ValueRequirement(
        label=Name(text="value"),
        accepted_kinds=frozenset({ValueKind.INTEGER}),
    )
    assert requirement.accepted_kinds
    with pytest.raises(ModelInvariantError, match="value kind or definition"):
        ResultCase(
            code=Name(text="produced"),
            description="unconstrained value",
            kind=ResultKind.VALUE,
        )
    assert (
        Dependency(
            name=Name(text="work"),
            description="abstract work",
            unit=None,
        ).unit
        is None
    )
    eligibility = RealizationEligibility(
        realization_id="realization.v1",
        applicable=False,
        obligation_judgments=(),
        resource_judgments=(),
        reasons=("not applicable",),
    )
    assert not eligibility.applicable


def test_planned_step_and_location_require_complete_matching_materialization() -> None:
    world = _world()
    resolved_form = resolve_form(parse("player.inventory.contains(key)"), world)
    assert isinstance(resolved_form, ResolvedExpressionForm)
    assert isinstance(resolved_form.application.target, ResolvedOperation)
    operation_plan = plan_operation(
        resolved_form.application.target,
        resolved_form.application.arguments,
        cast(PlanningWorld, world),
    )
    assert operation_plan.artifact is not None
    step = operation_plan.artifact.path_steps[0]
    wrong_selection = replace(step.selection, meaning_key=_key("other-step"))
    with pytest.raises(ModelInvariantError, match="step and selection meanings"):
        PlannedPathStep(
            step=step.step,
            selection=wrong_selection,
            materialized=step.materialized,
        )

    update = resolve_form(parse("receipt <- do messenger.send(message)"), world)
    assert isinstance(update, ResolvedUpdateForm)
    location_plan = plan_location(update.location, cast(PlanningWorld, world))
    assert location_plan.artifact is not None
    with pytest.raises(ModelInvariantError, match="materialize every path step"):
        PlannedLocation(
            resolved=location_plan.artifact.resolved,
            path_steps=(step,),
            current=None,
        )


def test_prepared_root_metadata_requires_value_kind_and_matching_meaning() -> None:
    world = _world()
    update = resolve_form(parse("receipt <- do messenger.send(message)"), world)
    assert isinstance(update, ResolvedUpdateForm)
    location = plan_location(update.location, cast(PlanningWorld, world)).artifact
    assert location is not None
    contract = update.application.target.contract
    result = contract.relationship.result
    assert result is not None
    expected = next(case.value_definition for case in result.cases if case.value_definition)
    provenance = world.roots[0].provenance
    context_definition = SemanticDefinition(
        meaning_key=_key("context-definition"),
        kind=DefinitionKind.CONTEXT,
        description="a deliberately incompatible context definition",
    )
    value_definition = next(
        item
        for item in world.registry.definitions
        if item.kind is DefinitionKind.VALUE and item.meaning_key != expected
    )
    common = {
        "target": location,
        "expected_value_kind": ValueKind.OBJECT,
        "expected_value_definition": expected,
        "accepted_result_obligation": result.meaning_key,
        "replacement_rule_id": "coverage.replace-root",
        "local_revision_basis": world.local_state.revision,
        "binding_context_id": "coverage.context",
        "binding_provenance": provenance,
    }
    with pytest.raises(ModelInvariantError, match="value definition"):
        PreparedReplacement(
            binding_definition=context_definition,
            **common,  # type: ignore[arg-type]
        )
    with pytest.raises(ModelInvariantError, match="expected value meanings"):
        PreparedReplacement(
            binding_definition=value_definition,
            **common,  # type: ignore[arg-type]
        )


def test_fingerprint_rejects_negative_revision_and_unsorted_semantic_tuples() -> None:
    report = prepare_working("receipt <- do messenger.send(message)", _world())
    fingerprint = report.preparation_fingerprint
    assert fingerprint is not None
    with pytest.raises(ModelInvariantError, match="local revision"):
        replace(fingerprint.data, local_revision=-1)
    with pytest.raises(ModelInvariantError, match="resolved meanings"):
        replace(fingerprint.data, resolved_meanings=("z", "a"))


def test_pipeline_cost_projection_reads_direct_value_cost() -> None:
    dependency = Dependency(
        name=Name(text="work"),
        description="direct work",
        unit="steps",
        bounded=True,
    )
    cost = CostExplanation(
        implementation_id="coverage.operation.v1",
        dependencies=(dependency,),
        summary="one step",
    )
    source = SourceDocument(source_id="coverage.grim", text="root.operation()")
    report = PipelineReport(
        source=source,
        artifacts=(
            PipelineArtifact(
                stage=StageKind.SOURCE,
                record_type="ValueProduced",
                summary="direct result cost",
                records=(ValueProduced(value=IntegerValue(value=1), cost=cost),),
            ),
        ),
    )
    assert report.cost_dependencies == (dependency,)


def test_planning_defensive_terminal_and_path_kind_failures() -> None:
    world = _world()
    resolved_form = resolve_form(parse("player.inventory.contains(key)"), world)
    assert isinstance(resolved_form, ResolvedExpressionForm)
    resolved = resolved_form.application.target
    assert isinstance(resolved, ResolvedOperation)
    successful = plan_operation(
        resolved,
        resolved_form.application.arguments,
        cast(PlanningWorld, world),
    )
    assert successful.artifact is not None
    with pytest.raises(PlanningError, match="only structural and context"):
        _materialize_step(
            cursor=resolved.root,
            step_index=len(resolved.trace.steps) - 1,
            trace=resolved.trace,
            selection=successful.artifact.selection,
            world=cast(PlanningWorld, world),
        )

    unavailable = replace(resolved, realization_ids=())
    failure = plan_operation(
        unavailable,
        resolved_form.application.arguments,
        cast(PlanningWorld, world),
    )
    assert failure.artifact is None
    assert failure.failure is not None
    assert isinstance(failure.failure, NoApplicableRealization)

    action_form = resolve_form(parse("do messenger.send(message)"), world)
    assert isinstance(action_form, ResolvedActionForm)
    original_action = action_form.application.target
    assert isinstance(original_action, ResolvedAction)
    unavailable_step = replace(resolved.trace.steps[0], realization_ids=())
    synthetic_action = ResolvedAction(
        root=resolved.root,
        definition=original_action.definition,
        contract=original_action.contract,
        realization_ids=original_action.realization_ids,
        trace=ResolutionTrace(
            anchor=resolved.trace.anchor,
            steps=(unavailable_step, original_action.trace.steps[-1]),
        ),
    )
    path_failure = plan_action(
        synthetic_action,
        action_form.application.arguments,
        cast(PlanningWorld, world),
    )
    assert path_failure.artifact is None
    assert isinstance(path_failure.failure, NoApplicableRealization)
