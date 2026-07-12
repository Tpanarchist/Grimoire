"""The single branched execution pipeline used by every V0 input route."""

from __future__ import annotations

from dataclasses import dataclass
from typing import cast

from grimoire.model import (
    ActionProposal,
    ActionSucceeded,
    Admitted,
    AppraisalJudgment,
    ContractCheck,
    ExecutionOutcome,
    ExpressionResult,
    Invalid,
    LocalChange,
    PipelineArtifact,
    PipelineReport,
    ResolvedAction,
    ResolvedOperation,
    SourceDocument,
    StageKind,
    SystemChange,
    ValueProduced,
)
from grimoire.replacement import replace_location
from grimoire.resolution import (
    CheckedForm,
    ResolutionError,
    ResolvedActionForm,
    ResolvedExpressionForm,
    ResolvedForm,
    ResolvedUpdateForm,
    check_resolved_form,
    resolve_form,
)
from grimoire.runtime import (
    appraise_action,
    evaluate_operation,
    execute_admitted_action,
    form_action_proposal,
    observe_execution,
)
from grimoire.syntax import ReaderError, parse_source
from grimoire.world import ActionExecution, RuntimeWorld


@dataclass(frozen=True, slots=True, kw_only=True)
class Reported:
    """Read-only explanation of the branch that produced the report."""

    branch: str
    summary: str
    requested_stage_explanation: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class PipelineFailure:
    """A front-half failure that never masquerades as an expression result."""

    stage: StageKind
    reason: str

    def __post_init__(self) -> None:
        if self.stage not in {StageKind.PARSED, StageKind.RESOLVED}:
            raise ValueError("a front-half failure must belong to parsing or resolution")
        if not self.reason.strip():
            raise ValueError("a front-half failure requires a reason")


class _Pipeline:
    __slots__ = ("artifacts", "requested", "source", "world")

    def __init__(
        self,
        *,
        source: SourceDocument,
        world: RuntimeWorld,
        requested: StageKind | None,
    ) -> None:
        self.source = source
        self.world = world
        self.requested = requested
        self.artifacts: list[PipelineArtifact] = []

    def add(self, stage: StageKind, summary: str, *records: object) -> None:
        record_type = ", ".join(dict.fromkeys(type(record).__name__ for record in records))
        self.artifacts.append(
            PipelineArtifact(
                stage=stage,
                record_type=record_type or "Explanation",
                summary=summary,
                records=tuple(records),
            )
        )

    def stopped(self, stage: StageKind) -> PipelineReport | None:
        return self.report() if self.requested is stage else None

    def report(self) -> PipelineReport:
        return PipelineReport(
            source=self.source,
            artifacts=tuple(self.artifacts),
            world_after=self.world,
        )

    def finish(
        self, *, branch: str, summary: str, applicable: frozenset[StageKind]
    ) -> PipelineReport:
        explanation = None
        completed = {artifact.stage for artifact in self.artifacts}
        if (
            self.requested is not None
            and self.requested is not StageKind.REPORTED
            and self.requested not in completed
        ):
            if self.requested not in applicable:
                explanation = (
                    f"stage {self.requested.value!r} is not applicable to the {branch} branch"
                )
            else:
                explanation = (
                    f"stage {self.requested.value!r} was not reached by this {branch} result"
                )
        self.add(
            StageKind.REPORTED,
            summary if explanation is None else f"{summary}; {explanation}",
            Reported(
                branch=branch,
                summary=summary,
                requested_stage_explanation=explanation,
            ),
        )
        return self.report()


_COMMON_STAGES = frozenset(
    {
        StageKind.SOURCE,
        StageKind.PARSED,
        StageKind.RESOLVED,
        StageKind.CHECKED,
        StageKind.REPORTED,
    }
)
_EXPRESSION_STAGES = _COMMON_STAGES | {StageKind.VALUE_EVALUATED}
_UPDATE_STAGES = _EXPRESSION_STAGES | {
    StageKind.LOCATION_VALIDATED,
    StageKind.LOCAL_REPLACED,
}
_ACTION_STAGES = _COMMON_STAGES | {
    StageKind.ACTION_PROPOSED,
    StageKind.APPRAISED,
    StageKind.ACTION_EXECUTED,
    StageKind.SYSTEM_OBSERVED,
}
_ACTION_UPDATE_STAGES = _ACTION_STAGES | {
    StageKind.LOCATION_VALIDATED,
    StageKind.LOCAL_REPLACED,
}


def run_pipeline(
    source: str,
    world: object,
    stop_after: str | StageKind | None = None,
) -> PipelineReport:
    """Run one source form through its semantic branch and return all artifacts."""

    if not isinstance(world, RuntimeWorld):
        raise TypeError("the pipeline requires a linked RuntimeWorld")
    requested = _stage(stop_after)
    document = SourceDocument(source_id="<workbench>", text=source)
    run = _Pipeline(source=document, world=world, requested=requested)
    run.add(StageKind.SOURCE, "source accepted", document)
    stopped = run.stopped(StageKind.SOURCE)
    if stopped is not None:
        return stopped

    try:
        syntax = parse_source(document)
    except ReaderError as error:
        failure = PipelineFailure(stage=StageKind.PARSED, reason=str(error))
        run.add(StageKind.PARSED, "source did not match the fixed V0 grammar", failure)
        return run.finish(
            branch="reader failure",
            summary="no semantic branch was selected",
            applicable=frozenset({StageKind.SOURCE, StageKind.PARSED, StageKind.REPORTED}),
        )
    run.add(StageKind.PARSED, "one V0 form parsed", syntax)
    stopped = run.stopped(StageKind.PARSED)
    if stopped is not None:
        return stopped

    try:
        resolved = resolve_form(syntax, world)
    except ResolutionError as error:
        failure = PipelineFailure(stage=StageKind.RESOLVED, reason=str(error))
        run.add(StageKind.RESOLVED, "typed resolution failed", failure)
        return run.finish(
            branch="resolution failure",
            summary="the written form has no valid typed meaning in this context",
            applicable=frozenset(
                {StageKind.SOURCE, StageKind.PARSED, StageKind.RESOLVED, StageKind.REPORTED}
            ),
        )
    run.add(StageKind.RESOLVED, "path resolved left to right with provenance", resolved)
    stopped = run.stopped(StageKind.RESOLVED)
    if stopped is not None:
        return stopped

    contract = check_resolved_form(resolved)
    checked = CheckedForm(resolved=resolved, contract=contract)
    run.add(StageKind.CHECKED, _check_summary(contract), checked)
    stopped = run.stopped(StageKind.CHECKED)
    if stopped is not None:
        return stopped
    if not contract.valid:
        return run.finish(
            branch=_branch_name(resolved),
            summary="contract checking rejected the form before evaluation or execution",
            applicable=_applicable_stages(resolved),
        )

    if isinstance(resolved, ResolvedExpressionForm):
        return _run_expression(run, resolved)
    if isinstance(resolved, ResolvedActionForm):
        return _run_action(run, resolved, location=None)
    if resolved.action_requested:
        return _run_action(run, resolved, location=resolved.location)
    return _run_update(run, resolved)


def _run_expression(run: _Pipeline, resolved: ResolvedExpressionForm) -> PipelineReport:
    target = cast(ResolvedOperation, resolved.application.target)
    result = evaluate_operation(run.world, target, resolved.application.arguments)
    run.add(StageKind.VALUE_EVALUATED, _expression_summary(result), result)
    stopped = run.stopped(StageKind.VALUE_EVALUATED)
    if stopped is not None:
        return stopped
    return run.finish(
        branch="expression",
        summary="the expression reported a value-space result without change",
        applicable=_EXPRESSION_STAGES,
    )


def _run_update(run: _Pipeline, resolved: ResolvedUpdateForm) -> PipelineReport:
    run.add(
        StageKind.LOCATION_VALIDATED,
        "the replaceable local target was validated before evaluation",
        resolved.location,
    )
    stopped = run.stopped(StageKind.LOCATION_VALIDATED)
    if stopped is not None:
        return stopped

    target = cast(ResolvedOperation, resolved.application.target)
    result = evaluate_operation(run.world, target, resolved.application.arguments)
    run.add(StageKind.VALUE_EVALUATED, _expression_summary(result), result)
    stopped = run.stopped(StageKind.VALUE_EVALUATED)
    if stopped is not None:
        return stopped

    if isinstance(result, ValueProduced):
        replacement = replace_location(run.world.local_state, resolved.location, result.value)
        if isinstance(replacement, Invalid):
            run.add(StageKind.REPORTED, "local replacement was invalid", replacement)
            return run.report()
        state, change = replacement
        run.world = run.world.with_local_state(state)
        run.add(StageKind.LOCAL_REPLACED, "one immutable local path was replaced", change)
        stopped = run.stopped(StageKind.LOCAL_REPLACED)
        if stopped is not None:
            return stopped
        summary = "the pure result replaced exactly one local location"
    else:
        summary = "the expression produced no replaceable value; local state is unchanged"
    return run.finish(branch="update", summary=summary, applicable=_UPDATE_STAGES)


def _run_action(
    run: _Pipeline,
    resolved: ResolvedActionForm | ResolvedUpdateForm,
    *,
    location: object | None,
) -> PipelineReport:
    applicable = _ACTION_STAGES if location is None else _ACTION_UPDATE_STAGES
    if isinstance(resolved, ResolvedUpdateForm):
        run.add(
            StageKind.LOCATION_VALIDATED,
            "the local target was validated before proposing the action",
            resolved.location,
        )
        stopped = run.stopped(StageKind.LOCATION_VALIDATED)
        if stopped is not None:
            return stopped

    target = cast(ResolvedAction, resolved.application.target)
    proposal = cast(
        ActionProposal,
        form_action_proposal(run.world, target, resolved.application.arguments),
    )
    run.add(StageKind.ACTION_PROPOSED, "complete action proposal formed", proposal)
    stopped = run.stopped(StageKind.ACTION_PROPOSED)
    if stopped is not None:
        return stopped

    judgment = appraise_action(run.world, proposal)
    run.add(StageKind.APPRAISED, _appraisal_summary(judgment), judgment)
    stopped = run.stopped(StageKind.APPRAISED)
    if stopped is not None:
        return stopped
    if not isinstance(judgment, Admitted):
        return run.finish(
            branch="action update" if location is not None else "action",
            summary="the action did not execute; both local and System state are unchanged",
            applicable=applicable,
        )

    execution = cast(ActionExecution, execute_admitted_action(run.world, proposal, judgment))
    run.add(StageKind.ACTION_EXECUTED, _execution_summary(execution.outcome), execution.outcome)
    run.world = run.world.with_system_state(execution.system_state)
    stopped = run.stopped(StageKind.ACTION_EXECUTED)
    if stopped is not None:
        return stopped

    observed_world, outcome, change = observe_execution(run.world, execution)
    run.world = observed_world
    observation_records: tuple[SystemChange, ...] = () if change is None else (change,)
    run.add(
        StageKind.SYSTEM_OBSERVED,
        "System observation recorded no change" if change is None else change.description,
        *observation_records,
    )
    stopped = run.stopped(StageKind.SYSTEM_OBSERVED)
    if stopped is not None:
        return stopped

    if isinstance(resolved, ResolvedUpdateForm):
        local_change = _bind_action_value(run, resolved, outcome)
        if local_change is not None:
            stopped = run.stopped(StageKind.LOCAL_REPLACED)
            if stopped is not None:
                return stopped
    return run.finish(
        branch="action update" if location is not None else "action",
        summary=_action_report_summary(outcome, change, location is not None),
        applicable=applicable,
    )


def _bind_action_value(
    run: _Pipeline,
    resolved: ResolvedUpdateForm,
    outcome: ExecutionOutcome,
) -> LocalChange | None:
    if not isinstance(outcome, ActionSucceeded) or outcome.reported_value is None:
        return None
    replacement = replace_location(
        run.world.local_state,
        resolved.location,
        outcome.reported_value,
    )
    if isinstance(replacement, Invalid):
        return None
    state, change = replacement
    run.world = run.world.with_local_state(state)
    run.add(
        StageKind.LOCAL_REPLACED,
        "the successful reported value replaced the validated local target",
        change,
    )
    return change


def _stage(stage: str | StageKind | None) -> StageKind | None:
    if stage is None or stage == "all":
        return None
    if isinstance(stage, StageKind):
        return stage
    try:
        return StageKind(stage)
    except ValueError as error:
        raise ValueError(f"unknown pipeline stage: {stage!r}") from error


def _branch_name(resolved: ResolvedForm) -> str:
    if isinstance(resolved, ResolvedExpressionForm):
        return "expression"
    if isinstance(resolved, ResolvedActionForm):
        return "action"
    return "action update" if resolved.action_requested else "update"


def _applicable_stages(resolved: ResolvedForm) -> frozenset[StageKind]:
    if isinstance(resolved, ResolvedExpressionForm):
        return _EXPRESSION_STAGES
    if isinstance(resolved, ResolvedActionForm):
        return _ACTION_STAGES
    return _ACTION_UPDATE_STAGES if resolved.action_requested else _UPDATE_STAGES


def _check_summary(check: ContractCheck) -> str:
    return "contract check admitted the typed form" if check.valid else "; ".join(check.reasons)


def _expression_summary(result: ExpressionResult) -> str:
    return {
        "ValueProduced": "pure application produced a value",
        "Absent": "pure application reported absence",
        "Invalid": "pure application reported invalid input",
    }[type(result).__name__]


def _appraisal_summary(judgment: AppraisalJudgment) -> str:
    return f"action appraisal returned {type(judgment).__name__}"


def _execution_summary(outcome: ExecutionOutcome) -> str:
    return f"action execution returned {type(outcome).__name__}"


def _action_report_summary(
    outcome: ExecutionOutcome,
    change: SystemChange | None,
    binds_local: bool,
) -> str:
    local = " and conditionally considered local binding" if binds_local else ""
    observed = "with a System change" if change is not None else "without a System change"
    return f"reported {type(outcome).__name__} {observed}{local}"


__all__ = ["PipelineFailure", "Reported", "run_pipeline"]
