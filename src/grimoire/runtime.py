"""Fixture-independent application, appraisal, and execution primitives."""

from __future__ import annotations

from grimoire.model import (
    ActionProposal,
    Admitted,
    AppraisalJudgment,
    ContractCheck,
    ExecutionOutcome,
    ExpressionResult,
    Invalid,
    ResolvedAction,
    ResolvedOperation,
    SystemChange,
    Value,
    ValueKind,
)
from grimoire.world import ActionExecution, RuntimeWorld, resolved_action_handler


def evaluate_operation(
    world: RuntimeWorld,
    operation: ResolvedOperation,
    arguments: tuple[Value, ...],
) -> ExpressionResult:
    """Apply a checked pure implementation without changing its receiver or world."""

    check = check_values(
        receiver=operation.receiver,
        arguments=arguments,
        receiver_kinds=operation.contract.receiver.accepted_kinds,
        input_kinds=tuple(item.accepted_kinds for item in operation.contract.inputs),
    )
    if not check.valid:
        return Invalid(reason="; ".join(check.reasons))
    handler = world.operation_handler(operation.definition.meaning_key)
    if handler is None:
        return Invalid(reason="the resolved operation has no executable implementation")
    return handler(operation.receiver, arguments, operation.implementation)


def form_action_proposal(
    world: RuntimeWorld,
    action: ResolvedAction,
    arguments: tuple[Value, ...],
    *,
    proposal_id: str = "proposal-0001",
) -> ActionProposal | Invalid:
    """Validate action values and make the complete proposal inspected by appraisal."""

    check = check_values(
        receiver=action.receiver,
        arguments=arguments,
        receiver_kinds=action.contract.receiver.accepted_kinds,
        input_kinds=tuple(item.accepted_kinds for item in action.contract.inputs),
    )
    if not check.valid:
        return Invalid(reason="; ".join(check.reasons))
    return ActionProposal(
        identifier=proposal_id,
        action=action,
        arguments=arguments,
        actor=world.acting_context,
        expected_effects=action.contract.expected_effects,
    )


def appraise_action(world: RuntimeWorld, proposal: ActionProposal) -> AppraisalJudgment:
    """Ask the registered System adapter whether this proposal may begin."""

    handler = resolved_action_handler(world, proposal.action)
    return handler.appraise(proposal, world.system_state)


def execute_admitted_action(
    world: RuntimeWorld,
    proposal: ActionProposal,
    judgment: AppraisalJudgment,
) -> ActionExecution | Invalid:
    """Execute only an admitted proposal; denial and refusal remain judgments."""

    if not isinstance(judgment, Admitted):
        return Invalid(reason="only an admitted action may execute")
    handler = resolved_action_handler(world, proposal.action)
    return handler.execute(proposal, world.system_state)


def observe_execution(
    world: RuntimeWorld,
    execution: ActionExecution,
) -> tuple[RuntimeWorld, ExecutionOutcome, SystemChange | None]:
    """Install the adapter's immutable System snapshot and expose its observation."""

    return (
        world.with_system_state(execution.system_state),
        execution.outcome,
        execution.change,
    )


def check_values(
    *,
    receiver: Value,
    arguments: tuple[Value, ...],
    receiver_kinds: frozenset[ValueKind],
    input_kinds: tuple[frozenset[ValueKind], ...],
) -> ContractCheck:
    """Check arity and value kinds without invoking host implementations."""

    reasons: list[str] = []
    if receiver.kind not in receiver_kinds:
        reasons.append(f"receiver kind {receiver.kind} is not accepted")
    if len(arguments) != len(input_kinds):
        reasons.append(f"expected {len(input_kinds)} arguments but received {len(arguments)}")
    else:
        for index, (argument, accepted) in enumerate(
            zip(arguments, input_kinds, strict=True),
            start=1,
        ):
            if argument.kind not in accepted:
                reasons.append(f"argument {index} kind {argument.kind} is not accepted")
    return ContractCheck(valid=not reasons, reasons=tuple(reasons))


__all__ = [
    "appraise_action",
    "check_values",
    "evaluate_operation",
    "execute_admitted_action",
    "form_action_proposal",
    "observe_execution",
]
