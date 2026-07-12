"""Pure evaluation and mandatory post-performance accounting.

Host handlers return boundary objects.  Registered classifiers make claims
about those objects; the kernel then validates the claims against the shared
semantic contract.  A classifier can never turn undeclared host behavior into
an ordinary Grimoire result.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, fields, is_dataclass, replace
from enum import Enum

from grimoire.model import (
    Absent,
    ActionProposal,
    ActionRealization,
    ActionSucceeded,
    Admitted,
    AppraisalJudgment,
    AuthorityObligation,
    CommitmentNotApplicable,
    ConditionObligation,
    ConformanceCategory,
    CostExplanation,
    Denied,
    ExecutionOutcome,
    ExecutionRecord,
    ExpressionResult,
    FunctionalOutcome,
    InputObligation,
    Invalid,
    JudgmentEvidence,
    MeaningKey,
    ObligationConclusion,
    ObligationJudgment,
    ObservationContradictory,
    ObservationEstablished,
    ObservationPartial,
    ObservationStatus,
    ObservationUnavailable,
    OperationalFailure,
    OperationImplementation,
    OperationInvocation,
    OutcomeUncertain,
    PartialCompletion,
    PlannedAction,
    PlannedOperation,
    RealizationConformanceViolation,
    Refused,
    ReportedOccurrence,
    ResolvedInput,
    ResourceAccountingDiscrepancy,
    ResourceEstimate,
    ResourceJudgment,
    ResultCase,
    ResultKind,
    SerializationStatus,
    Value,
    ValueDerivation,
    ValueProduced,
    WorldTrustChange,
    WorldTrustCondition,
)
from grimoire.world import HostActionExecution, HostActionObservation, RuntimeWorld


@dataclass(frozen=True, slots=True, kw_only=True)
class ResultClassification:
    """A registered classifier's claim, before kernel conformance checking."""

    result_case: ResultCase | None
    expression_result: ExpressionResult | None = None
    functional_outcome: ExecutionOutcome | None = None
    value_definition: MeaningKey | None = None

    def __post_init__(self) -> None:
        supplied = (self.expression_result is not None, self.functional_outcome is not None)
        if sum(supplied) > 1:
            raise ValueError("a classification cannot claim two result families")
        if self.result_case is None and any(supplied):
            raise ValueError("a classified result requires a declared case claim")


@dataclass(frozen=True, slots=True, kw_only=True)
class OperationEvaluation:
    """An invocation plus its admitted result or separate conformance failure."""

    invocation: OperationInvocation
    occurrence: ReportedOccurrence
    classification: ResultClassification | None
    result: ExpressionResult | None
    violations: tuple[RealizationConformanceViolation, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class ActionPerformance:
    """The mandatory accounting tail after an admitted action starts."""

    world_after: RuntimeWorld
    execution: ExecutionRecord
    observation: ObservationStatus
    functional_outcome: FunctionalOutcome
    result_case: ResultCase | None
    reported_value: Value | None
    conformance_judgments: tuple[ObligationJudgment | RealizationConformanceViolation, ...]
    resource_judgments: tuple[ResourceJudgment | ResourceAccountingDiscrepancy, ...]
    trust_conditions: tuple[WorldTrustCondition, ...]
    trust_changes: tuple[WorldTrustChange, ...]


def contract_input_judgments(
    *,
    receiver: Value,
    receiver_definition: MeaningKey,
    receiver_obligation: InputObligation,
    inputs: tuple[ResolvedInput, ...],
    input_obligations: tuple[InputObligation, ...],
    policy_id: str,
) -> tuple[ObligationJudgment, ...]:
    """Discharge ordinary kind/definition claims with explicit evidence."""

    judgments = [
        _input_judgment(
            obligation=receiver_obligation,
            value=receiver,
            definition=receiver_definition,
            policy_id=policy_id,
            position="receiver",
        )
    ]
    for index, obligation in enumerate(input_obligations):
        if index >= len(inputs):
            judgments.append(
                ObligationJudgment(
                    obligation=obligation.meaning_key,
                    rule_id="grimoire.contract.input",
                    evidence=(JudgmentEvidence(label="position", value=str(index)),),
                    conclusion=ObligationConclusion.UNSATISFIED,
                    applicable_policy=policy_id,
                )
            )
            continue
        resolved = inputs[index]
        definition = (
            resolved.named_resolution.definition.meaning_key
            if resolved.named_resolution is not None
            else None
        )
        judgments.append(
            _input_judgment(
                obligation=obligation,
                value=resolved.value,
                definition=definition,
                policy_id=policy_id,
                position=f"argument {index + 1}",
            )
        )
    return tuple(judgments)


def evaluate_operation(
    *,
    operation: PlannedOperation,
    inputs: tuple[ResolvedInput, ...],
    world: RuntimeWorld,
    resource_estimates: tuple[ResourceEstimate, ...] = (),
    planning_judgments: tuple[ObligationJudgment, ...] = (),
) -> OperationEvaluation:
    """Dispatch the selected implementation ID and post-validate its result."""

    contract = operation.resolved.contract
    judgments = contract_input_judgments(
        receiver=operation.receiver.value,
        receiver_definition=operation.receiver.definition.meaning_key,
        receiver_obligation=contract.receiver,
        inputs=inputs,
        input_obligations=contract.inputs,
        policy_id=world.system_policy.identifier,
    )
    all_judgments = (*planning_judgments, *judgments)
    cost = CostExplanation(
        implementation_id=operation.selection.selected_realization_id,
        dependencies=contract.dependencies,
        summary=_estimate_summary(resource_estimates),
    )
    invocation = OperationInvocation(
        operation=operation,
        inputs=inputs,
        contract_judgments=all_judgments,
        resource_estimates=resource_estimates,
        cost_evidence=cost,
    )
    invalid = tuple(
        item for item in all_judgments if item.conclusion is not ObligationConclusion.SATISFIED
    )
    if invalid:
        raw: object = Invalid(reason="operation inputs do not discharge their contract")
    else:
        handler = world.operation_handler(operation.selection.selected_realization_id)
        if handler is None:
            raw = _HostBoundaryFailure(kind="missing operation handler")
        else:
            try:
                raw = handler(operation.receiver.value, tuple(item.value for item in inputs))
            except Exception as error:  # Host failures become safe boundary evidence.
                raw = _HostBoundaryFailure(kind=_host_type(error))

    occurrence = reported_occurrence(
        raw,
        realization_id=operation.selection.selected_realization_id,
        proposal_id="pure-operation",
    )
    classification, classifier_violation = _classify(
        raw=raw,
        realization_id=operation.selection.selected_realization_id,
        proposal_id=None,
        world=world,
    )
    violations = list(classifier_violation)
    if classification is not None:
        violations.extend(
            _validate_classification(
                classification=classification,
                cases=contract.results,
                realization_id=operation.selection.selected_realization_id,
                proposal_id=None,
            )
        )
    result = None if classification is None or violations else classification.expression_result
    if isinstance(result, ValueProduced) and classification is not None:
        case = classification.result_case
        if case is None:
            raise AssertionError("validated value classification lost its case")
        derivation = ValueDerivation(value=result.value, result_case=case, invocation=invocation)
        result = replace(result, cost=cost, derivation=derivation)
    elif isinstance(result, Absent):
        result = replace(result, cost=cost)
    return OperationEvaluation(
        invocation=invocation,
        occurrence=occurrence,
        classification=classification,
        result=result,
        violations=tuple(violations),
    )


def form_action_proposal(
    *,
    action: PlannedAction,
    inputs: tuple[ResolvedInput, ...],
    world: RuntimeWorld,
    resource_estimates: tuple[ResourceEstimate, ...],
    planning_judgments: tuple[ObligationJudgment, ...],
) -> ActionProposal:
    """Create a deterministic proposal carrying resolved input evidence."""

    contract = action.resolved.contract
    input_judgments = contract_input_judgments(
        receiver=action.receiver.value,
        receiver_definition=action.receiver.definition.meaning_key,
        receiver_obligation=contract.receiver,
        inputs=inputs,
        input_obligations=contract.inputs,
        policy_id=world.system_policy.identifier,
    )
    proposal_id = _proposal_identifier(action, inputs, world)
    return ActionProposal(
        identifier=proposal_id,
        action=action,
        arguments=inputs,
        actor=world.acting_context,
        expected_effects=contract.relationship.effects,
        resource_estimates=resource_estimates,
        obligation_judgments=(*planning_judgments, *input_judgments),
    )


def appraise_action(world: RuntimeWorld, proposal: ActionProposal) -> AppraisalJudgment:
    """Apply generic authority, condition, input, and resource judgments."""

    relationship = proposal.action.resolved.contract.relationship
    judgments: list[ObligationJudgment | ResourceJudgment] = list(proposal.obligation_judgments)
    missing_authority: set[str] = set()
    failed_conditions: list[str] = []

    for authority in relationship.authorities:
        authority_judgment = _evaluate_obligation(world, authority, proposal)
        judgments.append(authority_judgment)
        if authority_judgment.conclusion is not ObligationConclusion.SATISFIED:
            missing_authority.add(authority.authority)
    for condition in relationship.conditions:
        condition_judgment = _evaluate_obligation(world, condition, proposal)
        judgments.append(condition_judgment)
        if condition_judgment.conclusion is not ObligationConclusion.SATISFIED:
            failed_conditions.append(condition.label.text)

    input_failures = [
        judgment
        for judgment in proposal.obligation_judgments
        if judgment.conclusion is not ObligationConclusion.SATISFIED
    ]
    if input_failures:
        failed_conditions.append("input obligations")
    for resource_judgment in _resource_judgments(proposal.resource_estimates, world):
        judgments.append(resource_judgment)
        if resource_judgment.conclusion is not ObligationConclusion.SATISFIED:
            failed_conditions.append(resource_judgment.dependency.value)

    if missing_authority:
        return Denied(
            proposal_id=proposal.identifier,
            reason="authority obligations are not satisfied",
            missing_authority=frozenset(missing_authority),
            judgments=tuple(judgments),
        )
    if failed_conditions:
        return Refused(
            proposal_id=proposal.identifier,
            reason="condition or resource obligations are not satisfied",
            failed_conditions=tuple(dict.fromkeys(failed_conditions)),
            judgments=tuple(judgments),
        )
    return Admitted(
        proposal_id=proposal.identifier,
        reason="all authority, condition, input, and resource obligations are satisfied",
        judgments=tuple(judgments),
    )


def perform_admitted_action(
    *,
    world: RuntimeWorld,
    proposal: ActionProposal,
    appraisal: Admitted,
) -> ActionPerformance:
    """Perform once and always complete observation, conformance, and trust accounting."""

    if appraisal.proposal_id != proposal.identifier:
        raise ValueError("appraisal and proposal identifiers must agree")
    selection = proposal.action.selection
    realization_id = selection.selected_realization_id
    realization = world.action_realization(realization_id)
    if realization is None:
        raise ValueError("the selected action realization is unavailable")

    execution = _execute(world, proposal, realization)
    occurrence = reported_occurrence(
        execution.boundary_output,
        realization_id=realization_id,
        proposal_id=proposal.identifier,
    )
    classification, classification_violations = _classify(
        raw=execution.boundary_output,
        realization_id=realization_id,
        proposal_id=proposal.identifier,
        world=world,
    )
    result_violations = list(classification_violations)
    if classification is not None:
        result_violations.extend(
            _validate_classification(
                classification=classification,
                cases=proposal.action.resolved.contract.results,
                realization_id=realization_id,
                proposal_id=proposal.identifier,
            )
        )
    reported_outcome = (
        classification.functional_outcome
        if classification is not None and not result_violations
        else None
    )
    execution_record = ExecutionRecord(
        proposal_id=proposal.identifier,
        realization_id=realization_id,
        reported_outcome=reported_outcome,
        reported_occurrence=occurrence,
    )

    observation_record = _observe(world, proposal, realization, execution)
    observation = observation_record.status
    updated_world = world.with_observed_system(
        state=observation_record.best_system_state,
        revision=observation_record.system_revision,
    )
    effect_violations, effect_judgment = _validate_effects(
        proposal=proposal,
        observation=observation,
        realization_id=realization_id,
        reported_outcome=reported_outcome,
    )
    resource_evidence = _account_resources(
        proposal=proposal,
        observation=observation,
    )
    conformance: list[ObligationJudgment | RealizationConformanceViolation] = [
        _result_judgment(
            proposal=proposal,
            valid=classification is not None and not result_violations,
            unknown=classification is None,
            world=world,
        ),
        effect_judgment,
        *result_violations,
        *effect_violations,
    ]
    resource_violations = tuple(
        item for item in resource_evidence if isinstance(item, ResourceAccountingDiscrepancy)
    )
    resource_conformance = tuple(
        _violation(
            realization_id,
            ConformanceCategory.RESOURCE_ACCOUNTING,
            item.reason,
            proposal.identifier,
        )
        for item in resource_violations
    )
    conformance.extend(resource_conformance)
    all_violations = (*result_violations, *effect_violations, *resource_conformance)

    observation_established = isinstance(observation, ObservationEstablished)
    if not observation_established or reported_outcome is None:
        functional_outcome: FunctionalOutcome = OutcomeUncertain(
            proposal_id=proposal.identifier,
            reason="the complete functional outcome could not be established",
        )
    else:
        functional_outcome = reported_outcome

    trust_conditions: tuple[WorldTrustCondition, ...] = ()
    trust_changes: tuple[WorldTrustChange, ...] = ()
    if all_violations or resource_violations or not observation_established:
        basis_parts = [item.reason for item in all_violations]
        basis_parts.extend(item.reason for item in resource_violations)
        if not observation_established:
            basis_parts.append(f"observation status is {type(observation).__name__}")
        basis = "; ".join(basis_parts)
        updated_world, trust_change = updated_world.disable_realization(
            realization_id=realization_id,
            system=proposal.action.resolved.contract.system,
            basis=basis,
        )
        trust_changes = (trust_change,)
        trust_conditions = (updated_world.trust_conditions[-1],)

    reported_value = (
        functional_outcome.reported_value
        if isinstance(functional_outcome, ActionSucceeded) and not all_violations
        else None
    )
    return ActionPerformance(
        world_after=updated_world,
        execution=execution_record,
        observation=observation,
        functional_outcome=functional_outcome,
        result_case=None if classification is None else classification.result_case,
        reported_value=reported_value,
        conformance_judgments=tuple(conformance),
        resource_judgments=resource_evidence,
        trust_conditions=trust_conditions,
        trust_changes=trust_changes,
    )


def unperformed_commitment() -> CommitmentNotApplicable:
    return CommitmentNotApplicable(reason="the action did not enter performance")


def reported_occurrence(
    value: object, *, realization_id: str, proposal_id: str
) -> ReportedOccurrence:
    """Preserve safe boundary evidence without retaining an arbitrary live object."""

    try:
        projected = _safe_projection(value)
        stable = json.dumps(
            projected,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
    except TypeError:
        stable = None
    return ReportedOccurrence(
        host_type=_host_type(value),
        stable_representation=stable,
        serialization_status=(
            SerializationStatus.SERIALIZED
            if stable is not None
            else SerializationStatus.UNAVAILABLE
        ),
        realization_id=realization_id,
        proposal_id=proposal_id,
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class _HostBoundaryFailure:
    kind: str


def _input_judgment(
    *,
    obligation: InputObligation,
    value: Value,
    definition: MeaningKey | None,
    policy_id: str,
    position: str,
) -> ObligationJudgment:
    satisfied = value.kind in obligation.accepted_kinds or (
        definition is not None and definition in obligation.accepted_definitions
    )
    evidence = [
        JudgmentEvidence(label="position", value=position),
        JudgmentEvidence(label="value_kind", value=value.kind.value),
    ]
    if definition is not None:
        evidence.append(JudgmentEvidence(label="value_definition", value=definition.value))
    return ObligationJudgment(
        obligation=obligation.meaning_key,
        rule_id="grimoire.contract.input",
        evidence=tuple(evidence),
        conclusion=(
            ObligationConclusion.SATISFIED if satisfied else ObligationConclusion.UNSATISFIED
        ),
        applicable_policy=policy_id,
    )


def _estimate_summary(estimates: tuple[ResourceEstimate, ...]) -> str:
    if not estimates:
        return "the selected realization declares no measured resource dependency"
    return "; ".join(
        f"estimated {item.amount} {item.unit} for {item.dependency.value}" for item in estimates
    )


def _classify(
    *, raw: object, realization_id: str, proposal_id: str | None, world: RuntimeWorld
) -> tuple[ResultClassification | None, tuple[RealizationConformanceViolation, ...]]:
    realization = world.realization(realization_id)
    if realization is None or not isinstance(
        realization, (OperationImplementation, ActionRealization)
    ):
        return None, (
            _violation(
                realization_id,
                ConformanceCategory.RESULT_FAMILY,
                "selected realization has no classifier identity",
                proposal_id,
            ),
        )
    classifier_id = realization.classifier_id
    classifier = world.result_classifier(classifier_id)
    if classifier is None:
        return None, (
            _violation(
                realization_id,
                ConformanceCategory.RESULT_FAMILY,
                "registered result classifier is unavailable",
                proposal_id,
            ),
        )
    try:
        candidate = classifier(raw, realization_id, proposal_id)
    except Exception as error:
        return None, (
            _violation(
                realization_id,
                ConformanceCategory.RESULT_FAMILY,
                f"result classifier failed with {_host_type(error)}",
                proposal_id,
            ),
        )
    if not isinstance(candidate, ResultClassification):
        return None, (
            _violation(
                realization_id,
                ConformanceCategory.RESULT_FAMILY,
                "result classifier returned an undeclared host shape",
                proposal_id,
            ),
        )
    return candidate, ()


def _validate_classification(
    *,
    classification: ResultClassification,
    cases: tuple[ResultCase, ...],
    realization_id: str,
    proposal_id: str | None,
) -> tuple[RealizationConformanceViolation, ...]:
    violations: list[RealizationConformanceViolation] = []
    case = classification.result_case
    if case is None or case not in cases:
        violations.append(
            _violation(
                realization_id,
                ConformanceCategory.RESULT_FAMILY,
                "classifier selected no declared result case",
                proposal_id,
            )
        )
        return tuple(violations)
    result: ExpressionResult | ExecutionOutcome | None = (
        classification.expression_result or classification.functional_outcome
    )
    actual_kind = _result_kind(result)
    if actual_kind is not case.kind:
        violations.append(
            _violation(
                realization_id,
                ConformanceCategory.RESULT_FAMILY,
                f"reported family {actual_kind!s} does not match {case.kind.value}",
                proposal_id,
            )
        )
    if isinstance(result, (ActionSucceeded, OperationalFailure, PartialCompletion)) and (
        proposal_id is None or result.proposal_id != proposal_id
    ):
        violations.append(
            _violation(
                realization_id,
                ConformanceCategory.PROPOSAL_IDENTITY,
                "reported outcome identifies another proposal",
                proposal_id,
            )
        )
    value = _result_value(result)
    if case.value_kind is not None and (value is None or value.kind is not case.value_kind):
        violations.append(
            _violation(
                realization_id,
                ConformanceCategory.VALUE_KIND,
                "reported value kind does not match its declared result case",
                proposal_id,
            )
        )
    if case.value_definition is not None and (
        classification.value_definition != case.value_definition
    ):
        violations.append(
            _violation(
                realization_id,
                ConformanceCategory.VALUE_DEFINITION,
                "reported value definition does not match its declared result case",
                proposal_id,
            )
        )
    return tuple(violations)


def _result_kind(result: ExpressionResult | ExecutionOutcome | None) -> ResultKind | None:
    if isinstance(result, ValueProduced):
        return ResultKind.VALUE
    if isinstance(result, Absent):
        return ResultKind.ABSENCE
    if isinstance(result, Invalid):
        return ResultKind.INVALID_INPUT
    if isinstance(result, ActionSucceeded):
        return ResultKind.ACTION_SUCCESS
    if isinstance(result, OperationalFailure):
        return ResultKind.OPERATIONAL_FAILURE
    if isinstance(result, PartialCompletion):
        return ResultKind.PARTIAL_COMPLETION
    return None


def _result_value(result: ExpressionResult | ExecutionOutcome | None) -> Value | None:
    if isinstance(result, ValueProduced):
        return result.value
    if isinstance(result, ActionSucceeded):
        return result.reported_value
    return None


def _evaluate_obligation(
    world: RuntimeWorld,
    obligation: AuthorityObligation | ConditionObligation,
    proposal: ActionProposal,
) -> ObligationJudgment:
    rule_id = (
        world.system_policy.authority_rule_id
        if isinstance(obligation, AuthorityObligation)
        else obligation.rule_id
    )
    handler = world.obligation_evaluator(rule_id)
    if handler is None:
        return ObligationJudgment(
            obligation=obligation.meaning_key,
            rule_id=rule_id,
            evidence=(),
            conclusion=ObligationConclusion.UNKNOWN,
            applicable_policy=world.system_policy.identifier,
            unknown_facts=(
                (
                    "System policy authority evaluator is unavailable"
                    if isinstance(obligation, AuthorityObligation)
                    else "registered obligation evaluator is unavailable"
                ),
            ),
        )
    try:
        judgment: object = handler(obligation, proposal, world)
    except Exception as error:
        return ObligationJudgment(
            obligation=obligation.meaning_key,
            rule_id=rule_id,
            evidence=(JudgmentEvidence(label="host_failure", value=_host_type(error)),),
            conclusion=ObligationConclusion.UNKNOWN,
            applicable_policy=world.system_policy.identifier,
            unknown_facts=("obligation evaluator failed",),
        )
    if not isinstance(judgment, ObligationJudgment):
        return ObligationJudgment(
            obligation=obligation.meaning_key,
            rule_id=rule_id,
            evidence=(JudgmentEvidence(label="host_result", value=_host_type(judgment)),),
            conclusion=ObligationConclusion.UNKNOWN,
            applicable_policy=world.system_policy.identifier,
            unknown_facts=("obligation evaluator returned an invalid judgment",),
        )
    return replace(
        judgment,
        obligation=obligation.meaning_key,
        rule_id=rule_id,
        applicable_policy=world.system_policy.identifier,
    )


def _resource_judgments(
    estimates: tuple[ResourceEstimate, ...], world: RuntimeWorld
) -> tuple[ResourceJudgment, ...]:
    limits = {item.dependency: item for item in world.system_policy.resource_limits}
    return tuple(
        ResourceJudgment(
            dependency=estimate.dependency,
            estimate=estimate,
            limit=limits.get(estimate.dependency),
            conclusion=(
                ObligationConclusion.UNSATISFIED
                if limits.get(estimate.dependency) is not None
                and estimate.amount > limits[estimate.dependency].amount
                else ObligationConclusion.SATISFIED
            ),
            reason=(
                "estimate exceeds System policy"
                if limits.get(estimate.dependency) is not None
                and estimate.amount > limits[estimate.dependency].amount
                else "estimate is within System policy"
            ),
        )
        for estimate in estimates
    )


def _proposal_identifier(
    action: PlannedAction, inputs: tuple[ResolvedInput, ...], world: RuntimeWorld
) -> str:
    payload = {
        "meaning": action.resolved.definition.meaning_key.value,
        "realization": action.selection.selected_realization_id,
        "inputs": [_safe_projection(item.value) for item in inputs],
        "local_revision": world.local_state.revision,
        "system_revision": world.system_revision,
    }
    canonical = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    import hashlib

    return f"proposal-{hashlib.sha256(canonical.encode('utf-8')).hexdigest()[:16]}"


def _execute(
    world: RuntimeWorld, proposal: ActionProposal, realization: ActionRealization
) -> HostActionExecution:
    executor = world.action_executor(realization.executor_id)
    if executor is None:
        return HostActionExecution(
            adapter_id=realization.executor_id,
            boundary_output=_HostBoundaryFailure(kind="missing executor"),
            resulting_state_hint=world.system_state,
        )
    try:
        result: object = executor(proposal, world.system_state)
    except Exception as error:
        return HostActionExecution(
            adapter_id=realization.executor_id,
            boundary_output=_HostBoundaryFailure(kind=_host_type(error)),
            resulting_state_hint=world.system_state,
        )
    if isinstance(result, HostActionExecution):
        return result
    return HostActionExecution(
        adapter_id=realization.executor_id,
        boundary_output=_HostBoundaryFailure(kind="executor returned an invalid host shape"),
        resulting_state_hint=world.system_state,
    )


def _observe(
    world: RuntimeWorld,
    proposal: ActionProposal,
    realization: ActionRealization,
    execution: HostActionExecution,
) -> HostActionObservation:
    observer = world.action_observer(realization.observer_id)
    if observer is None:
        return _unavailable_observation(world, realization.observer_id, "observer unavailable")
    try:
        result: object = observer(proposal, world.system_state, execution)
    except Exception as error:
        return _unavailable_observation(
            world,
            realization.observer_id,
            f"observer failed with {_host_type(error)}",
        )
    if not isinstance(result, HostActionObservation):
        return _unavailable_observation(
            world,
            realization.observer_id,
            "observer returned an invalid host shape",
        )
    return result


def _unavailable_observation(
    world: RuntimeWorld, observer_id: str, reason: str
) -> HostActionObservation:
    return HostActionObservation(
        status=ObservationUnavailable(observer_id=observer_id, reason=reason),
        best_system_state=world.system_state,
        system_revision=world.system_revision,
    )


def _validate_effects(
    *,
    proposal: ActionProposal,
    observation: ObservationStatus,
    realization_id: str,
    reported_outcome: ExecutionOutcome | None,
) -> tuple[tuple[RealizationConformanceViolation, ...], ObligationJudgment]:
    expected = {item.effect for item in proposal.expected_effects}
    if isinstance(
        observation, (ObservationEstablished, ObservationPartial, ObservationContradictory)
    ):
        changes = observation.system_changes
    else:
        changes = ()
    observed = {item.effect for item in changes}
    violations = tuple(
        _violation(
            realization_id,
            ConformanceCategory.EFFECT,
            f"observed undeclared effect {effect.value}",
            proposal.identifier,
        )
        for effect in sorted(observed - expected)
    )
    unknown = not isinstance(observation, ObservationEstablished)
    effect_expected = isinstance(reported_outcome, (ActionSucceeded, PartialCompletion))
    missing = expected - observed if not unknown and effect_expected else set()
    if missing:
        violations += tuple(
            _violation(
                realization_id,
                ConformanceCategory.EFFECT,
                f"declared effect {effect.value} was not observed",
                proposal.identifier,
            )
            for effect in sorted(missing)
        )
    if isinstance(reported_outcome, OperationalFailure) and observed:
        violations += (
            _violation(
                realization_id,
                ConformanceCategory.EFFECT,
                "an operational failure was reported after an effect was observed",
                proposal.identifier,
            ),
        )
    unknown_facts: tuple[str, ...]
    if unknown:
        conclusion = ObligationConclusion.UNKNOWN
        unknown_facts = ("observation did not establish the complete effect set",)
    else:
        conclusion = (
            ObligationConclusion.SATISFIED if not violations else ObligationConclusion.UNSATISFIED
        )
        unknown_facts = ()
    effect_obligation = (
        proposal.expected_effects[0].meaning_key
        if proposal.expected_effects
        else proposal.action.resolved.definition.meaning_key
    )
    judgment = ObligationJudgment(
        obligation=effect_obligation,
        rule_id="grimoire.conformance.effect",
        evidence=tuple(
            JudgmentEvidence(label="observed_effect", value=item.value) for item in sorted(observed)
        ),
        conclusion=conclusion,
        applicable_policy="semantic contract",
        unknown_facts=unknown_facts,
    )
    return violations, judgment


def _account_resources(
    *, proposal: ActionProposal, observation: ObservationStatus
) -> tuple[ResourceJudgment | ResourceAccountingDiscrepancy, ...]:
    estimates = {item.dependency: item for item in proposal.resource_estimates}
    if isinstance(
        observation, (ObservationEstablished, ObservationPartial, ObservationContradictory)
    ):
        observations = {item.dependency: item for item in observation.resource_observations}
    else:
        observations = {}
    evidence: list[ResourceJudgment | ResourceAccountingDiscrepancy] = []
    for dependency in sorted(estimates.keys() | observations.keys()):
        estimate = estimates.get(dependency)
        observed = observations.get(dependency)
        if estimate is None or observed is None:
            evidence.append(
                ResourceAccountingDiscrepancy(
                    dependency=dependency,
                    estimate=estimate,
                    observation=observed,
                    reason="resource estimate and observation dimensions do not match",
                )
            )
        elif estimate.unit != observed.unit or estimate.amount != observed.amount:
            evidence.append(
                ResourceAccountingDiscrepancy(
                    dependency=dependency,
                    estimate=estimate,
                    observation=observed,
                    reason="measured resource use differs from the prepared estimate",
                )
            )
        else:
            evidence.append(
                ResourceJudgment(
                    dependency=dependency,
                    estimate=estimate,
                    limit=None,
                    conclusion=ObligationConclusion.SATISFIED,
                    reason="measured resource use agrees with the prepared estimate",
                )
            )
    return tuple(evidence)


def _result_judgment(
    *, proposal: ActionProposal, valid: bool, unknown: bool, world: RuntimeWorld
) -> ObligationJudgment:
    result = proposal.action.resolved.contract.relationship.result
    if result is None:
        raise AssertionError("action contract lost its result obligation")
    return ObligationJudgment(
        obligation=result.meaning_key,
        rule_id="grimoire.conformance.result",
        evidence=(),
        conclusion=(
            ObligationConclusion.UNKNOWN
            if unknown
            else ObligationConclusion.SATISFIED
            if valid
            else ObligationConclusion.UNSATISFIED
        ),
        applicable_policy=world.system_policy.identifier,
        unknown_facts=("host output could not be classified",) if unknown else (),
    )


def _violation(
    realization_id: str,
    category: ConformanceCategory,
    reason: str,
    proposal_id: str | None,
) -> RealizationConformanceViolation:
    return RealizationConformanceViolation(
        realization_id=realization_id,
        category=category,
        reason=reason,
        evidence=(JudgmentEvidence(label="realization", value=realization_id),),
        proposal_id=proposal_id,
    )


def _safe_projection(value: object) -> object:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, Enum):
        return _safe_projection(value.value)
    if is_dataclass(value) and not isinstance(value, type):
        projected_record: dict[str, object] = {"$record": type(value).__name__}
        for item in fields(value):
            if item.metadata.get("serialize", True):
                projected_record[item.name] = _safe_projection(getattr(value, item.name))
        return projected_record
    if isinstance(value, tuple):
        return [_safe_projection(item) for item in value]
    if isinstance(value, frozenset):
        projected_set = [_safe_projection(item) for item in value]
        return sorted(
            projected_set,
            key=lambda item: json.dumps(item, sort_keys=True, separators=(",", ":")),
        )
    if isinstance(value, dict) and all(isinstance(key, str) for key in value):
        return {key: _safe_projection(item) for key, item in sorted(value.items())}
    raise TypeError(f"unsafe host value: {_host_type(value)}")


def _host_type(value: object) -> str:
    kind = type(value)
    return f"{kind.__module__}.{kind.__qualname__}"


__all__ = [
    "ActionPerformance",
    "OperationEvaluation",
    "ResultClassification",
    "appraise_action",
    "contract_input_judgments",
    "evaluate_operation",
    "form_action_proposal",
    "perform_admitted_action",
    "reported_occurrence",
    "unperformed_commitment",
]
