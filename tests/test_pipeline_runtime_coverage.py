from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from enum import IntEnum, StrEnum
from typing import cast

import pytest

import grimoire.pipeline as pipeline
import grimoire.runtime as runtime
from grimoire.boundary import FixtureRequest
from grimoire.fixtures import fixture_registry
from grimoire.model import (
    Absent,
    ActionProposal,
    ActionSucceeded,
    Admitted,
    CommitmentCommitted,
    CommitmentNotApplicable,
    CommitmentWithheld,
    ConformanceCategory,
    IntegerValue,
    Invalid,
    MeaningKey,
    Name,
    ObligationConclusion,
    ObservationContradictory,
    ObservationEstablished,
    ObservationPartial,
    ObservationUnavailable,
    OperationalFailure,
    OutcomeUncertain,
    PartialCompletion,
    PlannedOperation,
    PreparedReplacement,
    RealizationConformanceViolation,
    ResolvedAction,
    ResolvedInput,
    ResolvedOperation,
    ResourceAccountingDiscrepancy,
    ResourceEstimate,
    ResourceObservation,
    ResultKind,
    SerializationStatus,
    SourceDocument,
    StageKind,
    SystemChange,
    TextValue,
    ValueProduced,
)
from grimoire.planning import PlanningWorld, plan_action, plan_location, plan_operation
from grimoire.resolution import ResolvedExpressionForm, ResolvedUpdateForm, resolve_form
from grimoire.runtime import (
    ActionPerformance,
    ResultClassification,
    appraise_action,
    evaluate_operation,
    form_action_proposal,
    perform_admitted_action,
)
from grimoire.syntax import parse
from grimoire.world import (
    ActionExecutor,
    ActionObserver,
    HostActionExecution,
    HostActionObservation,
    OperationHandler,
    ResultClassifier,
    RuntimeWorld,
)


def _world(options: Mapping[str, object] | None = None) -> RuntimeWorld:
    return fixture_registry().load(
        FixtureRequest(
            fixture="canonical_messenger",
            fixture_options={} if options is None else options,
        )
    )


def _operation(
    world: RuntimeWorld,
    source: str = "player.inventory.contains(key)",
) -> tuple[PlannedOperation, tuple[ResolvedInput, ...], tuple[ResourceEstimate, ...]]:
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
    return planned.artifact, resolved.application.arguments, planned.resource_estimates


def _action(world: RuntimeWorld) -> tuple[ActionProposal, Admitted]:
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
    assert isinstance(appraisal, Admitted)
    return proposal, appraisal


def _operation_handler_world(world: RuntimeWorld, handler: OperationHandler) -> RuntimeWorld:
    identifier = "canonical.collection.contains.linear"
    return replace(
        world,
        operation_handlers=tuple(
            replace(binding, handler=handler) if binding.identifier == identifier else binding
            for binding in world.operation_handlers
        ),
    )


def _classifier_world(
    world: RuntimeWorld,
    classifier_id: str,
    handler: ResultClassifier,
) -> RuntimeWorld:
    return replace(
        world,
        result_classifiers=tuple(
            replace(binding, handler=handler) if binding.identifier == classifier_id else binding
            for binding in world.result_classifiers
        ),
    )


def _executor_world(world: RuntimeWorld, handler: ActionExecutor) -> RuntimeWorld:
    return replace(
        world,
        action_executors=tuple(
            replace(binding, handler=handler)
            if binding.identifier == "canonical.messenger.memory.v1"
            else binding
            for binding in world.action_executors
        ),
    )


def _observer_world(world: RuntimeWorld, handler: ActionObserver) -> RuntimeWorld:
    return replace(
        world,
        action_observers=tuple(
            replace(binding, handler=handler)
            if binding.identifier == "canonical.messenger.memory.v1"
            else binding
            for binding in world.action_observers
        ),
    )


def _perform(
    world: RuntimeWorld, proposal: ActionProposal, appraisal: Admitted
) -> ActionPerformance:
    return perform_admitted_action(world=world, proposal=proposal, appraisal=appraisal)


def test_result_classification_rejects_impossible_family_claims() -> None:
    with pytest.raises(ValueError, match="two result families"):
        ResultClassification(
            result_case=None,
            expression_result=Invalid(reason="bad"),
            functional_outcome=OperationalFailure(proposal_id="p", reason="bad"),
        )
    with pytest.raises(ValueError, match="declared case"):
        ResultClassification(result_case=None, expression_result=Invalid(reason="bad"))


def test_operation_missing_input_is_a_declared_invalid_result() -> None:
    world = _world()
    operation, _inputs, estimates = _operation(world)

    evaluated = evaluate_operation(
        operation=operation,
        inputs=(),
        world=world,
        resource_estimates=estimates,
    )

    assert isinstance(evaluated.result, Invalid)
    assert evaluated.violations == ()
    assert any(
        judgment.conclusion.value == "unsatisfied"
        for judgment in evaluated.invocation.contract_judgments
    )


@pytest.mark.parametrize("failure", ["missing", "raised"])
def test_operation_handler_boundary_failures_become_conformance_evidence(failure: str) -> None:
    world = _world()
    operation, inputs, estimates = _operation(world)
    if failure == "missing":
        world = replace(world, operation_handlers=())
    else:

        def explode(_receiver: object, _arguments: object) -> object:
            raise RuntimeError("host operation failed")

        world = _operation_handler_world(world, cast(OperationHandler, explode))

    evaluated = evaluate_operation(
        operation=operation,
        inputs=inputs,
        world=world,
        resource_estimates=estimates,
    )

    assert evaluated.result is None
    assert evaluated.violations
    assert evaluated.occurrence.serialization_status is SerializationStatus.SERIALIZED


@pytest.mark.parametrize("failure", ["missing", "raised", "wrong_shape"])
def test_operation_classifier_boundary_failures_are_distinct(failure: str) -> None:
    world = _world()
    operation, inputs, estimates = _operation(world)
    if failure == "missing":
        world = replace(world, result_classifiers=())
    elif failure == "raised":

        def explode(_raw: object, _realization: str, _proposal: str | None) -> object:
            raise LookupError("classifier failed")

        world = _classifier_world(world, "canonical.classify.contains", explode)
    else:
        world = _classifier_world(
            world,
            "canonical.classify.contains",
            lambda _raw, _realization, _proposal: "not a classification",
        )

    evaluated = evaluate_operation(
        operation=operation,
        inputs=inputs,
        world=world,
        resource_estimates=estimates,
    )

    assert evaluated.result is None
    assert len(evaluated.violations) == 1
    assert evaluated.violations[0].category is ConformanceCategory.RESULT_FAMILY


def test_operation_classifier_checks_case_family_kind_and_definition() -> None:
    world = _world()
    operation, inputs, estimates = _operation(world)
    value_case = next(
        case for case in operation.resolved.contract.results if case.kind is ResultKind.VALUE
    )

    classifiers: tuple[ResultClassifier, ...] = (
        lambda _raw, _rid, _pid: ResultClassification(result_case=None),
        lambda _raw, _rid, _pid: ResultClassification(
            result_case=value_case,
            expression_result=Absent(reason="wrong family"),
        ),
        lambda _raw, _rid, _pid: ResultClassification(
            result_case=value_case,
            expression_result=ValueProduced(value=IntegerValue(value=1)),
        ),
        lambda _raw, _rid, _pid: ResultClassification(
            result_case=value_case,
            expression_result=ValueProduced(value=TextValue(value="wrong")),
            value_definition=MeaningKey(value="other:definition"),
        ),
    )

    violations: set[ConformanceCategory] = set()
    for classifier in classifiers:
        changed = _classifier_world(world, "canonical.classify.contains", classifier)
        evaluated = evaluate_operation(
            operation=operation,
            inputs=inputs,
            world=changed,
            resource_estimates=estimates,
        )
        violations.update(item.category for item in evaluated.violations)

    assert ConformanceCategory.RESULT_FAMILY in violations
    assert ConformanceCategory.VALUE_KIND in violations


def test_absent_operation_result_retains_cost_evidence() -> None:
    world = _world()
    operation, inputs, estimates = _operation(world, "record.at(missing)")

    evaluated = evaluate_operation(
        operation=operation,
        inputs=inputs,
        world=world,
        resource_estimates=estimates,
    )

    assert isinstance(evaluated.result, Absent)
    assert evaluated.result.cost is not None


def test_action_appraisal_handles_missing_and_failing_obligation_rules() -> None:
    world = _world()
    proposal, _appraisal = _action(world)

    missing = appraise_action(replace(world, obligation_evaluators=()), proposal)

    def explode(_obligation: object, _proposal: ActionProposal, _world: RuntimeWorld) -> object:
        raise RuntimeError("policy host failed")

    broken = replace(
        world,
        obligation_evaluators=tuple(
            replace(binding, handler=explode) for binding in world.obligation_evaluators
        ),
    )
    raised = appraise_action(broken, proposal)

    assert type(missing).__name__ == "Denied"
    assert type(raised).__name__ == "Denied"
    assert sum(bool(getattr(judgment, "unknown_facts", ())) for judgment in missing.judgments) == 2
    assert sum(bool(getattr(judgment, "unknown_facts", ())) for judgment in raised.judgments) == 2


def test_action_performance_rejects_mismatched_appraisal_and_missing_realization() -> None:
    world = _world()
    proposal, appraisal = _action(world)
    with pytest.raises(ValueError, match="identifiers must agree"):
        _perform(world, proposal, replace(appraisal, proposal_id="another"))
    with pytest.raises(ValueError, match="realization is unavailable"):
        _perform(replace(world, action_realizations=()), proposal, appraisal)


@pytest.mark.parametrize("failure", ["missing", "raised", "wrong_shape"])
def test_action_executor_boundary_failures_still_run_observation_and_accounting(
    failure: str,
) -> None:
    world = _world()
    proposal, appraisal = _action(world)
    if failure == "missing":
        changed = replace(world, action_executors=())
    elif failure == "raised":

        def explode(_proposal: ActionProposal, _state: object) -> HostActionExecution:
            raise OSError("adapter failed")

        changed = _executor_world(world, explode)
    else:
        changed = _executor_world(
            world,
            cast(ActionExecutor, lambda _proposal, _state: "wrong shape"),
        )

    performance = _perform(changed, proposal, appraisal)

    assert performance.execution.reported_occurrence is not None
    assert performance.trust_changes
    assert isinstance(performance.functional_outcome, OutcomeUncertain)


@pytest.mark.parametrize("failure", ["missing", "raised", "wrong_shape"])
def test_action_observer_boundary_failures_disable_realization(failure: str) -> None:
    world = _world()
    proposal, appraisal = _action(world)
    if failure == "missing":
        changed = replace(world, action_observers=())
    elif failure == "raised":

        def explode(
            _proposal: ActionProposal,
            _state: object,
            _execution: HostActionExecution,
        ) -> HostActionObservation:
            raise OSError("observer failed")

        changed = _observer_world(world, explode)
    else:
        changed = _observer_world(
            world,
            cast(ActionObserver, lambda _proposal, _state, _execution: "wrong shape"),
        )

    performance = _perform(changed, proposal, appraisal)

    assert isinstance(performance.observation, ObservationUnavailable)
    assert isinstance(performance.functional_outcome, OutcomeUncertain)
    assert performance.trust_conditions


@pytest.mark.parametrize("failure", ["missing", "raised", "wrong_shape"])
def test_action_classifier_boundary_failures_complete_the_accounting_tail(failure: str) -> None:
    world = _world()
    proposal, appraisal = _action(world)
    if failure == "missing":
        changed = replace(world, result_classifiers=())
    elif failure == "raised":

        def explode(_raw: object, _realization: str, _proposal: str | None) -> object:
            raise RuntimeError("classifier failed")

        changed = _classifier_world(world, "canonical.classify.action", explode)
    else:
        changed = _classifier_world(
            world,
            "canonical.classify.action",
            lambda _raw, _realization, _proposal: object(),
        )

    performance = _perform(changed, proposal, appraisal)

    assert isinstance(performance.functional_outcome, OutcomeUncertain)
    assert any(
        isinstance(item, RealizationConformanceViolation)
        and item.category is ConformanceCategory.RESULT_FAMILY
        for item in performance.conformance_judgments
    )
    assert performance.trust_changes


def test_action_classifier_checks_proposal_identity_and_value_definition() -> None:
    world = _world()
    proposal, appraisal = _action(world)
    original = world.result_classifier("canonical.classify.action")
    assert original is not None

    def wrong(raw: object, realization_id: str, proposal_id: str | None) -> object:
        classified = original(raw, realization_id, proposal_id)
        assert isinstance(classified, ResultClassification)
        outcome = classified.functional_outcome
        assert isinstance(outcome, ActionSucceeded)
        return replace(
            classified,
            functional_outcome=replace(outcome, proposal_id="another-proposal"),
            value_definition=MeaningKey(value="other:value"),
        )

    performance = _perform(
        _classifier_world(world, "canonical.classify.action", wrong),
        proposal,
        appraisal,
    )
    categories = {
        item.category
        for item in performance.conformance_judgments
        if isinstance(item, RealizationConformanceViolation)
    }

    assert ConformanceCategory.PROPOSAL_IDENTITY in categories
    assert ConformanceCategory.VALUE_DEFINITION in categories
    assert performance.reported_value is None


def test_effect_validation_covers_missing_failure_partial_and_contradictory_accounts() -> None:
    world = _world()
    proposal, _appraisal = _action(world)
    realization_id = proposal.action.selection.selected_realization_id
    expected = proposal.expected_effects[0]
    change = SystemChange(
        system=expected.system,
        effect=expected.effect,
        description="observed effect",
        before_revision=0,
        after_revision=1,
    )
    established_empty = ObservationEstablished(
        system_changes=(),
        resource_observations=(),
        observer_id="observer",
    )
    established_change = ObservationEstablished(
        system_changes=(change,),
        resource_observations=(),
        observer_id="observer",
    )
    missing, _ = runtime._validate_effects(
        proposal=proposal,
        observation=established_empty,
        realization_id=realization_id,
        reported_outcome=ActionSucceeded(proposal_id=proposal.identifier),
    )
    failed_after_effect, _ = runtime._validate_effects(
        proposal=proposal,
        observation=established_change,
        realization_id=realization_id,
        reported_outcome=OperationalFailure(proposal_id=proposal.identifier, reason="failed"),
    )
    partial = ObservationPartial(
        system_changes=(change,),
        resource_observations=(),
        observer_id="observer",
        unknown_facts=("more effects may exist",),
    )
    contradictory = ObservationContradictory(
        system_changes=(change,),
        resource_observations=(),
        observer_id="observer",
        contradictions=("two sensors disagree",),
    )
    _, partial_judgment = runtime._validate_effects(
        proposal=proposal,
        observation=partial,
        realization_id=realization_id,
        reported_outcome=PartialCompletion(proposal_id=proposal.identifier, reason="partial"),
    )
    _, contradictory_judgment = runtime._validate_effects(
        proposal=proposal,
        observation=contradictory,
        realization_id=realization_id,
        reported_outcome=None,
    )

    assert missing
    assert failed_after_effect
    assert partial_judgment.unknown_facts
    assert contradictory_judgment.unknown_facts


def test_resource_accounting_covers_missing_mismatched_and_matching_dimensions() -> None:
    world = _world()
    proposal, _appraisal = _action(world)
    estimate = proposal.resource_estimates[0]
    extra = MeaningKey(value="test:extra-resource")
    observations = (
        ResourceObservation(
            realization_id=estimate.realization_id,
            dependency=estimate.dependency,
            amount=estimate.amount + 1,
            unit=estimate.unit,
            observer_id="observer",
        ),
        ResourceObservation(
            realization_id=estimate.realization_id,
            dependency=extra,
            amount=1,
            unit="items",
            observer_id="observer",
        ),
    )
    mismatched = runtime._account_resources(
        proposal=proposal,
        observation=ObservationEstablished(
            system_changes=(),
            resource_observations=observations,
            observer_id="observer",
        ),
    )
    matching = runtime._account_resources(
        proposal=proposal,
        observation=ObservationEstablished(
            system_changes=(),
            resource_observations=(
                ResourceObservation(
                    realization_id=estimate.realization_id,
                    dependency=estimate.dependency,
                    amount=estimate.amount,
                    unit=estimate.unit,
                    observer_id="observer",
                ),
            ),
            observer_id="observer",
        ),
    )
    unavailable = runtime._account_resources(
        proposal=proposal,
        observation=ObservationUnavailable(observer_id="observer", reason="offline"),
    )

    assert sum(isinstance(item, ResourceAccountingDiscrepancy) for item in mismatched) == 2
    assert not any(isinstance(item, ResourceAccountingDiscrepancy) for item in matching)
    assert isinstance(unavailable[0], ResourceAccountingDiscrepancy)


def test_reported_occurrence_and_projection_cover_safe_and_unsafe_host_values() -> None:
    @dataclass(frozen=True)
    class Evidence:
        visible: object
        hidden: object = field(default=None, metadata={"serialize": False})

    class Marker(StrEnum):
        VALUE = "value"

    safe = runtime.reported_occurrence(
        {
            "record": Evidence(visible=(Marker.VALUE, frozenset({"b", "a"}))),
            "name": Name(text="n"),
        },
        realization_id="r",
        proposal_id="p",
    )
    unsafe = runtime.reported_occurrence(object(), realization_id="r", proposal_id="p")

    assert safe.serialization_status is SerializationStatus.SERIALIZED
    assert safe.stable_representation is not None
    assert "hidden" not in safe.stable_representation
    assert unsafe.serialization_status is SerializationStatus.UNAVAILABLE
    assert unsafe.stable_representation is None
    with pytest.raises(TypeError, match="unsafe host value"):
        runtime._safe_projection({1: "non-string-key"})


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("player.inventory.contains(key)", "pure expression required no performance"),
        ("player.health <- player.health.subtract(10)", "pure update accounting completed"),
        ("do messenger.send(message)", "mandatory action accounting tail completed"),
    ],
)
def test_perform_pipeline_covers_all_semantic_branches(source: str, expected: str) -> None:
    report = pipeline.perform_working(source, _world())

    assert any(expected in artifact.summary for artifact in report.artifacts)


def test_pipeline_failures_and_noncommitting_stage_boundaries_are_explicit() -> None:
    world = _world()
    malformed = pipeline.perform_working("player.inventory.contains(", world)
    unknown = pipeline.perform_working("unknown.value(call)", world)
    invalid_action_use = pipeline.perform_working("messenger.send(message)", world)
    inapplicable = pipeline.inspect_working(
        "player.inventory.contains(key)", world, through=StageKind.APPRAISED
    )
    guarded = pipeline.inspect_working(
        "do messenger.send(message)", world, through="local-replaced"
    )

    assert malformed.world_after is world
    assert unknown.world_after is world
    assert invalid_action_use.world_after is world
    assert any(type(record).__name__ == "PipelineFailure" for record in malformed.records)
    assert any(type(record).__name__ == "PipelineFailure" for record in unknown.records)
    assert any(getattr(record, "valid", True) is False for record in invalid_action_use.records)
    assert any("inapplicable" in artifact.summary for artifact in inapplicable.artifacts)
    assert any(type(record).__name__ == "StageRequiresPerformance" for record in guarded.records)


def test_pipeline_pure_absence_and_root_metadata_failure_do_not_commit() -> None:
    world = _world()
    absent = pipeline.perform_working("player.health <- record.at(missing)", world)
    root_without_definition = pipeline.prepare_working(
        "answer <- player.health.subtract(10)", world
    )

    assert absent.local_changes == ()
    assert isinstance(absent.records[-1], CommitmentNotApplicable)
    assert root_without_definition.local_changes == ()
    assert any(
        type(record).__name__ == "PipelineFailure" for record in root_without_definition.records
    )


def test_pipeline_action_denial_failure_partial_and_resource_discrepancy_dispositions() -> None:
    denied = pipeline.perform_working(
        "receipt <- do messenger.send(message)",
        _world({"actor_authority": ()}),
    )
    failed = pipeline.perform_working(
        "receipt <- do messenger.send(message)",
        _world({"fault": "before_effect"}),
    )
    partial = pipeline.perform_working(
        "receipt <- do messenger.send(message)",
        _world({"fault": "after_effect_before_result"}),
    )
    discrepancy = pipeline.perform_working(
        "receipt <- do messenger.send(message)",
        _world({"fault": "inaccurate_resource"}),
    )

    assert denied.action_report is not None
    assert failed.action_report is not None
    assert partial.action_report is not None
    assert discrepancy.action_report is not None
    assert isinstance(denied.action_report.commitment, CommitmentNotApplicable)
    assert isinstance(failed.action_report.commitment, CommitmentNotApplicable)
    assert isinstance(partial.action_report.commitment, CommitmentNotApplicable)
    assert isinstance(discrepancy.action_report.commitment, CommitmentWithheld)


def test_pipeline_helpers_cover_stops_aliases_reports_and_tagged_projection() -> None:
    world = _world()
    source = SourceDocument(source_id="test", text="x")
    working = pipeline._Working(source=source, world=world, through=StageKind.SOURCE, artifacts=[])
    working.add(StageKind.SOURCE, "SourceDocument", "accepted", source)
    working.add(StageKind.PARSED, "ignored", "ignored")
    assert len(working.artifacts) == 1
    report = working.report(world_after=world)
    assert report.world_after is world

    failed = pipeline._Working(source=source, world=world, through=None, artifacts=[])
    failed.add(StageKind.SOURCE, "SourceDocument", "accepted", source)
    failed.fail(StageKind.PARSED, "reader stopped")
    pipeline._report_artifact(failed, "ignored after stop")
    assert failed.failed and failed.stopped

    with pytest.raises(ValueError, match="cannot be empty"):
        pipeline.PipelineFailure(phase=StageKind.PARSED, reason=" ")
    assert pipeline._stage("parsed") is StageKind.PARSED
    assert pipeline._stage("local-replaced") is StageKind.LOCAL_REPLACED
    assert pipeline._stage(StageKind.CHECKED) is StageKind.CHECKED
    assert pipeline._stage(None) is None
    with pytest.raises(ValueError, match="unknown pipeline stage"):
        pipeline._stage("never")

    projection = pipeline._project(
        {
            "enum": StageKind.SOURCE,
            "record": Name(text="name"),
            "tuple": (1, 2),
            "set": frozenset({"b", "a"}),
        }
    )
    assert isinstance(projection, dict)
    assert projection["record"] == {"$record": "Name", "text": "name"}
    with pytest.raises(TypeError, match="cannot fingerprint"):
        pipeline._project(object())


def test_pipeline_install_created_root_defensive_metadata_assertion() -> None:
    report = pipeline.prepare_working("receipt <- do messenger.send(message)", _world())
    prepared = next(
        record for record in report.records if type(record).__name__ == "PreparedReplacement"
    )
    broken = cast(PreparedReplacement, prepared)
    object.__setattr__(broken, "binding_definition", None)
    change = pipeline.perform_working("receipt <- do messenger.send(message)", _world())
    disposition = next(
        record for record in change.records if isinstance(record, CommitmentCommitted)
    )
    with pytest.raises(AssertionError, match="lost semantic metadata"):
        pipeline._install_created_root(_world(), broken, disposition)


@pytest.mark.parametrize(
    "stage",
    [StageKind.SOURCE, StageKind.PARSED, StageKind.RESOLVED, StageKind.CHECKED],
)
def test_inspection_can_halt_at_each_common_front_half_stage(stage: StageKind) -> None:
    report = pipeline.inspect_working("player.inventory.contains(key)", _world(), through=stage)

    assert report.completed_stages[-1] is stage


@pytest.mark.parametrize(
    ("source", "disabled"),
    [
        ("player.health <- player.health.subtract(10)", "canonical.field.health"),
        ("player.inventory.contains(key)", "canonical.collection.contains.linear"),
        ("do messenger.send(message)", "canonical.messenger.memory.v1"),
    ],
)
def test_pipeline_reports_disabled_location_operation_and_action_plans(
    source: str, disabled: str
) -> None:
    world = _world()
    policy = replace(
        world.system_policy,
        disabled_realizations=frozenset((*world.system_policy.disabled_realizations, disabled)),
    )

    report = pipeline.prepare_working(source, replace(world, system_policy=policy))

    assert any(type(record).__name__ == "NoApplicableRealization" for record in report.records)


def test_pipeline_stops_when_operation_result_is_nonconforming() -> None:
    world = _classifier_world(
        _world(),
        "canonical.classify.contains",
        lambda _raw, _realization, _proposal: object(),
    )

    report = pipeline.perform_working("player.inventory.contains(key)", world)

    assert report.preparation_fingerprint is None
    assert any(getattr(record, "violations", ()) for record in report.records)


def test_private_not_ready_and_replacement_precondition_guards_report_safely() -> None:
    world = _world()
    source = SourceDocument(source_id="test", text="player.health <- x")
    resolved = resolve_form(parse("player.health <- player.health.subtract(10)"), world)
    assert isinstance(resolved, ResolvedUpdateForm)
    working = pipeline._Working(source=source, world=world, through=None, artifacts=[])
    working.add(StageKind.SOURCE, "SourceDocument", "accepted", source)

    pure_report = pipeline._perform_pure_update(working, resolved)
    assert any("not ready" in artifact.summary for artifact in pure_report.artifacts)

    working = pipeline._Working(source=source, world=world, through=None, artifacts=[])
    working.add(StageKind.SOURCE, "SourceDocument", "accepted", source)
    action_report = pipeline._perform_action_branch(working, resolved)
    assert any("not ready" in artifact.summary for artifact in action_report.artifacts)

    working = pipeline._Working(source=source, world=world, through=None, artifacts=[])
    working.add(StageKind.SOURCE, "SourceDocument", "accepted", source)
    pipeline._prepare_local_replacement(working, result=None, trace_provenance=())
    assert working.failed

    location = plan_location(resolved.location, cast(PlanningWorld, world))
    assert location.artifact is not None
    working = pipeline._Working(source=source, world=world, through=None, artifacts=[])
    working.add(StageKind.SOURCE, "SourceDocument", "accepted", source)
    working.location_plan = location
    pipeline._prepare_local_replacement(working, result=None, trace_provenance=())
    assert working.failed


def test_action_commitment_guards_missing_preparation_and_resource_discrepancy() -> None:
    world = _world()
    proposal, appraisal = _action(world)
    performance = _perform(world, proposal, appraisal)
    resolved = resolve_form(parse("receipt <- do messenger.send(message)"), world)
    assert isinstance(resolved, ResolvedUpdateForm)
    source = SourceDocument(source_id="test", text="receipt <- do messenger.send(message)")
    working = pipeline._Working(source=source, world=world, through=None, artifacts=[])

    missing, _ = pipeline._action_commitment(working, resolved, performance)
    assert isinstance(missing, CommitmentNotApplicable)

    prepared_report = pipeline.prepare_working(source.text, world)
    prepared = next(
        record for record in prepared_report.records if isinstance(record, PreparedReplacement)
    )
    working.prepared_replacement = prepared
    estimate = proposal.resource_estimates[0]
    discrepancy = ResourceAccountingDiscrepancy(
        dependency=estimate.dependency,
        estimate=estimate,
        observation=None,
        reason="measurement missing",
    )
    altered = replace(
        performance,
        conformance_judgments=tuple(
            item
            for item in performance.conformance_judgments
            if not isinstance(item, RealizationConformanceViolation)
        ),
        resource_judgments=(discrepancy,),
    )
    withheld, _ = pipeline._action_commitment(working, resolved, altered)
    assert isinstance(withheld, CommitmentWithheld)


def test_runtime_miscellaneous_defensive_helpers() -> None:
    world = _world()
    proposal, _appraisal = _action(world)
    refused_for_inputs = appraise_action(
        world,
        replace(
            proposal,
            obligation_judgments=tuple(
                replace(
                    judgment,
                    conclusion=ObligationConclusion.UNSATISFIED,
                    unknown_facts=(),
                )
                for judgment in proposal.obligation_judgments
            ),
        ),
    )
    assert type(refused_for_inputs).__name__ == "Refused"

    classification, violations = runtime._classify(
        raw=None,
        realization_id="canonical.field.health",
        proposal_id=None,
        world=world,
    )
    assert classification is None and violations
    assert runtime._result_kind(None) is None
    assert runtime._estimate_summary(()) == (
        "the selected realization declares no measured resource dependency"
    )

    class Number(IntEnum):
        ONE = 1

    assert runtime._safe_projection(Number.ONE) == 1
    assert pipeline._project(Number.ONE) == 1


def test_report_artifact_is_idempotent() -> None:
    world = _world()
    source = SourceDocument(source_id="test", text="x")
    working = pipeline._Working(source=source, world=world, through=None, artifacts=[])
    working.add(StageKind.SOURCE, "SourceDocument", "accepted", source)
    pipeline._report_artifact(working, "first")
    pipeline._report_artifact(working, "second")

    assert sum(item.stage is StageKind.REPORTED for item in working.artifacts) == 1
