"""Branched, source-first semantic transitions for the V0 workbench."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, fields, is_dataclass
from enum import Enum
from typing import cast

from grimoire.model import (
    ActionProposal,
    ActionReport,
    ActionSucceeded,
    Admitted,
    AppraisalJudgment,
    CommitmentCommitted,
    CommitmentDisposition,
    CommitmentNotApplicable,
    CommitmentWithheld,
    Invalid,
    ObligationJudgment,
    OperationalFailure,
    PartialCompletion,
    PipelineArtifact,
    PipelineReport,
    PlannedAction,
    PlannedLocation,
    PlannedOperation,
    PreparationFingerprint,
    PreparationFingerprintData,
    PreparedReplacement,
    Provenance,
    RealizationConformanceViolation,
    RealizationSelection,
    RelationshipContract,
    ReplacementBasis,
    ResolvedOperation,
    ResourceAccountingDiscrepancy,
    ResourceEstimate,
    ResourceJudgment,
    ResultObligation,
    SemanticDefinition,
    SourceDocument,
    StageKind,
    StageRequiresPerformance,
    UnboundLocationAnchor,
    ValueProduced,
)
from grimoire.planning import (
    PlanningResult,
    PlanningWorld,
    plan_action,
    plan_location,
    plan_operation,
)
from grimoire.replacement import commit_replacement, prepare_replacement
from grimoire.resolution import (
    CheckedForm,
    ResolvedActionForm,
    ResolvedApplication,
    ResolvedExpressionForm,
    ResolvedForm,
    ResolvedUpdateForm,
    check_resolved_form,
    resolve_form,
)
from grimoire.runtime import (
    ActionPerformance,
    OperationEvaluation,
    appraise_action,
    evaluate_operation,
    form_action_proposal,
    perform_admitted_action,
    unperformed_commitment,
)
from grimoire.syntax import ReaderError, parse_source
from grimoire.world import RuntimeWorld


@dataclass(frozen=True, slots=True, kw_only=True)
class PipelineFailure:
    """An explained semantic stop retained as an ordinary report artifact."""

    phase: StageKind
    reason: str

    def __post_init__(self) -> None:
        if not self.reason.strip():
            raise ValueError("pipeline failure reason cannot be empty")


@dataclass(slots=True)
class _Working:
    source: SourceDocument
    world: RuntimeWorld
    through: StageKind | None
    artifacts: list[PipelineArtifact]
    syntax: object | None = None
    checked: CheckedForm | None = None
    location_plan: PlanningResult[PlannedLocation] | None = None
    operation_plan: PlanningResult[PlannedOperation] | None = None
    action_plan: PlanningResult[PlannedAction] | None = None
    operation_evaluation: OperationEvaluation | None = None
    prepared_replacement: PreparedReplacement | None = None
    proposal: ActionProposal | None = None
    appraisal: AppraisalJudgment | None = None
    fingerprint: PreparationFingerprint | None = None
    stopped: bool = False
    failed: bool = False

    def add(
        self,
        stage: StageKind,
        record_type: str,
        summary: str,
        *records: object,
    ) -> None:
        if self.stopped:
            return
        self.artifacts.append(
            PipelineArtifact(
                stage=stage,
                record_type=record_type,
                summary=summary,
                records=tuple(records),
            )
        )
        if self.through is stage:
            self.stopped = True

    def fail(self, stage: StageKind, reason: str) -> None:
        self.add(stage, "PipelineFailure", reason, PipelineFailure(phase=stage, reason=reason))
        self.failed = True
        self.stopped = True

    def report(self, *, world_after: RuntimeWorld | None = None) -> PipelineReport:
        return PipelineReport(
            source=self.source,
            artifacts=tuple(self.artifacts),
            preparation_fingerprint=self.fingerprint,
            world_after=self.world if world_after is None else world_after,
        )


_PERFORMANCE_STAGES = frozenset(
    {
        StageKind.ACTION_EXECUTED,
        StageKind.SYSTEM_OBSERVED,
        StageKind.CONFORMANCE_CHECKED,
        StageKind.LOCAL_COMMITMENT_DECIDED,
        StageKind.WORLD_TRUST_UPDATED,
        StageKind.LOCAL_REPLACED,
    }
)


def inspect_working(
    source: str,
    world: RuntimeWorld,
    through: str | StageKind | None = None,
) -> PipelineReport:
    """Perform non-committing analysis; even effect stages remain guarded."""

    requested = _stage(through)
    if requested in _PERFORMANCE_STAGES:
        working = _prepare_safe(source, world, through=None, requirements=())
        guard = StageRequiresPerformance(
            requested_stage=requested,
            explanation=(
                f"stage {requested.value!r} requires explicit performance; "
                "inspection left local and System state unchanged"
            ),
        )
        working.add(StageKind.REPORTED, "StageRequiresPerformance", guard.explanation, guard)
        return working.report()
    working = _prepare_safe(source, world, through=requested, requirements=())
    if requested is None or requested is StageKind.REPORTED:
        _report_artifact(working, "safe semantic analysis completed")
    elif not working.stopped and not working.failed:
        working.fail(
            StageKind.REPORTED,
            f"stage {requested.value!r} is inapplicable to this semantic branch",
        )
    return working.report()


def prepare_working(
    source: str,
    world: RuntimeWorld,
    requirements: tuple[str, ...] = (),
) -> PipelineReport:
    """Recompute current planning, replacement preparation, estimates, and appraisal."""

    working = _prepare_safe(source, world, through=None, requirements=requirements)
    _report_artifact(working, "current readiness account completed")
    return working.report()


def perform_working(
    source: str,
    world: RuntimeWorld,
    requirements: tuple[str, ...] = (),
) -> PipelineReport:
    """Freshly prepare, then explicitly perform and complete the accounting tail."""

    working = _prepare_safe(source, world, through=None, requirements=requirements)
    if working.failed or working.checked is None:
        _report_artifact(working, "performance was not ready")
        return working.report()
    resolved = working.checked.resolved
    if isinstance(resolved, ResolvedExpressionForm):
        _report_artifact(working, "pure expression required no performance")
        return working.report()
    if isinstance(resolved, ResolvedUpdateForm) and not resolved.action_requested:
        return _perform_pure_update(working, resolved)
    return _perform_action_branch(working, resolved)


def _prepare_safe(
    source_text: str,
    world: RuntimeWorld,
    *,
    through: StageKind | None,
    requirements: tuple[str, ...],
) -> _Working:
    source = SourceDocument(source_id=_source_identifier(source_text), text=source_text)
    working = _Working(source=source, world=world, through=through, artifacts=[])
    working.add(StageKind.SOURCE, "SourceDocument", "source accepted", source)
    if _halted(working):
        return working
    try:
        syntax = parse_source(source)
    except ReaderError as error:
        working.fail(StageKind.PARSED, str(error))
        return working
    working.syntax = syntax
    working.add(StageKind.PARSED, type(syntax).__name__, "one V0 form parsed", syntax)
    if _halted(working):
        return working
    try:
        resolved = resolve_form(syntax, world)
    except ValueError as error:
        working.fail(StageKind.RESOLVED, str(error))
        return working
    working.add(
        StageKind.RESOLVED,
        type(resolved).__name__,
        "semantic path resolved without selecting a realization",
        resolved,
    )
    if _halted(working):
        return working
    check = check_resolved_form(resolved)
    working.checked = CheckedForm(resolved=resolved, contract=check)
    working.add(
        StageKind.CHECKED,
        "ContractCheck",
        (
            "contract checking succeeded"
            if check.valid
            else f"contract checking failed: {'; '.join(check.reasons)}"
        ),
        check,
    )
    if _halted(working):
        return working
    if not check.valid:
        working.failed = True
        working.stopped = True
        return working

    if isinstance(resolved, ResolvedUpdateForm):
        working.location_plan = plan_location(
            resolved.location,
            cast(PlanningWorld, world),
            caller_requirements=requirements,
        )
        location_records: tuple[object, ...] = (
            *working.location_plan.selections,
            *working.location_plan.obligation_judgments,
            *working.location_plan.resource_estimates,
            *working.location_plan.resource_judgments,
        )
        if working.location_plan.failure is not None:
            location_records += (working.location_plan.failure,)
        if working.location_plan.artifact is not None:
            location_records += (working.location_plan.artifact,)
        working.add(
            StageKind.LOCATION_VALIDATED,
            "LocationPlanning",
            "local target was semantically validated and materialized",
            *location_records,
        )
        if _halted(working):
            return working
        if working.location_plan.failure is not None:
            working.failed = True
            working.stopped = True
            return working

    application = _application(resolved)
    if isinstance(application.target, ResolvedOperation):
        operation_plan = plan_operation(
            application.target,
            application.arguments,
            cast(PlanningWorld, world),
            caller_requirements=requirements,
        )
        working.operation_plan = operation_plan
        _add_planning(working, operation_plan)
        if _halted(working) or operation_plan.failure is not None:
            working.failed = operation_plan.failure is not None
            working.stopped = working.stopped or working.failed
            return working
        operation = operation_plan.artifact
        if operation is None:
            raise AssertionError("successful operation planning lost its artifact")
        evaluation = evaluate_operation(
            operation=operation,
            inputs=application.arguments,
            world=world,
            resource_estimates=_terminal_resource_estimates(
                operation_plan.selected_resource_estimates,
                operation.selection.selected_realization_id,
            ),
            planning_judgments=operation_plan.selected_obligation_judgments,
        )
        working.operation_evaluation = evaluation
        working.add(
            StageKind.VALUE_EVALUATED,
            "OperationEvaluation",
            "selected pure realization evaluated and its result was checked",
            evaluation,
            *((evaluation.result,) if evaluation.result is not None else ()),
        )
        if evaluation.violations:
            working.failed = True
        if _halted(working) or working.failed:
            return working
        if isinstance(resolved, ResolvedUpdateForm):
            _prepare_local_replacement(
                working,
                result=operation.resolved.contract.relationship.result,
                trace_provenance=operation.resolved.trace.steps[-1].provenance,
            )
        _finish_fingerprint(working)
        return working

    action_plan = plan_action(
        application.target,
        application.arguments,
        cast(PlanningWorld, world),
        caller_requirements=requirements,
    )
    working.action_plan = action_plan
    _add_planning(working, action_plan)
    if _halted(working) or action_plan.failure is not None:
        working.failed = action_plan.failure is not None
        working.stopped = working.stopped or working.failed
        return working
    action = action_plan.artifact
    if action is None:
        raise AssertionError("successful action planning lost its artifact")
    if isinstance(resolved, ResolvedUpdateForm):
        _prepare_local_replacement(
            working,
            result=action.resolved.contract.relationship.result,
            trace_provenance=action.resolved.trace.steps[-1].provenance,
        )
        if _halted(working) or working.failed:
            return working
    proposal = form_action_proposal(
        action=action,
        inputs=application.arguments,
        world=world,
        resource_estimates=_terminal_resource_estimates(
            action_plan.selected_resource_estimates,
            action.selection.selected_realization_id,
        ),
        planning_judgments=action_plan.selected_obligation_judgments,
    )
    working.proposal = proposal
    working.add(
        StageKind.ACTION_PROPOSED,
        "ActionProposal",
        "an inspectable action proposal was formed",
        proposal,
    )
    if _halted(working):
        return working
    appraisal = appraise_action(world, proposal)
    working.appraisal = appraisal
    working.add(
        StageKind.APPRAISED,
        type(appraisal).__name__,
        "action appraisal completed without effects",
        appraisal,
    )
    _finish_fingerprint(working)
    return working


def _add_planning(
    working: _Working,
    planning: PlanningResult[PlannedOperation]
    | PlanningResult[PlannedAction]
    | PlanningResult[PlannedLocation],
) -> None:
    records: tuple[object, ...] = (
        *planning.selections,
        *planning.obligation_judgments,
    )
    if planning.failure is not None:
        records += (planning.failure,)
    if planning.artifact is not None:
        records += (planning.artifact,)
    working.add(
        StageKind.REALIZATION_PLANNED,
        "RealizationPlanning",
        "eligibility was filtered and one inspectable selection was recorded",
        *records,
    )
    if _halted(working):
        return
    if planning.resource_estimates or planning.resource_judgments:
        working.add(
            StageKind.RESOURCE_ESTIMATED,
            "ResourceEstimate",
            "declared resource dimensions were estimated under System policy",
            *planning.resource_estimates,
            *planning.resource_judgments,
        )


def _prepare_local_replacement(
    working: _Working,
    *,
    result: ResultObligation | None,
    trace_provenance: tuple[Provenance, ...],
) -> None:
    if working.location_plan is None or working.location_plan.artifact is None:
        working.fail(StageKind.REPLACEMENT_PREPARED, "a local target was not planned")
        return
    if result is None:
        working.fail(StageKind.REPLACEMENT_PREPARED, "behavior has no result obligation")
        return
    location = working.location_plan.artifact
    creating = isinstance(location.resolved.trace.anchor, UnboundLocationAnchor)
    definition: SemanticDefinition | None = None
    context_id: str | None = None
    provenance: tuple[Provenance, ...] = ()
    if creating:
        value_definitions = {
            case.value_definition for case in result.cases if case.value_definition is not None
        }
        if len(value_definitions) == 1:
            definition = working.world.registry.get(next(iter(value_definitions)))
        behavior = _behavior_contract(working)
        context_id = behavior.result_context_id
        provenance = trace_provenance
    prepared = prepare_replacement(
        location=location,
        accepted_result=result,
        state=working.world.local_state,
        replacement_rule_id="grimoire.local.replace",
        binding_definition=definition,
        binding_context_id=context_id,
        binding_provenance=provenance,
    )
    if isinstance(prepared, Invalid):
        working.fail(StageKind.REPLACEMENT_PREPARED, prepared.reason)
        return
    working.prepared_replacement = prepared
    working.add(
        StageKind.REPLACEMENT_PREPARED,
        "PreparedReplacement",
        "local replacement was prepared against the current revision",
        prepared,
    )


def _perform_pure_update(working: _Working, resolved: ResolvedUpdateForm) -> PipelineReport:
    evaluation = working.operation_evaluation
    prepared = working.prepared_replacement
    if evaluation is None or prepared is None:
        _report_artifact(working, "pure update was not ready")
        return working.report()
    source = evaluation.result or Invalid(reason="operation result was not admitted")
    state, disposition = commit_replacement(
        state=working.world.local_state,
        prepared=prepared,
        source=source,
        violations=evaluation.violations,
    )
    world_after = working.world.with_local_state(state)
    world_after = _install_created_root(world_after, prepared, disposition)
    records: list[object] = [disposition]
    if isinstance(evaluation.result, ValueProduced) and evaluation.result.derivation is not None:
        records.append(ReplacementBasis(derivation=evaluation.result.derivation))
    working.add(
        StageKind.LOCAL_COMMITMENT_DECIDED,
        type(disposition).__name__,
        "local commitment received an explicit disposition",
        *records,
    )
    if isinstance(disposition, CommitmentCommitted):
        working.add(
            StageKind.LOCAL_REPLACED,
            "LocalChange",
            "one immutable local structural path was replaced",
            disposition.change,
        )
    _report_artifact(working, "pure update accounting completed", disposition)
    return working.report(world_after=world_after)


def _perform_action_branch(
    working: _Working,
    resolved: ResolvedActionForm | ResolvedUpdateForm,
) -> PipelineReport:
    proposal = working.proposal
    appraisal = working.appraisal
    if proposal is None or appraisal is None:
        _report_artifact(working, "action was not ready")
        return working.report()
    if not isinstance(appraisal, Admitted):
        action_report = ActionReport(
            proposal=proposal,
            appraisal=appraisal,
            execution=None,
            observation=None,
            functional_outcome=None,
            conformance_judgments=(),
            resource_judgments=(),
            commitment=unperformed_commitment(),
        )
        _report_artifact(working, "action was not admitted and caused no change", action_report)
        return working.report()

    performance = perform_admitted_action(
        world=working.world,
        proposal=proposal,
        appraisal=appraisal,
    )
    working.add(
        StageKind.ACTION_EXECUTED,
        "ExecutionRecord",
        "the selected adapter entered performance",
        performance.execution,
    )
    working.add(
        StageKind.SYSTEM_OBSERVED,
        type(performance.observation).__name__,
        "the observer established the best available account of reality",
        performance.observation,
    )
    working.add(
        StageKind.CONFORMANCE_CHECKED,
        "RealizationConformance",
        "result, effects, and resources were checked independently",
        *performance.conformance_judgments,
        *performance.resource_judgments,
    )
    disposition, world_after = _action_commitment(working, resolved, performance)
    action_report = ActionReport(
        proposal=proposal,
        appraisal=appraisal,
        execution=performance.execution,
        observation=performance.observation,
        functional_outcome=performance.functional_outcome,
        conformance_judgments=performance.conformance_judgments,
        resource_judgments=performance.resource_judgments,
        commitment=disposition,
        trust_conditions=performance.trust_conditions,
        trust_changes=performance.trust_changes,
    )
    working.add(
        StageKind.LOCAL_COMMITMENT_DECIDED,
        type(disposition).__name__,
        "local commitment was decided without rewriting the external outcome",
        disposition,
        *(
            (ReplacementBasis(action_report=action_report),)
            if isinstance(resolved, ResolvedUpdateForm)
            else ()
        ),
    )
    if performance.trust_changes:
        working.add(
            StageKind.WORLD_TRUST_UPDATED,
            "WorldTrustChange",
            "the nonconforming realization was explicitly disabled",
            *performance.trust_changes,
            *performance.trust_conditions,
        )
    if isinstance(disposition, CommitmentCommitted):
        working.add(
            StageKind.LOCAL_REPLACED,
            "LocalChange",
            "the successful reported value was committed locally",
            disposition.change,
        )
    _report_artifact(working, "mandatory action accounting tail completed", action_report)
    return working.report(world_after=world_after)


def _action_commitment(
    working: _Working,
    resolved: ResolvedActionForm | ResolvedUpdateForm,
    performance: ActionPerformance,
) -> tuple[CommitmentDisposition, RuntimeWorld]:
    world_after = performance.world_after
    if isinstance(resolved, ResolvedActionForm):
        return CommitmentNotApplicable(reason="an action form has no local target"), world_after
    prepared = working.prepared_replacement
    if prepared is None:
        return CommitmentNotApplicable(reason="no local replacement was prepared"), world_after
    violations = tuple(
        item
        for item in performance.conformance_judgments
        if isinstance(item, RealizationConformanceViolation)
    )
    if (
        any(
            isinstance(item, ResourceAccountingDiscrepancy)
            for item in performance.resource_judgments
        )
        and not violations
    ):
        return (
            CommitmentWithheld(reason="resource accounting did not conform"),
            world_after,
        )
    if performance.reported_value is None:
        if isinstance(performance.functional_outcome, (OperationalFailure, PartialCompletion)):
            return (
                CommitmentNotApplicable(
                    reason="the declared execution outcome contains no successful value"
                ),
                world_after,
            )
        return (
            CommitmentWithheld(reason="no established conforming successful value is available"),
            world_after,
        )
    source = ActionSucceeded(
        proposal_id=performance.functional_outcome.proposal_id,
        reported_value=performance.reported_value,
    )
    state, disposition = commit_replacement(
        state=world_after.local_state,
        prepared=prepared,
        source=source,
        violations=violations,
    )
    world_after = world_after.with_local_state(state)
    world_after = _install_created_root(world_after, prepared, disposition)
    return disposition, world_after


def _install_created_root(
    world: RuntimeWorld,
    prepared: PreparedReplacement,
    disposition: CommitmentDisposition,
) -> RuntimeWorld:
    if not isinstance(disposition, CommitmentCommitted):
        return world
    if not isinstance(prepared.target.resolved.trace.anchor, UnboundLocationAnchor):
        return world
    definition = prepared.binding_definition
    context_id = prepared.binding_context_id
    if definition is None or context_id is None:
        raise AssertionError("committed root creation lost semantic metadata")
    return world.with_created_root(
        name=prepared.target.resolved.path[0],
        definition=definition,
        context_id=context_id,
        provenance=prepared.binding_provenance,
    )


def _finish_fingerprint(working: _Working) -> None:
    if working.failed or working.stopped:
        return
    working.fingerprint = _fingerprint(working)


def _fingerprint(working: _Working) -> PreparationFingerprint:
    resolved = working.checked.resolved if working.checked is not None else None
    selections = _selections(working)
    meanings: set[str] = set()
    result: ResultObligation | None = None
    expected_effects: tuple[str, ...] = ()
    obligations: object = ()
    if resolved is not None:
        application = _application(resolved)
        meanings.update(step.meaning_key.value for step in application.trace.steps)
        anchor = application.trace.anchor
        definition = getattr(anchor, "definition", None)
        if isinstance(definition, SemanticDefinition):
            meanings.add(definition.meaning_key.value)
        contract = application.target.contract.relationship
        obligations = contract
        result = contract.result
        expected_effects = tuple(sorted(item.effect.value for item in contract.effects))
    judgments: tuple[object, ...] = (
        *_planning_judgments(working),
        *((working.appraisal,) if working.appraisal is not None else ()),
    )
    data = PreparationFingerprintData(
        source_id=working.source.source_id,
        source_text=working.source.text,
        fixture_id=working.world.fixture_basis.identifier,
        fixture_options_json=working.world.fixture_basis.options_json,
        local_revision=working.world.local_state.revision,
        system_revisions=(("world", working.world.system_revision),),
        resolved_meanings=tuple(sorted(meanings)),
        target_basis_json=_canonical_json(working.prepared_replacement),
        selected_realization_ids=tuple(sorted(item.selected_realization_id for item in selections)),
        caller_requirements=tuple(
            sorted(
                {
                    requirement
                    for selection in selections
                    for requirement in selection.caller_requirements
                }
            )
        ),
        obligations_json=_canonical_json(obligations),
        judgments_json=_canonical_json(judgments),
        resource_estimates_json=_canonical_json(_planning_resource_estimates(working)),
        resource_policy_json=_canonical_json(working.world.system_policy),
        expected_effects=expected_effects,
        result_cases_json=_canonical_json(() if result is None else result.cases),
        replacement_rule_id=(
            None
            if working.prepared_replacement is None
            else working.prepared_replacement.replacement_rule_id
        ),
    )
    canonical = _canonical_json(data)
    return PreparationFingerprint(
        algorithm="sha256-canonical-json-v1",
        digest=hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        data=data,
    )


def _source_identifier(source_text: str) -> str:
    """Give every source body a deterministic identity without relying on a host path."""

    digest = hashlib.sha256(source_text.encode("utf-8")).hexdigest()
    return f"source:sha256:{digest}"


def _selections(working: _Working) -> tuple[RealizationSelection, ...]:
    result: list[RealizationSelection] = []
    for planning in (
        working.location_plan,
        working.operation_plan,
        working.action_plan,
    ):
        if planning is not None:
            result.extend(planning.selections)
    return tuple(result)


def _planning_judgments(
    working: _Working,
) -> tuple[ObligationJudgment | ResourceJudgment, ...]:
    result: list[ObligationJudgment | ResourceJudgment] = []
    for planning in (
        working.location_plan,
        working.operation_plan,
        working.action_plan,
    ):
        if planning is not None:
            result.extend(planning.obligation_judgments)
            result.extend(planning.resource_judgments)
    return tuple(result)


def _planning_resource_estimates(working: _Working) -> tuple[ResourceEstimate, ...]:
    result: list[ResourceEstimate] = []
    for planning in (
        working.location_plan,
        working.operation_plan,
        working.action_plan,
    ):
        if planning is not None:
            result.extend(planning.resource_estimates)
    return tuple(result)


def _terminal_resource_estimates(
    estimates: tuple[ResourceEstimate, ...],
    selected_realization_id: str,
) -> tuple[ResourceEstimate, ...]:
    return tuple(
        estimate for estimate in estimates if estimate.realization_id == selected_realization_id
    )


def _behavior_contract(working: _Working) -> RelationshipContract:
    if working.operation_plan is not None and working.operation_plan.artifact is not None:
        return working.operation_plan.artifact.resolved.contract.relationship
    if working.action_plan is not None and working.action_plan.artifact is not None:
        return working.action_plan.artifact.resolved.contract.relationship
    raise AssertionError("replacement preparation has no behavior contract")


def _application(resolved: ResolvedForm) -> ResolvedApplication:
    return resolved.application


def _halted(working: _Working) -> bool:
    """Read mutable stop state between stage transitions."""

    return working.stopped


def _stage(value: str | StageKind | None) -> StageKind | None:
    if value is None or isinstance(value, StageKind):
        return value
    normalized = value.strip().lower().replace("-", "_")
    aliases = {
        "parse": StageKind.PARSED,
        "resolve": StageKind.RESOLVED,
        "check": StageKind.CHECKED,
        "evaluate": StageKind.VALUE_EVALUATED,
        "appraise": StageKind.APPRAISED,
        "execute": StageKind.ACTION_EXECUTED,
        "observe": StageKind.SYSTEM_OBSERVED,
        "commit": StageKind.LOCAL_COMMITMENT_DECIDED,
        "report": StageKind.REPORTED,
    }
    try:
        if normalized in aliases:
            return aliases[normalized]
        return StageKind(normalized)
    except ValueError as error:
        raise ValueError(f"unknown pipeline stage {value!r}") from error


def _report_artifact(working: _Working, summary: str, *records: object) -> None:
    if working.stopped and working.through is not StageKind.REPORTED:
        return
    if any(item.stage is StageKind.REPORTED for item in working.artifacts):
        return
    working.stopped = False
    working.add(StageKind.REPORTED, "PipelineReport", summary, *records)


def _canonical_json(value: object) -> str:
    return json.dumps(
        _project(value),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


def _project(value: object) -> object:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, Enum):
        return _project(value.value)
    if is_dataclass(value) and not isinstance(value, type):
        record: dict[str, object] = {"$record": type(value).__name__}
        for item in fields(value):
            if item.metadata.get("serialize", True):
                record[item.name] = _project(getattr(value, item.name))
        return record
    if isinstance(value, tuple | list):
        return [_project(item) for item in value]
    if isinstance(value, frozenset | set):
        items = [_project(item) for item in value]
        return sorted(items, key=lambda item: json.dumps(item, sort_keys=True))
    if isinstance(value, dict) and all(isinstance(key, str) for key in value):
        return {key: _project(item) for key, item in sorted(value.items())}
    raise TypeError(f"cannot fingerprint host value {type(value).__name__}")


__all__ = [
    "PipelineFailure",
    "inspect_working",
    "perform_working",
    "prepare_working",
]
