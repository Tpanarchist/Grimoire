from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

import grimoire.model as m
import grimoire.replacement as replacement
from grimoire.replacement import commit_replacement, prepare_replacement


def name(text: str) -> m.Name:
    return m.Name(text=text)


def meaning(label: str) -> m.MeaningKey:
    return m.create_meaning_key(namespace="replacement", name=label)


def definition(label: str) -> m.SemanticDefinition:
    return m.SemanticDefinition(
        meaning_key=meaning(label),
        kind=m.DefinitionKind.VALUE,
        description=f"value {label}",
    )


def provenance() -> tuple[m.Provenance, ...]:
    return (
        m.Provenance(
            origin=m.RelationshipOrigin.COMPOSITION,
            contributor="replacement-test",
        ),
    )


def source_span() -> m.SourceSpan:
    return m.SourceSpan(
        source_id="test.grim",
        start=m.SourcePosition(offset=0, line=1, column=1),
        end=m.SourcePosition(offset=6, line=1, column=7),
    )


def result_obligation(
    *,
    kind: m.ValueKind = m.ValueKind.TEXT,
    result_kind: m.ResultKind = m.ResultKind.VALUE,
) -> m.ResultObligation:
    return m.ResultObligation(
        meaning_key=meaning("result-obligation"),
        cases=(
            m.ResultCase(
                code=name("produced"),
                description="produced value",
                kind=result_kind,
                value_kind=kind,
            ),
        ),
    )


def unbound_location() -> m.PlannedLocation:
    resolved = m.ResolvedLocation(
        path=(name("answer"),),
        root=None,
        definition=None,
        trace=m.ResolutionTrace(
            anchor=m.UnboundLocationAnchor(root_name=name("answer"), source_span=source_span())
        ),
    )
    return m.PlannedLocation(resolved=resolved, path_steps=(), current=None)


def root_resolution(value: m.Value) -> m.ResolvedValue:
    definition_record = definition("root")
    trace = m.ResolutionTrace(
        anchor=m.ResolutionAnchor(
            root_name=name("root"),
            context_id="root-context",
            definition=definition_record,
            binding_provenance=provenance(),
        )
    )
    return m.ResolvedValue(value=value, definition=definition_record, trace=trace)


def structural_contract(label: str, context_id: str) -> m.RelationshipContract:
    return m.RelationshipContract(
        meaning_key=meaning(label),
        kind=m.DefinitionKind.VALUE,
        receiver=None,
        inputs=(),
        result=None,
        result_context_id=context_id,
    )


def nested_location(root: m.ObjectValue, leaf: m.Value) -> m.PlannedLocation:
    root_value = root_resolution(root)
    child_contract = structural_contract("child", "child-context")
    leaf_contract = structural_contract("leaf", "leaf-context")
    child_step = m.ResolutionStep(
        context_id="root-context",
        exposed_name=name("child"),
        meaning_key=child_contract.meaning_key,
        contract=child_contract,
        realization_ids=("child.v1",),
        provenance=provenance(),
    )
    leaf_step = m.ResolutionStep(
        context_id="child-context",
        exposed_name=name("leaf"),
        meaning_key=leaf_contract.meaning_key,
        contract=leaf_contract,
        realization_ids=("leaf.v1",),
        provenance=provenance(),
    )
    child = root.field("child")
    assert isinstance(child, m.ObjectValue)
    child_value = m.ResolvedValue(
        value=child,
        definition=definition("child"),
        trace=m.ResolutionTrace(anchor=root_value.trace.anchor, steps=(child_step,)),
    )
    leaf_value = m.ResolvedValue(
        value=leaf,
        definition=definition("leaf"),
        trace=m.ResolutionTrace(anchor=root_value.trace.anchor, steps=(child_step, leaf_step)),
    )

    def selected(step: m.ResolutionStep, materialized: m.ResolvedValue) -> m.PlannedPathStep:
        realization_id = step.realization_ids[0]
        return m.PlannedPathStep(
            step=step,
            selection=m.RealizationSelection(
                meaning_key=step.meaning_key,
                selected_realization_id=realization_id,
                eligible_realization_ids=(realization_id,),
                rejected=(),
                selection_rule_id="selection.sole",
                applicable_policy="policy.default",
            ),
            materialized=materialized,
        )

    resolved = m.ResolvedLocation(
        path=(name("root"), name("child"), name("leaf")),
        root=root_value,
        definition=definition("leaf"),
        trace=leaf_value.trace,
    )
    return m.PlannedLocation(
        resolved=resolved,
        path_steps=(selected(child_step, child_value), selected(leaf_step, leaf_value)),
        current=leaf,
    )


def prepare_root(state: m.LocalState | None = None) -> m.PreparedReplacement:
    state = state or m.LocalState()
    result = prepare_replacement(
        location=unbound_location(),
        accepted_result=result_obligation(),
        state=state,
        replacement_rule_id="replace.root",
        binding_definition=definition("answer"),
        binding_context_id="text-context",
        binding_provenance=provenance(),
    )
    assert isinstance(result, m.PreparedReplacement)
    return result


def test_prepare_root_is_safe_and_carries_semantic_binding_metadata() -> None:
    state = m.LocalState()
    prepared = prepare_root(state)
    assert state == m.LocalState()
    assert prepared.local_revision_basis == 0
    assert prepared.binding_definition == definition("answer")
    assert prepared.binding_context_id == "text-context"
    assert prepared.binding_provenance == provenance()


def test_root_commit_creates_one_binding_and_one_visible_revision() -> None:
    before = m.LocalState()
    prepared = prepare_root(before)
    value = m.TextValue(value="new")
    source = m.ValueProduced(value=value)

    after, disposition = commit_replacement(state=before, prepared=prepared, source=source)

    assert isinstance(disposition, m.CommitmentCommitted)
    assert before.get("answer") is None
    assert after.get("answer") == value
    assert after.revision == 1
    assert disposition.change.before is None
    assert disposition.change.after == value
    with pytest.raises(FrozenInstanceError):
        after.bindings = ()  # type: ignore[misc]


def test_nested_commit_rebuilds_only_the_structural_path() -> None:
    leaf = m.TextValue(value="before")
    sibling = m.TextValue(value="preserved")
    child = m.ObjectValue(
        type_name=name("Child"),
        fields=(m.Binding(name=name("leaf"), value=leaf),),
    )
    root = m.ObjectValue(
        type_name=name("Root"),
        fields=(
            m.Binding(name=name("child"), value=child),
            m.Binding(name=name("sibling"), value=sibling),
        ),
    )
    state = m.LocalState(bindings=(m.Binding(name=name("root"), value=root),), revision=4)
    location = nested_location(root, leaf)
    prepared = prepare_replacement(
        location=location,
        accepted_result=result_obligation(),
        state=state,
        replacement_rule_id="replace.structural",
    )
    assert isinstance(prepared, m.PreparedReplacement)

    after, disposition = commit_replacement(
        state=state,
        prepared=prepared,
        source=m.ValueProduced(value=m.TextValue(value="after")),
    )

    assert isinstance(disposition, m.CommitmentCommitted)
    changed_root = after.get("root")
    assert isinstance(changed_root, m.ObjectValue)
    changed_child = changed_root.field("child")
    assert isinstance(changed_child, m.ObjectValue)
    assert changed_child.field("leaf") == m.TextValue(value="after")
    assert changed_root.field("sibling") is sibling
    assert state.get("root") is root
    assert disposition.change.before is leaf
    assert after.revision == 5


def test_preparation_rejects_missing_success_value_and_incoherent_shapes() -> None:
    absent = m.ResultObligation(
        meaning_key=meaning("absent-result"),
        cases=(
            m.ResultCase(
                code=name("absent"),
                description="no value",
                kind=m.ResultKind.ABSENCE,
            ),
        ),
    )
    invalid = prepare_replacement(
        location=unbound_location(),
        accepted_result=absent,
        state=m.LocalState(),
        replacement_rule_id="replace.root",
    )
    assert isinstance(invalid, m.Invalid)
    assert "successful value" in invalid.reason

    incoherent = m.ResultObligation(
        meaning_key=meaning("mixed-result"),
        cases=(
            m.ResultCase(
                code=name("text"),
                description="text",
                kind=m.ResultKind.VALUE,
                value_kind=m.ValueKind.TEXT,
            ),
            m.ResultCase(
                code=name("integer"),
                description="integer",
                kind=m.ResultKind.VALUE,
                value_kind=m.ValueKind.INTEGER,
            ),
        ),
    )
    invalid = prepare_replacement(
        location=unbound_location(),
        accepted_result=incoherent,
        state=m.LocalState(),
        replacement_rule_id="replace.root",
    )
    assert isinstance(invalid, m.Invalid)
    assert "coherent" in invalid.reason


def test_preparation_rejects_stale_location_and_incomplete_root_metadata() -> None:
    location = unbound_location()
    state = m.LocalState(
        bindings=(m.Binding(name=name("answer"), value=m.TextValue(value="taken")),)
    )
    stale = prepare_replacement(
        location=location,
        accepted_result=result_obligation(),
        state=state,
        replacement_rule_id="replace.root",
        binding_definition=definition("answer"),
        binding_context_id="text-context",
        binding_provenance=provenance(),
    )
    assert isinstance(stale, m.Invalid)
    assert "no longer agrees" in stale.reason

    missing = prepare_replacement(
        location=location,
        accepted_result=result_obligation(),
        state=m.LocalState(),
        replacement_rule_id="replace.root",
    )
    assert isinstance(missing, m.Invalid)
    assert "definition, context, and provenance" in missing.reason


@pytest.mark.parametrize(
    "source",
    [
        m.Absent(reason="no value"),
        m.Invalid(reason="invalid input"),
        m.OperationalFailure(proposal_id="proposal-1", reason="failed"),
        m.PartialCompletion(proposal_id="proposal-1", reason="partial"),
        m.OutcomeUncertain(proposal_id="proposal-1", reason="unknown"),
        m.Refused(proposal_id="proposal-1", reason="condition", failed_conditions=("ready",)),
        m.Denied(
            proposal_id="proposal-1",
            reason="authority",
            missing_authority=frozenset({"perform"}),
        ),
        m.ActionSucceeded(proposal_id="proposal-1"),
    ],
)
def test_non_value_results_do_not_commit(source: object) -> None:
    state = m.LocalState()
    prepared = prepare_root(state)
    after, disposition = commit_replacement(
        state=state,
        prepared=prepared,
        source=source,  # type: ignore[arg-type]
    )
    assert after is state
    assert isinstance(disposition, m.CommitmentNotApplicable)


def test_conformance_violation_withholds_binding_without_rewriting_success() -> None:
    state = m.LocalState()
    prepared = prepare_root(state)
    reported = m.ObjectValue(type_name=name("Unexpected"))
    success = m.ActionSucceeded(proposal_id="proposal-1", reported_value=reported)
    violation = m.RealizationConformanceViolation(
        realization_id="action.v1",
        proposal_id="proposal-1",
        category=m.ConformanceCategory.VALUE_KIND,
        reason="wrong value kind",
        evidence=(),
    )

    after, disposition = commit_replacement(
        state=state,
        prepared=prepared,
        source=success,
        violations=(violation,),
    )

    assert after is state
    assert success.reported_value is reported
    assert isinstance(disposition, m.CommitmentWithheld)
    assert disposition.violations == (violation,)


def test_wrong_value_kind_is_withheld_even_without_prior_violation() -> None:
    state = m.LocalState()
    prepared = prepare_root(state)
    after, disposition = commit_replacement(
        state=state,
        prepared=prepared,
        source=m.ValueProduced(value=m.IntegerValue(value=3)),
    )
    assert after is state
    assert isinstance(disposition, m.CommitmentWithheld)


def test_idempotent_commit_is_already_satisfied_after_revision_change() -> None:
    prepared = prepare_root()
    value = m.TextValue(value="same")
    state = m.LocalState(
        bindings=(m.Binding(name=name("answer"), value=value),),
        revision=3,
    )
    after, disposition = commit_replacement(
        state=state,
        prepared=prepared,
        source=m.ValueProduced(value=value),
    )
    assert after is state
    assert isinstance(disposition, m.CommitmentAlreadySatisfied)
    assert disposition.revision == 3


def test_interference_preserves_reported_value_as_unresolved_evidence() -> None:
    prepared = prepare_root()
    intervening = m.LocalState(
        bindings=(m.Binding(name=name("other"), value=m.TextValue(value="changed")),),
        revision=1,
    )
    reported = m.TextValue(value="reported")
    after, disposition = commit_replacement(
        state=intervening,
        prepared=prepared,
        source=m.ActionSucceeded(proposal_id="proposal-1", reported_value=reported),
    )
    assert after is intervening
    assert isinstance(disposition, m.CommitmentInvalidated)
    assert disposition.prepared is prepared
    assert disposition.reported_value is reported
    assert intervening.get("answer") is None


def test_defensive_path_reading_reports_each_invalid_structural_shape() -> None:
    path = (name("root"), name("leaf"))
    missing = replacement._value_at(m.LocalState(), path)
    flat = replacement._value_at(
        m.LocalState(bindings=(m.Binding(name=name("root"), value=m.TextValue(value="flat")),)),
        path,
    )
    absent = replacement._value_at(
        m.LocalState(
            bindings=(m.Binding(name=name("root"), value=m.ObjectValue(type_name=name("Root"))),)
        ),
        path,
    )
    assert isinstance(missing, m.Invalid) and "root" in missing.reason
    assert isinstance(flat, m.Invalid) and "structural" in flat.reason
    assert isinstance(absent, m.Invalid) and "absent" in absent.reason


def test_defensive_rebuild_reports_missing_and_nonstructural_paths() -> None:
    path = (name("root"), name("leaf"))
    value = m.TextValue(value="new")
    missing = replacement._replace_value(m.LocalState(), path, value)
    flat_state = m.LocalState(
        bindings=(m.Binding(name=name("root"), value=m.TextValue(value="flat")),)
    )
    flat = replacement._replace_value(flat_state, path, value)
    absent_state = m.LocalState(
        bindings=(m.Binding(name=name("root"), value=m.ObjectValue(type_name=name("Root"))),)
    )
    absent = replacement._replace_value(absent_state, path, value)
    recursive = replacement._replace_object_path(
        m.ObjectValue(
            type_name=name("Root"),
            fields=(m.Binding(name=name("child"), value=m.TextValue(value="flat")),),
        ),
        (name("child"), name("leaf")),
        value,
    )
    missing_field = replacement._replace_object_path(
        m.ObjectValue(type_name=name("Root")),
        (name("leaf"),),
        value,
    )
    assert all(
        isinstance(item, m.Invalid) for item in (missing, flat, absent, recursive, missing_field)
    )


def test_commit_defensively_invalidates_disappearing_structure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    leaf = m.TextValue(value="before")
    child = m.ObjectValue(
        type_name=name("Child"),
        fields=(m.Binding(name=name("leaf"), value=leaf),),
    )
    root = m.ObjectValue(
        type_name=name("Root"),
        fields=(m.Binding(name=name("child"), value=child),),
    )
    state = m.LocalState(bindings=(m.Binding(name=name("root"), value=root),), revision=4)
    prepared = prepare_replacement(
        location=nested_location(root, leaf),
        accepted_result=result_obligation(),
        state=state,
        replacement_rule_id="replace.structural",
    )
    assert isinstance(prepared, m.PreparedReplacement)
    malformed = m.LocalState(
        bindings=(m.Binding(name=name("root"), value=m.TextValue(value="flat")),),
        revision=4,
    )
    invalid_preparation = prepare_replacement(
        location=nested_location(root, leaf),
        accepted_result=result_obligation(),
        state=malformed,
        replacement_rule_id="replace.structural",
    )
    assert isinstance(invalid_preparation, m.Invalid)
    _, invalidated = commit_replacement(
        state=malformed,
        prepared=prepared,
        source=m.ValueProduced(value=m.TextValue(value="after")),
    )
    assert isinstance(invalidated, m.CommitmentInvalidated)

    monkeypatch.setattr(
        replacement,
        "_replace_object_path",
        lambda *_args: m.Invalid(reason="defensive structural failure"),
    )
    rebuilt = replacement._replace_value(
        state,
        (name("root"), name("child"), name("leaf")),
        m.TextValue(value="after"),
    )
    assert isinstance(rebuilt, m.Invalid)

    monkeypatch.setattr(
        replacement,
        "_replace_value",
        lambda *_args: m.Invalid(reason="defensive replacement failure"),
    )
    _, invalidated = commit_replacement(
        state=state,
        prepared=prepared,
        source=m.ValueProduced(value=m.TextValue(value="after")),
    )
    assert isinstance(invalidated, m.CommitmentInvalidated)
