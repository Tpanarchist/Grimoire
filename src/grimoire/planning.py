"""Deterministic, evidence-producing realization planning without execution."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol, TypeVar, cast

from grimoire.model import (
    ActionRealization,
    CoherentContext,
    DefinitionKind,
    DefinitionRegistry,
    JudgmentEvidence,
    MeaningKey,
    Name,
    NoApplicableRealization,
    ObjectValue,
    ObligationConclusion,
    ObligationJudgment,
    OperationImplementation,
    PlannedAction,
    PlannedLocation,
    PlannedOperation,
    PlannedPathStep,
    RealizationRejection,
    RealizationSelection,
    RelationshipContract,
    ResolutionTrace,
    ResolvedAction,
    ResolvedContext,
    ResolvedInput,
    ResolvedLocation,
    ResolvedOperation,
    ResolvedValue,
    ResourceEstimate,
    ResourceJudgment,
    SemanticDefinition,
    SystemPolicy,
    UnresolvedRealizationSelection,
)

type PlanningFailure = NoApplicableRealization | UnresolvedRealizationSelection
type PlanningDecision = RealizationSelection | PlanningFailure
type MaterializedBehavior = PlannedOperation | PlannedAction


class StructuralRealization(Protocol):
    identifier: str
    meaning_key: MeaningKey
    contract: RelationshipContract
    field: Name
    next_context_id: str
    applicability_rule_id: str
    estimator_id: str
    guarantees: frozenset[MeaningKey]


class ContextRealization(Protocol):
    identifier: str
    meaning_key: MeaningKey
    contract: RelationshipContract
    context_id: str
    applicability_rule_id: str
    estimator_id: str
    guarantees: frozenset[MeaningKey]


type Realization = (
    StructuralRealization | ContextRealization | OperationImplementation | ActionRealization
)
type PlanningReceiver = ResolvedValue | ResolvedContext
type ApplicabilityHandler = Callable[
    [Realization, PlanningReceiver, tuple[ResolvedInput, ...], object, tuple[str, ...]],
    tuple[ObligationJudgment, ...],
]
type ResourceEstimator = Callable[
    [Realization, PlanningReceiver, tuple[ResolvedInput, ...], object],
    tuple[ResourceEstimate, ...],
]


class PlanningWorld(Protocol):
    """Read-only lookup and pure-rule surface used by the planner."""

    @property
    def system_policy(self) -> SystemPolicy: ...

    @property
    def system_state(self) -> object: ...

    def structural_realization(self, identifier: str) -> StructuralRealization | None: ...

    def context_realization(self, identifier: str) -> ContextRealization | None: ...

    def operation_realization(self, identifier: str) -> OperationImplementation | None: ...

    def action_realization(self, identifier: str) -> ActionRealization | None: ...

    def applicability_handler(self, identifier: str) -> ApplicabilityHandler | None: ...

    def estimator(self, identifier: str) -> ResourceEstimator | None: ...

    def context(self, identifier: str) -> CoherentContext | None: ...

    @property
    def registry(self) -> DefinitionRegistry: ...


@dataclass(frozen=True, slots=True, kw_only=True)
class RealizationPlanning:
    """One selection decision and all evidence accumulated while making it."""

    decision: PlanningDecision
    obligation_judgments: tuple[ObligationJudgment, ...]
    resource_estimates: tuple[ResourceEstimate, ...]
    resource_judgments: tuple[ResourceJudgment, ...]
    selected_obligation_judgments: tuple[ObligationJudgment, ...] = ()
    selected_resource_estimates: tuple[ResourceEstimate, ...] = ()
    selected_resource_judgments: tuple[ResourceJudgment, ...] = ()


Artifact = TypeVar("Artifact", PlannedOperation, PlannedAction, PlannedLocation)


@dataclass(frozen=True, slots=True, kw_only=True)
class PlanningResult[Artifact]:
    """A planned artifact or an explicit selection failure with retained evidence."""

    artifact: Artifact | None
    failure: PlanningFailure | None
    selections: tuple[RealizationSelection, ...]
    obligation_judgments: tuple[ObligationJudgment, ...]
    resource_estimates: tuple[ResourceEstimate, ...]
    resource_judgments: tuple[ResourceJudgment, ...]
    selected_obligation_judgments: tuple[ObligationJudgment, ...] = ()
    selected_resource_estimates: tuple[ResourceEstimate, ...] = ()
    selected_resource_judgments: tuple[ResourceJudgment, ...] = ()

    def __post_init__(self) -> None:
        if (self.artifact is None) == (self.failure is None):
            raise ValueError("planning requires exactly one artifact or failure")


class PlanningError(ValueError):
    """A malformed linked world that prevents evidence-preserving planning."""


def _meaning(realization: Realization) -> MeaningKey:
    if isinstance(realization, OperationImplementation):
        return realization.operation
    if isinstance(realization, ActionRealization):
        return realization.action
    return realization.meaning_key


def _realization(
    world: PlanningWorld,
    kind: DefinitionKind,
    identifier: str,
) -> Realization | None:
    if kind is DefinitionKind.VALUE:
        return world.structural_realization(identifier)
    if kind is DefinitionKind.CONTEXT:
        return world.context_realization(identifier)
    if kind is DefinitionKind.OPERATION:
        return world.operation_realization(identifier)
    return world.action_realization(identifier)


def _receiver_reason(contract: RelationshipContract, receiver: PlanningReceiver) -> str | None:
    requirement = contract.receiver
    if requirement is None:
        return None
    if not isinstance(receiver, ResolvedValue):
        return "relationship requires a value receiver"
    if receiver.value.kind in requirement.accepted_kinds:
        return None
    if receiver.definition.meaning_key in requirement.accepted_definitions:
        return None
    accepted = [kind.value for kind in requirement.accepted_kinds]
    accepted.extend(key.value for key in requirement.accepted_definitions)
    return f"receiver requires {', '.join(sorted(accepted))}; received {receiver.value.kind.value}"


def _resource_evidence(
    *,
    realization: Realization,
    contract: RelationshipContract,
    receiver: PlanningReceiver,
    inputs: tuple[ResolvedInput, ...],
    world: PlanningWorld,
) -> tuple[tuple[ResourceEstimate, ...], tuple[ResourceJudgment, ...], tuple[str, ...]]:
    estimator = world.estimator(realization.estimator_id)
    if estimator is None:
        return (), (), (f"resource estimator {realization.estimator_id!r} is unavailable",)
    raw_estimates = cast(object, estimator(realization, receiver, inputs, world.system_state))
    if not isinstance(raw_estimates, tuple):
        return (), (), ("resource estimator returned a mutable result",)
    estimates = cast(tuple[ResourceEstimate, ...], raw_estimates)
    reasons: list[str] = []
    expected = {item.meaning_key: item for item in contract.resources}
    observed: dict[MeaningKey, ResourceEstimate] = {}
    for estimate in estimates:
        if estimate.realization_id != realization.identifier:
            reasons.append("resource estimate identifies another realization")
        if estimate.estimator_id != realization.estimator_id:
            reasons.append("resource estimate identifies another estimator")
        if estimate.dependency not in expected:
            reasons.append(f"undeclared resource estimate {estimate.dependency.value!r}")
        if estimate.dependency in observed:
            reasons.append(f"duplicate resource estimate {estimate.dependency.value!r}")
        observed[estimate.dependency] = estimate
    for dependency in expected:
        if dependency not in observed:
            reasons.append(f"missing resource estimate {dependency.value!r}")

    limits = {item.dependency: item for item in world.system_policy.resource_limits}
    judgments: list[ResourceJudgment] = []
    for dependency, estimate in sorted(observed.items(), key=lambda item: item[0].value):
        obligation = expected.get(dependency)
        if obligation is None:
            continue
        declared_unit = obligation.dependency.unit
        limit = limits.get(dependency)
        malformed = False
        if declared_unit is not None and estimate.unit != declared_unit:
            conclusion = ObligationConclusion.UNSATISFIED
            reason = f"estimate unit {estimate.unit!r} differs from declared {declared_unit!r}"
            malformed = True
        elif limit is not None and estimate.unit != limit.unit:
            conclusion = ObligationConclusion.UNSATISFIED
            reason = f"estimate unit {estimate.unit!r} differs from limit unit {limit.unit!r}"
            malformed = True
        elif limit is not None and estimate.amount > limit.amount:
            conclusion = ObligationConclusion.UNSATISFIED
            reason = f"estimated {estimate.amount} {estimate.unit} exceeds limit {limit.amount}"
        else:
            conclusion = ObligationConclusion.SATISFIED
            reason = "estimate is within policy" if limit is not None else "policy sets no limit"
        judgments.append(
            ResourceJudgment(
                dependency=dependency,
                estimate=estimate,
                limit=limit,
                conclusion=conclusion,
                reason=reason,
            )
        )
        if malformed:
            reasons.append(reason)
    return estimates, tuple(judgments), tuple(reasons)


def plan_realization(
    *,
    contract: RelationshipContract,
    realization_ids: tuple[str, ...],
    receiver: PlanningReceiver,
    inputs: tuple[ResolvedInput, ...],
    world: PlanningWorld,
    caller_requirements: tuple[str, ...] = (),
) -> RealizationPlanning:
    """Filter, explain, and select without dispatching executable behavior."""

    policy = world.system_policy
    rejections: list[RealizationRejection] = []
    eligible: list[str] = []
    judgments: list[ObligationJudgment] = []
    estimates: list[ResourceEstimate] = []
    resource_judgments: list[ResourceJudgment] = []
    candidate_evidence: dict[
        str,
        tuple[
            tuple[ObligationJudgment, ...],
            tuple[ResourceEstimate, ...],
            tuple[ResourceJudgment, ...],
        ],
    ] = {}
    receiver_reason = _receiver_reason(contract, receiver)

    for identifier in sorted(set(realization_ids)):
        reasons: list[str] = []
        candidate_obligation_judgments: list[ObligationJudgment] = []
        realization = _realization(world, contract.kind, identifier)
        if realization is None:
            rejections.append(
                RealizationRejection(
                    realization_id=identifier,
                    reasons=("referenced realization is unavailable",),
                )
            )
            continue
        if _meaning(realization) != contract.meaning_key:
            reasons.append("realization belongs to another semantic meaning")
        if realization.contract != contract:
            reasons.append("realization does not implement the shared relationship contract")
        if identifier in policy.disabled_realizations:
            reasons.append("realization is disabled by System policy")
        missing_guarantees = policy.required_guarantees - realization.guarantees
        if missing_guarantees:
            missing = ", ".join(sorted(item.value for item in missing_guarantees))
            reasons.append(f"realization lacks required guarantees: {missing}")
        for obligation in contract.guarantees:
            satisfied = obligation.guarantee in realization.guarantees
            candidate_obligation_judgments.append(
                ObligationJudgment(
                    obligation=obligation.meaning_key,
                    rule_id="grimoire.contract.guarantee",
                    evidence=(
                        JudgmentEvidence(
                            label="guarantee",
                            value=obligation.guarantee.value,
                        ),
                        JudgmentEvidence(
                            label="realization",
                            value=realization.identifier,
                        ),
                    ),
                    conclusion=(
                        ObligationConclusion.SATISFIED
                        if satisfied
                        else ObligationConclusion.UNSATISFIED
                    ),
                    applicable_policy=policy.identifier,
                )
            )
            if not satisfied:
                reasons.append(
                    "realization does not discharge contract guarantee: "
                    f"{obligation.guarantee.value}"
                )
        if receiver_reason is not None:
            reasons.append(receiver_reason)

        applicability = world.applicability_handler(realization.applicability_rule_id)
        if applicability is None:
            reasons.append(
                f"applicability rule {realization.applicability_rule_id!r} is unavailable"
            )
        else:
            raw_judgments = cast(
                object,
                applicability(
                    realization,
                    receiver,
                    inputs,
                    world.system_state,
                    caller_requirements,
                ),
            )
            if not isinstance(raw_judgments, tuple):
                reasons.append("applicability rule returned a mutable result")
            else:
                applicability_judgments = cast(tuple[ObligationJudgment, ...], raw_judgments)
                candidate_obligation_judgments.extend(applicability_judgments)
                if not applicability_judgments:
                    reasons.append("applicability rule returned no judgment evidence")
                for judgment in applicability_judgments:
                    if judgment.applicable_policy != policy.identifier:
                        reasons.append("applicability judgment identifies another policy")
                    if judgment.conclusion is not ObligationConclusion.SATISFIED:
                        reasons.append(
                            f"applicability obligation {judgment.obligation.value!r} "
                            f"was {judgment.conclusion.value}"
                        )

        candidate_estimates, candidate_resources, resource_reasons = _resource_evidence(
            realization=realization,
            contract=contract,
            receiver=receiver,
            inputs=inputs,
            world=world,
        )
        estimates.extend(candidate_estimates)
        resource_judgments.extend(candidate_resources)
        judgments.extend(candidate_obligation_judgments)
        candidate_evidence[identifier] = (
            tuple(candidate_obligation_judgments),
            candidate_estimates,
            candidate_resources,
        )
        reasons.extend(resource_reasons)
        if reasons:
            rejections.append(
                RealizationRejection(
                    realization_id=identifier,
                    reasons=tuple(dict.fromkeys(reasons)),
                )
            )
        else:
            eligible.append(identifier)

    eligible_ids = tuple(sorted(eligible))
    rejected = tuple(sorted(rejections, key=lambda item: item.realization_id))
    if not eligible_ids:
        decision: PlanningDecision = NoApplicableRealization(
            meaning_key=contract.meaning_key,
            rejected=rejected,
        )
    elif len(eligible_ids) == 1:
        decision = RealizationSelection(
            meaning_key=contract.meaning_key,
            selected_realization_id=eligible_ids[0],
            eligible_realization_ids=eligible_ids,
            rejected=rejected,
            selection_rule_id="grimoire.selection.sole-eligible",
            applicable_policy=policy.identifier,
            caller_requirements=caller_requirements,
        )
    else:
        preference = next(
            (item for item in policy.preferences if item.meaning_key == contract.meaning_key),
            None,
        )
        preferred = (
            ()
            if preference is None
            else tuple(
                identifier
                for identifier in preference.ordered_realization_ids
                if identifier in eligible_ids
            )
        )
        if preference is None or not preferred:
            decision = UnresolvedRealizationSelection(
                meaning_key=contract.meaning_key,
                eligible_realization_ids=eligible_ids,
                reason="multiple realizations remain and no inspectable preference selects one",
            )
        else:
            decision = RealizationSelection(
                meaning_key=contract.meaning_key,
                selected_realization_id=preferred[0],
                eligible_realization_ids=eligible_ids,
                rejected=rejected,
                selection_rule_id=preference.rule_id,
                applicable_policy=policy.identifier,
                caller_requirements=caller_requirements,
            )
    selected_evidence: tuple[
        tuple[ObligationJudgment, ...],
        tuple[ResourceEstimate, ...],
        tuple[ResourceJudgment, ...],
    ] = ((), (), ())
    if isinstance(decision, RealizationSelection):
        selected_evidence = candidate_evidence[decision.selected_realization_id]
    return RealizationPlanning(
        decision=decision,
        obligation_judgments=tuple(judgments),
        resource_estimates=tuple(estimates),
        resource_judgments=tuple(resource_judgments),
        selected_obligation_judgments=selected_evidence[0],
        selected_resource_estimates=selected_evidence[1],
        selected_resource_judgments=selected_evidence[2],
    )


@dataclass(slots=True)
class _Evidence:
    selections: list[RealizationSelection]
    obligation_judgments: list[ObligationJudgment]
    resource_estimates: list[ResourceEstimate]
    resource_judgments: list[ResourceJudgment]
    selected_obligation_judgments: list[ObligationJudgment]
    selected_resource_estimates: list[ResourceEstimate]
    selected_resource_judgments: list[ResourceJudgment]

    @classmethod
    def empty(cls) -> _Evidence:
        return cls([], [], [], [], [], [], [])

    def add(self, planning: RealizationPlanning) -> PlanningFailure | None:
        self.obligation_judgments.extend(planning.obligation_judgments)
        self.resource_estimates.extend(planning.resource_estimates)
        self.resource_judgments.extend(planning.resource_judgments)
        if isinstance(planning.decision, RealizationSelection):
            self.selections.append(planning.decision)
            self.selected_obligation_judgments.extend(planning.selected_obligation_judgments)
            self.selected_resource_estimates.extend(planning.selected_resource_estimates)
            self.selected_resource_judgments.extend(planning.selected_resource_judgments)
            return None
        return planning.decision

    def result[ResultArtifact: (PlannedOperation, PlannedAction, PlannedLocation)](
        self,
        *,
        artifact: ResultArtifact | None,
        failure: PlanningFailure | None,
    ) -> PlanningResult[ResultArtifact]:
        return PlanningResult(
            artifact=artifact,
            failure=failure,
            selections=tuple(self.selections),
            obligation_judgments=tuple(self.obligation_judgments),
            resource_estimates=tuple(self.resource_estimates),
            resource_judgments=tuple(self.resource_judgments),
            selected_obligation_judgments=tuple(self.selected_obligation_judgments),
            selected_resource_estimates=tuple(self.selected_resource_estimates),
            selected_resource_judgments=tuple(self.selected_resource_judgments),
        )


def _definition(world: PlanningWorld, key: MeaningKey) -> SemanticDefinition:
    definition = world.registry.get(key)
    if definition is None:
        raise PlanningError(f"planned meaning {key.value!r} has no registered definition")
    return definition


def _selected_realization(
    world: PlanningWorld,
    contract: RelationshipContract,
    selection: RealizationSelection,
) -> Realization:
    realization = _realization(world, contract.kind, selection.selected_realization_id)
    if realization is None:
        raise PlanningError("selected realization disappeared during planning")
    return realization


def _materialize_step(
    *,
    cursor: PlanningReceiver,
    step_index: int,
    trace: ResolutionTrace,
    selection: RealizationSelection,
    world: PlanningWorld,
) -> ResolvedValue | ResolvedContext:
    step = trace.steps[step_index]
    prefix = ResolutionTrace(anchor=trace.anchor, steps=trace.steps[: step_index + 1])
    definition = _definition(world, step.meaning_key)
    realization = _selected_realization(world, step.contract, selection)
    if step.contract.kind is DefinitionKind.VALUE:
        if not isinstance(cursor, ResolvedValue) or not isinstance(cursor.value, ObjectValue):
            raise PlanningError("a structural realization requires an object value receiver")
        structural = cast(StructuralRealization, realization)
        value = cursor.value.field(structural.field)
        if value is None:
            raise PlanningError("selected structural realization refers to an absent field")
        if structural.next_context_id != step.contract.result_context_id:
            raise PlanningError("structural realization disagrees with the shared result context")
        return ResolvedValue(value=value, definition=definition, trace=prefix)
    if step.contract.kind is DefinitionKind.CONTEXT:
        contextual = cast(ContextRealization, realization)
        if contextual.context_id != step.contract.result_context_id:
            raise PlanningError("context realization disagrees with the shared result context")
        context = world.context(contextual.context_id)
        if context is None:
            raise PlanningError("selected context realization refers to an unavailable context")
        return ResolvedContext(context=context, definition=definition, trace=prefix)
    raise PlanningError("only structural and context relationships may be path steps")


def _plan_path(
    *,
    root: PlanningReceiver,
    trace: ResolutionTrace,
    terminal_steps: int,
    world: PlanningWorld,
    caller_requirements: tuple[str, ...],
    evidence: _Evidence,
) -> tuple[PlanningReceiver, tuple[PlannedPathStep, ...], PlanningFailure | None]:
    cursor = root
    planned_steps: list[PlannedPathStep] = []
    for index, step in enumerate(trace.steps[:terminal_steps]):
        planning = plan_realization(
            contract=step.contract,
            realization_ids=step.realization_ids,
            receiver=cursor,
            inputs=(),
            world=world,
            caller_requirements=caller_requirements,
        )
        failure = evidence.add(planning)
        if failure is not None:
            return cursor, tuple(planned_steps), failure
        selection = cast(RealizationSelection, planning.decision)
        cursor = _materialize_step(
            cursor=cursor,
            step_index=index,
            trace=trace,
            selection=selection,
            world=world,
        )
        planned_steps.append(PlannedPathStep(step=step, selection=selection, materialized=cursor))
    return cursor, tuple(planned_steps), None


def plan_operation(
    resolved: ResolvedOperation,
    inputs: tuple[ResolvedInput, ...],
    world: PlanningWorld,
    caller_requirements: tuple[str, ...] = (),
) -> PlanningResult[PlannedOperation]:
    evidence = _Evidence.empty()
    receiver, path_steps, failure = _plan_path(
        root=resolved.root,
        trace=resolved.trace,
        terminal_steps=len(resolved.trace.steps) - 1,
        world=world,
        caller_requirements=caller_requirements,
        evidence=evidence,
    )
    if failure is not None:
        return evidence.result(artifact=None, failure=failure)
    if not isinstance(receiver, ResolvedValue):
        raise PlanningError("an operation receiver did not materialize as a value")
    terminal = plan_realization(
        contract=resolved.contract.relationship,
        realization_ids=resolved.realization_ids,
        receiver=receiver,
        inputs=inputs,
        world=world,
        caller_requirements=caller_requirements,
    )
    failure = evidence.add(terminal)
    if failure is not None:
        return evidence.result(artifact=None, failure=failure)
    selection = cast(RealizationSelection, terminal.decision)
    return evidence.result(
        artifact=PlannedOperation(
            resolved=resolved,
            path_steps=path_steps,
            receiver=receiver,
            selection=selection,
        ),
        failure=None,
    )


def plan_action(
    resolved: ResolvedAction,
    inputs: tuple[ResolvedInput, ...],
    world: PlanningWorld,
    caller_requirements: tuple[str, ...] = (),
) -> PlanningResult[PlannedAction]:
    evidence = _Evidence.empty()
    receiver, path_steps, failure = _plan_path(
        root=resolved.root,
        trace=resolved.trace,
        terminal_steps=len(resolved.trace.steps) - 1,
        world=world,
        caller_requirements=caller_requirements,
        evidence=evidence,
    )
    if failure is not None:
        return evidence.result(artifact=None, failure=failure)
    if not isinstance(receiver, ResolvedValue):
        raise PlanningError("an action receiver did not materialize as a value")
    terminal = plan_realization(
        contract=resolved.contract.relationship,
        realization_ids=resolved.realization_ids,
        receiver=receiver,
        inputs=inputs,
        world=world,
        caller_requirements=caller_requirements,
    )
    failure = evidence.add(terminal)
    if failure is not None:
        return evidence.result(artifact=None, failure=failure)
    selection = cast(RealizationSelection, terminal.decision)
    return evidence.result(
        artifact=PlannedAction(
            resolved=resolved,
            path_steps=path_steps,
            receiver=receiver,
            selection=selection,
        ),
        failure=None,
    )


def plan_location(
    resolved: ResolvedLocation,
    world: PlanningWorld,
    caller_requirements: tuple[str, ...] = (),
) -> PlanningResult[PlannedLocation]:
    evidence = _Evidence.empty()
    if resolved.root is None:
        return evidence.result(
            artifact=PlannedLocation(resolved=resolved, path_steps=(), current=None),
            failure=None,
        )
    receiver, path_steps, failure = _plan_path(
        root=resolved.root,
        trace=resolved.trace,
        terminal_steps=len(resolved.trace.steps),
        world=world,
        caller_requirements=caller_requirements,
        evidence=evidence,
    )
    if failure is not None:
        return evidence.result(artifact=None, failure=failure)
    if not isinstance(receiver, ResolvedValue):
        raise PlanningError("a location did not materialize as a value")
    return evidence.result(
        artifact=PlannedLocation(
            resolved=resolved,
            path_steps=path_steps,
            current=receiver.value,
        ),
        failure=None,
    )


__all__ = [
    "ApplicabilityHandler",
    "ContextRealization",
    "MaterializedBehavior",
    "PlanningDecision",
    "PlanningError",
    "PlanningFailure",
    "PlanningResult",
    "PlanningWorld",
    "Realization",
    "RealizationPlanning",
    "ResourceEstimator",
    "StructuralRealization",
    "plan_action",
    "plan_location",
    "plan_operation",
    "plan_realization",
]
