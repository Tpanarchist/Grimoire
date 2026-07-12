"""Preparation and explicit commitment of immutable local replacements."""

from __future__ import annotations

from dataclasses import replace

from grimoire.model import (
    Absent,
    ActionSucceeded,
    Binding,
    CommitmentAlreadySatisfied,
    CommitmentCommitted,
    CommitmentDisposition,
    CommitmentInvalidated,
    CommitmentNotApplicable,
    CommitmentWithheld,
    Denied,
    Invalid,
    LocalChange,
    LocalState,
    MeaningKey,
    Name,
    ObjectValue,
    OperationalFailure,
    OutcomeUncertain,
    PartialCompletion,
    PlannedLocation,
    PreparedReplacement,
    Provenance,
    RealizationConformanceViolation,
    Refused,
    ResultKind,
    ResultObligation,
    SemanticDefinition,
    Value,
    ValueKind,
    ValueProduced,
)

type CommitmentSource = (
    ValueProduced
    | Absent
    | Invalid
    | ActionSucceeded
    | OperationalFailure
    | PartialCompletion
    | OutcomeUncertain
    | Refused
    | Denied
)


def prepare_replacement(
    *,
    location: PlannedLocation,
    accepted_result: ResultObligation,
    state: LocalState,
    replacement_rule_id: str,
    binding_definition: SemanticDefinition | None = None,
    binding_context_id: str | None = None,
    binding_provenance: tuple[Provenance, ...] = (),
) -> PreparedReplacement | Invalid:
    """Prepare a replacement without changing local or external state.

    The accepted result obligation must declare one coherent value shape. Root
    creation additionally carries all semantic binding metadata that the world
    must install if commitment succeeds.
    """

    expected = _expected_value(accepted_result)
    if isinstance(expected, Invalid):
        return expected
    expected_kind, expected_definition = expected
    current = _value_at(state, location.resolved.path)
    if isinstance(current, Invalid):
        return current
    if current != location.current:
        return Invalid(reason="planned location no longer agrees with local state")
    try:
        return PreparedReplacement(
            target=location,
            expected_value_kind=expected_kind,
            expected_value_definition=expected_definition,
            accepted_result_obligation=accepted_result.meaning_key,
            replacement_rule_id=replacement_rule_id,
            local_revision_basis=state.revision,
            binding_definition=binding_definition,
            binding_context_id=binding_context_id,
            binding_provenance=binding_provenance,
        )
    except ValueError as error:
        return Invalid(reason=str(error))


def commit_replacement(
    *,
    state: LocalState,
    prepared: PreparedReplacement,
    source: CommitmentSource,
    violations: tuple[RealizationConformanceViolation, ...] = (),
) -> tuple[LocalState, CommitmentDisposition]:
    """Commit a reported value only when preparation is current and conforming.

    This function never rewrites the expression result or external functional
    outcome. Its separate disposition describes only the local commitment.
    """

    if violations:
        return state, CommitmentWithheld(
            reason="local commitment withheld because realization conformance failed",
            violations=violations,
        )
    value = _reported_value(source)
    if value is None:
        return state, CommitmentNotApplicable(
            reason="no declared successful value is available for local commitment"
        )
    if prepared.expected_value_kind is not None and value.kind is not prepared.expected_value_kind:
        return state, CommitmentWithheld(
            reason="reported value kind violates replacement preparation"
        )

    path = prepared.target.resolved.path
    current = _value_at(state, path)
    if isinstance(current, Invalid):
        return state, CommitmentInvalidated(
            prepared=prepared,
            current_revision=state.revision,
            reason=current.reason,
            reported_value=value,
        )
    if current == value:
        return state, CommitmentAlreadySatisfied(path=path, revision=state.revision)
    if state.revision != prepared.local_revision_basis:
        return state, CommitmentInvalidated(
            prepared=prepared,
            current_revision=state.revision,
            reason="local state revision changed after replacement preparation",
            reported_value=value,
        )

    replaced = _replace_value(state, path, value)
    if isinstance(replaced, Invalid):
        return state, CommitmentInvalidated(
            prepared=prepared,
            current_revision=state.revision,
            reason=replaced.reason,
            reported_value=value,
        )
    changed_state, change = replaced
    return changed_state, CommitmentCommitted(
        change=change,
        before_revision=state.revision,
        after_revision=changed_state.revision,
    )


def _expected_value(
    accepted_result: ResultObligation,
) -> tuple[ValueKind | None, MeaningKey | None] | Invalid:
    value_cases = tuple(
        case
        for case in accepted_result.cases
        if case.kind in {ResultKind.VALUE, ResultKind.ACTION_SUCCESS}
        and (case.value_kind is not None or case.value_definition is not None)
    )
    if not value_cases:
        return Invalid(reason="replacement requires a declared successful value result")
    constraints = {(case.value_kind, case.value_definition) for case in value_cases}
    if len(constraints) != 1:
        return Invalid(reason="replacement result cases do not declare one coherent value shape")
    expected_kind, expected_definition = next(iter(constraints))
    return expected_kind, expected_definition


def _reported_value(source: CommitmentSource) -> Value | None:
    if isinstance(source, ValueProduced):
        return source.value
    if isinstance(source, ActionSucceeded):
        return source.reported_value
    return None


def _value_at(state: LocalState, path: tuple[Name, ...]) -> Value | None | Invalid:
    root, *tail = path
    current = state.get(root)
    if current is None:
        if tail:
            return Invalid(reason=f"nested location root {root} is absent")
        return None
    for segment in tail:
        if not isinstance(current, ObjectValue):
            return Invalid(reason=f"{segment} is not within a structural object")
        nested = current.field(segment)
        if nested is None:
            return Invalid(reason=f"nested structural location {segment} is absent")
        current = nested
    return current


def _replace_value(
    state: LocalState,
    path: tuple[Name, ...],
    value: Value,
) -> tuple[LocalState, LocalChange] | Invalid:
    root, *tail = path
    before_root = state.get(root)
    if not tail:
        changed = state.bind(root, value)
        return changed, LocalChange(path=path, before=before_root, after=value)
    if before_root is None:
        return Invalid(reason=f"nested location root {root} is absent")
    before = _value_at(state, path)
    if isinstance(before, Invalid) or before is None:
        return (
            before if isinstance(before, Invalid) else Invalid(reason="nested location is absent")
        )
    rebuilt = _replace_object_path(before_root, tuple(tail), value)
    if isinstance(rebuilt, Invalid):
        return rebuilt
    changed = state.bind(root, rebuilt)
    return changed, LocalChange(path=path, before=before, after=value)


def _replace_object_path(
    current: Value,
    path: tuple[Name, ...],
    value: Value,
) -> Value | Invalid:
    if not isinstance(current, ObjectValue):
        return Invalid(reason=f"{path[0]} is not within a structural object")
    segment, *tail = path
    existing = current.field(segment)
    if existing is None:
        return Invalid(reason=f"nested structural location {segment} is absent")
    replacement: Value
    if tail:
        nested = _replace_object_path(existing, tuple(tail), value)
        if isinstance(nested, Invalid):
            return nested
        replacement = nested
    else:
        replacement = value
    fields = tuple(
        Binding(name=binding.name, value=replacement) if binding.name == segment else binding
        for binding in current.fields
    )
    return replace(current, fields=fields)


__all__ = ["CommitmentSource", "commit_replacement", "prepare_replacement"]
