from __future__ import annotations

import dataclasses
from collections.abc import Callable
from dataclasses import FrozenInstanceError

import pytest

import grimoire.model as m
from grimoire.context import finalize_context


def name(text: str) -> m.Name:
    return m.Name(text=text)


def meaning(label: str) -> m.MeaningKey:
    return m.create_meaning_key(namespace="test", name=label)


def definition(label: str, kind: m.DefinitionKind = m.DefinitionKind.VALUE) -> m.SemanticDefinition:
    return m.SemanticDefinition(
        meaning_key=meaning(label),
        kind=kind,
        description=f"meaning of {label}",
    )


def provenance(contributor: str = "test") -> tuple[m.Provenance, ...]:
    return (
        m.Provenance(
            origin=m.RelationshipOrigin.COMPOSITION,
            contributor=contributor,
            detail="test contribution",
        ),
    )


def position(offset: int) -> m.SourcePosition:
    return m.SourcePosition(offset=offset, line=1, column=offset + 1)


def span(start: int = 0, end: int = 1) -> m.SourceSpan:
    return m.SourceSpan(source_id="test.grim", start=position(start), end=position(end))


def input_obligation(label: str, kind: m.ValueKind) -> m.InputObligation:
    return m.InputObligation(
        meaning_key=meaning(f"{label}-input"),
        label=name(label),
        accepted_kinds=frozenset({kind}),
    )


def result_obligation(
    label: str,
    result_kind: m.ResultKind,
    *,
    value_kind: m.ValueKind | None = None,
    value_definition: m.MeaningKey | None = None,
) -> m.ResultObligation:
    return m.ResultObligation(
        meaning_key=meaning(f"{label}-result"),
        cases=(
            m.ResultCase(
                code=name(label),
                description=f"{label} result",
                kind=result_kind,
                value_kind=value_kind,
                value_definition=value_definition,
            ),
        ),
    )


def operation_contract(label: str = "calculate") -> m.OperationContract:
    relationship = m.RelationshipContract(
        meaning_key=meaning(label),
        kind=m.DefinitionKind.OPERATION,
        receiver=input_obligation("receiver", m.ValueKind.INTEGER),
        inputs=(input_obligation("operand", m.ValueKind.INTEGER),),
        result=result_obligation(
            "produced",
            m.ResultKind.VALUE,
            value_kind=m.ValueKind.INTEGER,
        ),
        resources=(
            m.ResourceObligation(
                meaning_key=meaning("resource-obligation"),
                dependency=m.Dependency(
                    name=name("work"),
                    description="bounded work",
                    unit="steps",
                    bounded=True,
                ),
            ),
        ),
        guarantees=(
            m.GuaranteeObligation(
                meaning_key=meaning("guarantee-obligation"),
                label=name("deterministic"),
                guarantee=meaning("deterministic"),
            ),
        ),
        result_context_id="integer",
    )
    return m.OperationContract(relationship=relationship)


def action_contract(label: str = "act") -> m.ActionContract:
    system = meaning("external-system")
    relationship = m.RelationshipContract(
        meaning_key=meaning(label),
        kind=m.DefinitionKind.ACTION,
        receiver=input_obligation("receiver", m.ValueKind.OBJECT),
        inputs=(input_obligation("payload", m.ValueKind.TEXT),),
        result=result_obligation(
            "succeeded",
            m.ResultKind.ACTION_SUCCESS,
            value_definition=meaning("reported-object"),
        ),
        conditions=(
            m.ConditionObligation(
                meaning_key=meaning("condition"),
                label=name("ready"),
                rule_id="rule.ready",
            ),
        ),
        authorities=(
            m.AuthorityObligation(
                meaning_key=meaning("authority"),
                label=name("perform"),
                authority="perform",
                rule_id="rule.authority",
            ),
        ),
        effects=(
            m.EffectObligation(
                meaning_key=meaning("effect-obligation"),
                label=name("changed"),
                system=system,
                effect=meaning("changed-effect"),
            ),
        ),
        resources=(
            m.ResourceObligation(
                meaning_key=meaning("action-resource"),
                dependency=m.Dependency(
                    name=name("requests"),
                    description="external requests",
                    unit="requests",
                    bounded=True,
                ),
            ),
        ),
    )
    return m.ActionContract(relationship=relationship, system=system)


def root_resolution(value: m.Value | None = None) -> m.ResolvedValue:
    definition_record = definition("root")
    root_value = value or m.IntegerValue(value=10)
    trace = m.ResolutionTrace(
        anchor=m.ResolutionAnchor(
            root_name=name("root"),
            context_id="root-context",
            definition=definition_record,
            binding_provenance=provenance(),
        )
    )
    return m.ResolvedValue(value=root_value, definition=definition_record, trace=trace)


def selection(label: str, realization_id: str) -> m.RealizationSelection:
    return m.RealizationSelection(
        meaning_key=meaning(label),
        selected_realization_id=realization_id,
        eligible_realization_ids=(realization_id,),
        rejected=(),
        selection_rule_id="selection.sole",
        applicable_policy="policy.default",
    )


def planned_operation() -> m.PlannedOperation:
    contract = operation_contract()
    definition_record = definition("calculate", m.DefinitionKind.OPERATION)
    root = root_resolution()
    trace = m.ResolutionTrace(
        anchor=root.trace.anchor,
        steps=(
            m.ResolutionStep(
                context_id="integer",
                exposed_name=name("calculate"),
                meaning_key=definition_record.meaning_key,
                contract=contract.relationship,
                realization_ids=("op.v1",),
                provenance=provenance(),
            ),
        ),
    )
    resolved = m.ResolvedOperation(
        root=root,
        definition=definition_record,
        contract=contract,
        realization_ids=("op.v1",),
        trace=trace,
    )
    return m.PlannedOperation(
        resolved=resolved,
        path_steps=(),
        receiver=root,
        selection=selection("calculate", "op.v1"),
    )


def planned_action() -> m.PlannedAction:
    contract = action_contract()
    definition_record = definition("act", m.DefinitionKind.ACTION)
    root = root_resolution(m.ObjectValue(type_name=name("Actor")))
    trace = m.ResolutionTrace(
        anchor=root.trace.anchor,
        steps=(
            m.ResolutionStep(
                context_id="actor",
                exposed_name=name("act"),
                meaning_key=definition_record.meaning_key,
                contract=contract.relationship,
                realization_ids=("action.v1",),
                provenance=provenance(),
            ),
        ),
    )
    resolved = m.ResolvedAction(
        root=root,
        definition=definition_record,
        contract=contract,
        realization_ids=("action.v1",),
        trace=trace,
    )
    return m.PlannedAction(
        resolved=resolved,
        path_steps=(),
        receiver=root,
        selection=selection("act", "action.v1"),
    )


def resolved_input() -> m.ResolvedInput:
    value = m.TextValue(value="hello")
    return m.ResolvedInput(
        value=value,
        named_resolution=root_resolution(value),
    )


def satisfied_judgment(label: str = "input") -> m.ObligationJudgment:
    return m.ObligationJudgment(
        obligation=meaning(label),
        rule_id=f"rule.{label}",
        evidence=(m.JudgmentEvidence(label=label, value="satisfied"),),
        conclusion=m.ObligationConclusion.SATISFIED,
        applicable_policy="policy.default",
    )


def proposal() -> m.ActionProposal:
    planned = planned_action()
    return m.ActionProposal(
        identifier="proposal-1",
        action=planned,
        arguments=(resolved_input(),),
        actor=m.ActingContext(identifier="actor", authority=frozenset({"perform"})),
        expected_effects=planned.resolved.contract.relationship.effects,
        resource_estimates=(
            m.ResourceEstimate(
                realization_id="action.v1",
                dependency=planned.resolved.contract.relationship.resources[0].meaning_key,
                amount=1,
                unit="requests",
                estimator_id="estimate",
            ),
        ),
        obligation_judgments=(satisfied_judgment(),),
    )


def test_core_records_are_frozen_slotted_and_keyword_only() -> None:
    records = tuple(
        value
        for value in vars(m).values()
        if isinstance(value, type)
        and value.__module__ == m.__name__
        and dataclasses.is_dataclass(value)
    )
    assert records
    for record in records:
        parameters = vars(record)["__dataclass_params__"]
        assert parameters.frozen
        assert parameters.slots
        assert all(field.kw_only for field in dataclasses.fields(record))


def test_names_spans_and_integer_lexemes_are_exact() -> None:
    syntax = m.IntegerSyntax(value=7, text="007", span=span(0, 3))
    assert syntax.text == "007"
    with pytest.raises(m.ModelInvariantError, match="reserved"):
        name("do")
    with pytest.raises(m.ModelInvariantError, match="ASCII"):
        m.IntegerSyntax(value=7, text="７", span=span())  # noqa: RUF001
    with pytest.raises(m.ModelInvariantError, match="agree"):
        m.IntegerSyntax(value=7, text="008", span=span())
    with pytest.raises(m.ModelInvariantError, match="precedes"):
        m.SourceSpan(source_id="x", start=position(2), end=position(1))


def test_value_equality_has_no_provenance_and_local_revision_is_visible() -> None:
    first = m.IntegerValue(value=4)
    second = m.IntegerValue(value=4)
    assert first == second
    state = m.LocalState()
    changed = state.bind(name("answer"), first)
    assert state.revision == 0
    assert changed.revision == 1
    assert changed.bind(name("answer"), second) is changed
    with pytest.raises(FrozenInstanceError):
        changed.revision = 4  # type: ignore[misc]


def test_definition_registry_uses_meaning_not_temporary_identity() -> None:
    item = definition("item")
    registry = m.DefinitionRegistry.empty().register(item)
    assert registry.register(item) is registry
    with pytest.raises(m.DefinitionConflictError):
        registry.register(
            m.SemanticDefinition(
                meaning_key=item.meaning_key,
                kind=m.DefinitionKind.VALUE,
                description="incompatible description",
            )
        )


def test_context_merges_same_meaning_contract_and_sorted_provenance() -> None:
    item = definition("item")
    contract = m.RelationshipContract(
        meaning_key=item.meaning_key,
        kind=m.DefinitionKind.VALUE,
        receiver=None,
        inputs=(),
        result=None,
        result_context_id="item",
    )
    registry = m.DefinitionRegistry.empty().register(item)
    context = finalize_context(
        m.ContextDraft(
            identifier="root",
            candidates=(
                m.RelationshipCandidate(
                    exposed_name=name("item"),
                    meaning_key=item.meaning_key,
                    contract=contract,
                    provenance=provenance("z"),
                    realization_ids=("value.z",),
                ),
                m.RelationshipCandidate(
                    exposed_name=name("item"),
                    meaning_key=item.meaning_key,
                    contract=contract,
                    provenance=provenance("a"),
                    realization_ids=("value.a",),
                ),
            ),
        ),
        registry,
    )
    assert isinstance(context, m.CoherentContext)
    relationship = context.resolve("item")
    assert relationship is not None
    assert relationship.realization_ids == ("value.a", "value.z")
    assert tuple(item.contributor for item in relationship.provenance) == ("a", "z")


def test_context_reports_meaning_conflict_and_rejects_contract_drift() -> None:
    left = definition("left")
    right = definition("right")
    registry = m.DefinitionRegistry.empty().register(left).register(right)

    def candidate(definition_record: m.SemanticDefinition) -> m.RelationshipCandidate:
        return m.RelationshipCandidate(
            exposed_name=name("same"),
            meaning_key=definition_record.meaning_key,
            contract=m.RelationshipContract(
                meaning_key=definition_record.meaning_key,
                kind=m.DefinitionKind.VALUE,
                receiver=None,
                inputs=(),
                result=None,
            ),
            provenance=provenance(definition_record.description),
        )

    conflict = finalize_context(
        m.ContextDraft(identifier="root", candidates=(candidate(left), candidate(right))),
        registry,
    )
    assert isinstance(conflict, m.ContextConflict)

    drifted = m.RelationshipContract(
        meaning_key=left.meaning_key,
        kind=m.DefinitionKind.VALUE,
        receiver=None,
        inputs=(),
        result=None,
        result_context_id="elsewhere",
    )
    with pytest.raises(m.ModelInvariantError, match="incompatible contracts"):
        finalize_context(
            m.ContextDraft(
                identifier="root",
                candidates=(
                    candidate(left),
                    m.RelationshipCandidate(
                        exposed_name=name("same"),
                        meaning_key=left.meaning_key,
                        contract=drifted,
                        provenance=provenance("drift"),
                    ),
                ),
            ),
            registry,
        )

    with pytest.raises(m.ModelInvariantError, match="unregistered"):
        finalize_context(
            m.ContextDraft(identifier="root", candidates=(candidate(left),)),
            m.DefinitionRegistry.empty(),
        )


def test_relationship_contracts_are_structured_and_pure_operations_reject_effects() -> None:
    contract = operation_contract()
    assert contract.results[0].kind is m.ResultKind.VALUE
    assert contract.dependencies[0].name == name("work")
    with pytest.raises(m.ModelInvariantError, match="pure operation"):
        m.RelationshipContract(
            meaning_key=meaning("bad"),
            kind=m.DefinitionKind.OPERATION,
            receiver=input_obligation("receiver", m.ValueKind.INTEGER),
            inputs=(),
            result=result_obligation(
                "produced", m.ResultKind.VALUE, value_kind=m.ValueKind.INTEGER
            ),
            effects=action_contract().relationship.effects,
        )
    with pytest.raises(m.ModelInvariantError, match="cannot admit"):
        m.ResultCase(
            code=name("absent"),
            description="absence",
            kind=m.ResultKind.ABSENCE,
            value_kind=m.ValueKind.TEXT,
        )


def test_realizations_record_handler_identities_and_contract_sameness() -> None:
    contract = operation_contract()
    implementation = m.OperationImplementation(
        identifier="op.v1",
        operation=contract.meaning_key,
        contract=contract.relationship,
        evaluator_id="evaluate.integer",
        estimator_id="estimate.integer",
        classifier_id="classify.integer",
        applicability_rule_id="applicable.integer",
        guarantees=frozenset({meaning("deterministic")}),
    )
    assert implementation.evaluator_id == "evaluate.integer"
    with pytest.raises(m.ModelInvariantError, match="meanings"):
        m.OperationImplementation(
            identifier="bad",
            operation=meaning("other"),
            contract=contract.relationship,
            evaluator_id="evaluate",
            estimator_id="estimate",
            classifier_id="classify",
            applicability_rule_id="applicable",
        )

    action = action_contract()
    adapter = m.ActionRealization(
        identifier="action.v1",
        action=action.meaning_key,
        contract=action.relationship,
        executor_id="execute",
        observer_id="observe",
        estimator_id="estimate",
        classifier_id="classify",
        applicability_rule_id="applicable",
    )
    assert adapter.executor_id != adapter.observer_id


def test_selection_records_every_eligible_and_rejected_realization() -> None:
    rejected = m.RealizationRejection(realization_id="op.disabled", reasons=("disabled by trust",))
    chosen = m.RealizationSelection(
        meaning_key=meaning("calculate"),
        selected_realization_id="op.preferred",
        eligible_realization_ids=("op.alternate", "op.preferred"),
        rejected=(rejected,),
        selection_rule_id="policy.preference",
        applicable_policy="policy.default",
        caller_requirements=("fast",),
    )
    assert chosen.selected_realization_id == "op.preferred"
    assert m.NoApplicableRealization(meaning_key=meaning("missing"), rejected=()).rejected == ()
    with pytest.raises(m.ModelInvariantError, match="multiple"):
        m.UnresolvedRealizationSelection(
            meaning_key=meaning("calculate"),
            eligible_realization_ids=("only",),
            reason="no selection rule",
        )


def test_resource_policy_and_obligation_judgments_are_explicit() -> None:
    dependency = meaning("requests")
    estimate = m.ResourceEstimate(
        realization_id="action.v1",
        dependency=dependency,
        amount=1,
        unit="requests",
        estimator_id="estimate",
    )
    limit = m.ResourceLimit(
        dependency=dependency,
        amount=10,
        unit="requests",
        policy_id="policy.default",
    )
    judgment = m.ResourceJudgment(
        dependency=dependency,
        estimate=estimate,
        limit=limit,
        conclusion=m.ObligationConclusion.SATISFIED,
        reason="within limit",
    )
    obligation = m.ObligationJudgment(
        obligation=meaning("authority"),
        rule_id="rule.authority",
        evidence=(m.JudgmentEvidence(label="authority", value="perform"),),
        conclusion=m.ObligationConclusion.SATISFIED,
        applicable_policy="policy.default",
    )
    policy = m.SystemPolicy(
        identifier="policy.default",
        authority_rule_id="rule.authority",
        resource_limits=(limit,),
        required_guarantees=frozenset({meaning("deterministic")}),
    )
    assert judgment.limit in policy.resource_limits
    assert obligation.unknown_facts == ()
    with pytest.raises(m.ModelInvariantError, match="unknown facts"):
        m.ObligationJudgment(
            obligation=meaning("condition"),
            rule_id="rule",
            evidence=(),
            conclusion=m.ObligationConclusion.UNKNOWN,
            applicable_policy="policy.default",
        )


def test_semantic_resolution_precedes_path_materialization() -> None:
    operation = planned_operation()
    assert operation.resolved.root is operation.receiver
    assert operation.resolved.realization_ids == ("op.v1",)
    assert operation.selection.selected_realization_id == "op.v1"

    unbound = m.ResolvedLocation(
        path=(name("new_root"),),
        root=None,
        definition=None,
        trace=m.ResolutionTrace(
            anchor=m.UnboundLocationAnchor(root_name=name("new_root"), source_span=span())
        ),
    )
    location = m.PlannedLocation(resolved=unbound, path_steps=(), current=None)
    assert location.current is None

    with pytest.raises(m.ModelInvariantError, match="root creation"):
        m.ResolvedLocation(
            path=(name("new_root"), name("nested")),
            root=None,
            definition=None,
            trace=unbound.trace,
        )


def test_resolved_inputs_preserve_named_and_exact_literal_evidence() -> None:
    named = resolved_input()
    literal_value = m.IntegerValue(value=7)
    literal = m.ResolvedInput(
        value=literal_value,
        literal_span=span(0, 3),
        literal_text="007",
    )
    assert named.named_resolution is not None
    assert literal.literal_text == "007"
    with pytest.raises(m.ModelInvariantError, match="exactly one"):
        m.ResolvedInput(value=literal_value)


def test_operation_derivation_explains_equal_raw_values_without_changing_equality() -> None:
    operation = planned_operation()
    argument = m.ResolvedInput(
        value=m.IntegerValue(value=2),
        literal_span=span(),
        literal_text="2",
    )
    cost = m.CostExplanation(
        implementation_id="op.v1",
        dependencies=operation.resolved.contract.dependencies,
        summary="one bounded step",
    )
    invocation = m.OperationInvocation(
        operation=operation,
        inputs=(argument,),
        contract_judgments=(satisfied_judgment(),),
        resource_estimates=(
            m.ResourceEstimate(
                realization_id="op.v1",
                dependency=operation.resolved.contract.relationship.resources[0].meaning_key,
                amount=1,
                unit="steps",
                estimator_id="estimate.integer",
            ),
        ),
        cost_evidence=cost,
    )
    value = m.IntegerValue(value=8)
    derivation = m.ValueDerivation(
        value=value,
        result_case=operation.resolved.contract.results[0],
        invocation=invocation,
    )
    produced = m.ValueProduced(value=m.IntegerValue(value=8), cost=cost, derivation=derivation)
    assert produced.value == value
    assert produced.derivation is derivation


def test_reported_occurrence_preserves_boundary_evidence_without_host_object() -> None:
    occurrence = m.ReportedOccurrence(
        host_type="builtins.object",
        stable_representation=None,
        serialization_status=m.SerializationStatus.UNAVAILABLE,
        realization_id="action.v1",
        proposal_id="proposal-1",
    )
    assert not hasattr(occurrence, "host_object")
    with pytest.raises(m.ModelInvariantError, match="stable representation"):
        m.ReportedOccurrence(
            host_type="builtins.str",
            stable_representation=None,
            serialization_status=m.SerializationStatus.SERIALIZED,
            realization_id="action.v1",
            proposal_id="proposal-1",
        )


def test_observation_status_never_conflates_unavailable_with_no_change() -> None:
    unavailable = m.ObservationUnavailable(observer_id="observe", reason="connection lost")
    uncertain = m.OutcomeUncertain(proposal_id="proposal-1", reason="effect cannot be established")
    assert unavailable.reason
    assert uncertain.reason
    with pytest.raises(m.ModelInvariantError, match="unknown facts"):
        m.ObservationPartial(
            system_changes=(),
            resource_observations=(),
            observer_id="observe",
            unknown_facts=(),
        )


def test_prepared_root_replacement_requires_semantic_binding_metadata() -> None:
    unbound = m.ResolvedLocation(
        path=(name("result"),),
        root=None,
        definition=None,
        trace=m.ResolutionTrace(
            anchor=m.UnboundLocationAnchor(root_name=name("result"), source_span=span())
        ),
    )
    location = m.PlannedLocation(resolved=unbound, path_steps=(), current=None)
    with pytest.raises(m.ModelInvariantError, match="definition, context, and provenance"):
        m.PreparedReplacement(
            target=location,
            expected_value_kind=m.ValueKind.OBJECT,
            expected_value_definition=meaning("reported-object"),
            accepted_result_obligation=meaning("act-result"),
            replacement_rule_id="replace.root",
            local_revision_basis=4,
        )

    prepared = m.PreparedReplacement(
        target=location,
        expected_value_kind=m.ValueKind.OBJECT,
        expected_value_definition=meaning("reported-object"),
        accepted_result_obligation=meaning("act-result"),
        replacement_rule_id="replace.root",
        local_revision_basis=4,
        binding_definition=definition("reported-object"),
        binding_context_id="reported-object",
        binding_provenance=provenance(),
    )
    invalidated = m.CommitmentInvalidated(
        prepared=prepared,
        current_revision=5,
        reason="local state changed",
        reported_value=m.ObjectValue(type_name=name("Reported")),
    )
    assert invalidated.reported_value is not None


def test_action_report_requires_complete_accounting_tail_after_admission() -> None:
    action_proposal = proposal()
    admitted = m.Admitted(proposal_id="proposal-1", reason="all obligations satisfied")
    outcome = m.ActionSucceeded(
        proposal_id="proposal-1",
        reported_value=m.ObjectValue(type_name=name("Reported")),
    )
    occurrence = m.ReportedOccurrence(
        host_type="fixture.Reported",
        stable_representation='{"type":"Reported"}',
        serialization_status=m.SerializationStatus.SERIALIZED,
        realization_id="action.v1",
        proposal_id="proposal-1",
    )
    execution = m.ExecutionRecord(
        proposal_id="proposal-1",
        realization_id="action.v1",
        reported_outcome=outcome,
        reported_occurrence=occurrence,
    )
    observation = m.ObservationEstablished(
        system_changes=(),
        resource_observations=(),
        observer_id="observe",
    )
    report = m.ActionReport(
        proposal=action_proposal,
        appraisal=admitted,
        execution=execution,
        observation=observation,
        functional_outcome=outcome,
        conformance_judgments=(satisfied_judgment("result"),),
        resource_judgments=(),
        commitment=m.CommitmentNotApplicable(reason="no local target"),
    )
    assert report.execution is execution

    with pytest.raises(m.ModelInvariantError, match="complete performance"):
        m.ActionReport(
            proposal=action_proposal,
            appraisal=admitted,
            execution=execution,
            observation=None,
            functional_outcome=outcome,
            conformance_judgments=(satisfied_judgment("result"),),
            resource_judgments=(),
            commitment=m.CommitmentNotApplicable(reason="no local target"),
        )


def test_conformance_violation_yields_visible_world_trust_change() -> None:
    violation = m.RealizationConformanceViolation(
        realization_id="action.v1",
        proposal_id="proposal-1",
        category=m.ConformanceCategory.EFFECT,
        reason="undeclared effect observed",
        evidence=(m.JudgmentEvidence(label="effect", value="extra record"),),
    )
    trust = m.WorldTrustChange(
        affected_system=meaning("external-system"),
        realization_id="action.v1",
        previous_status=m.RealizationTrustStatus.AVAILABLE,
        current_status=m.RealizationTrustStatus.DISABLED_PENDING_RECONCILIATION,
        basis=violation.reason,
    )
    assert trust.current_status is m.RealizationTrustStatus.DISABLED_PENDING_RECONCILIATION
    assert m.CommitmentWithheld(reason="nonconforming", violations=(violation,)).violations


def test_preparation_fingerprint_data_rejects_nondeterministic_order() -> None:
    with pytest.raises(m.ModelInvariantError, match="sorted"):
        m.PreparationFingerprintData(
            source_id="test.grim",
            source_text="root.calculate(2)",
            fixture_id="test",
            fixture_options_json="{}",
            local_revision=0,
            system_revisions=(("z", 1), ("a", 1)),
            resolved_meanings=("test:calculate",),
            target_basis_json="null",
            selected_realization_ids=("op.v1",),
            caller_requirements=(),
            obligations_json="[]",
            judgments_json="[]",
            resource_estimates_json="[]",
            resource_policy_json="{}",
            expected_effects=(),
            result_cases_json="[]",
            replacement_rule_id=None,
        )


@pytest.mark.parametrize("options", ["{", '{"b":1,"a":2}'])
def test_preparation_fingerprint_requires_canonical_json(options: str) -> None:
    with pytest.raises(m.ModelInvariantError, match=r"valid JSON|canonical tagged JSON"):
        m.PreparationFingerprintData(
            source_id="test.grim",
            source_text="root.calculate(2)",
            fixture_id="test",
            fixture_options_json=options,
            local_revision=0,
            system_revisions=(),
            resolved_meanings=(),
            target_basis_json="null",
            selected_realization_ids=(),
            caller_requirements=(),
            obligations_json="[]",
            judgments_json="[]",
            resource_estimates_json="[]",
            resource_policy_json="{}",
            expected_effects=(),
            result_cases_json="[]",
            replacement_rule_id=None,
        )


def test_pipeline_report_carries_fingerprint_but_not_world_in_serialized_records() -> None:
    data = m.PreparationFingerprintData(
        source_id="test.grim",
        source_text="root.calculate(2)",
        fixture_id="test",
        fixture_options_json="{}",
        local_revision=0,
        system_revisions=(("external", 0),),
        resolved_meanings=("test:calculate",),
        target_basis_json="null",
        selected_realization_ids=("op.v1",),
        caller_requirements=(),
        obligations_json="[]",
        judgments_json="[]",
        resource_estimates_json="[]",
        resource_policy_json="{}",
        expected_effects=(),
        result_cases_json="[]",
        replacement_rule_id=None,
    )
    fingerprint = m.PreparationFingerprint(algorithm="sha256", digest="abc", data=data)
    source = m.SourceDocument(source_id="test.grim", text=data.source_text)
    report = m.PipelineReport(
        source=source,
        artifacts=(
            m.PipelineArtifact(
                stage=m.StageKind.SOURCE,
                record_type="SourceDocument",
                summary="source received",
                records=(source,),
            ),
        ),
        preparation_fingerprint=fingerprint,
        world_after=object(),
    )
    assert report.preparation_fingerprint is fingerprint
    assert report.completed_stages == (m.StageKind.SOURCE,)


def test_pipeline_report_projects_nested_semantic_evidence() -> None:
    action = successful_action_report()
    system = action.proposal.action.resolved.contract.system
    trust = m.WorldTrustChange(
        affected_system=system,
        realization_id="action.v1",
        previous_status=m.RealizationTrustStatus.AVAILABLE,
        current_status=m.RealizationTrustStatus.DISABLED_PENDING_RECONCILIATION,
        basis="test violation",
    )
    action = dataclasses.replace(action, trust_changes=(trust,))
    derivation = planned_value_derivation()
    produced = m.ValueProduced(value=derivation.value, derivation=derivation)
    estimate = action.proposal.resource_estimates[0]
    observation = m.ResourceObservation(
        realization_id=estimate.realization_id,
        dependency=estimate.dependency,
        amount=estimate.amount,
        unit=estimate.unit,
        observer_id="observe",
    )
    resource_judgment = m.ResourceJudgment(
        dependency=estimate.dependency,
        estimate=estimate,
        limit=None,
        conclusion=m.ObligationConclusion.SATISFIED,
        reason="accounted",
    )
    discrepancy = m.ResourceAccountingDiscrepancy(
        dependency=estimate.dependency,
        estimate=estimate,
        observation=None,
        reason="test discrepancy",
    )
    source = m.SourceDocument(source_id="projection.grim", text="root.calculate(1)")
    report = m.PipelineReport(
        source=source,
        artifacts=(
            m.PipelineArtifact(
                stage=m.StageKind.SOURCE,
                record_type="SemanticEvidence",
                summary="all evidence",
                records=(
                    produced,
                    derivation.invocation,
                    action.proposal,
                    action,
                    observation,
                    resource_judgment,
                    discrepancy,
                ),
            ),
        ),
    )
    assert report.records
    assert report.expression_result is produced
    assert report.judgment is action.appraisal
    assert report.functional_outcome is action.functional_outcome
    assert report.execution_outcome is action.functional_outcome
    assert report.action_report is action
    assert isinstance(action.observation, m.ObservationEstablished)
    assert report.system_changes == action.observation.system_changes
    assert report.trust_changes == (trust,)
    assert estimate in report.resource_estimates
    assert observation in report.resource_observations
    assert resource_judgment in report.resource_judgments
    assert discrepancy in report.resource_discrepancies
    assert resource_judgment in report.resource_accounting
    assert report.conformance_judgments
    assert set(derivation.invocation.cost_evidence.dependencies) <= set(report.cost_dependencies)

    change = m.LocalChange(
        path=(name("value"),),
        before=m.IntegerValue(value=1),
        after=m.IntegerValue(value=2),
    )
    committed = m.CommitmentCommitted(change=change, before_revision=0, after_revision=1)
    committed_action = dataclasses.replace(action, commitment=committed)
    committed_report = m.PipelineReport(
        source=source,
        artifacts=(
            m.PipelineArtifact(
                stage=m.StageKind.SOURCE,
                record_type="ActionReport",
                summary="nested local change",
                records=(committed_action,),
            ),
        ),
    )
    assert committed_report.local_changes == (change,)


def test_pipeline_report_and_performance_stage_invariants() -> None:
    source = m.SourceDocument(source_id="test.grim", text="root.calculate(1)")
    source_artifact = m.PipelineArtifact(
        stage=m.StageKind.SOURCE,
        record_type="SourceDocument",
        summary="source",
    )
    with pytest.raises(m.ModelInvariantError, match="at most one"):
        m.PipelineReport(source=source, artifacts=(source_artifact, source_artifact))
    with pytest.raises(m.ModelInvariantError, match="begin with"):
        m.PipelineReport(
            source=source,
            artifacts=(
                m.PipelineArtifact(
                    stage=m.StageKind.PARSED,
                    record_type="Syntax",
                    summary="parsed",
                ),
            ),
        )
    with pytest.raises(m.ModelInvariantError, match="must not be empty"):
        m.StageRequiresPerformance(
            requested_stage=m.StageKind.ACTION_EXECUTED,
            explanation="",
        )
    planning_only = m.PipelineReport(
        source=source,
        artifacts=(
            m.PipelineArtifact(
                stage=m.StageKind.SOURCE,
                record_type="SourceDocument",
                summary="source",
            ),
            m.PipelineArtifact(
                stage=m.StageKind.REALIZATION_PLANNED,
                record_type="ObligationJudgment",
                summary="applicability",
                records=(satisfied_judgment("applicability"),),
            ),
        ),
    )
    assert planning_only.conformance_judgments == ()


def test_generic_model_exports_no_fixture_vocabulary() -> None:
    forbidden = {"ReceiptValue", "MessengerMode", "MessengerState", "Delivery"}
    assert forbidden.isdisjoint(m.__all__)
    assert all(not hasattr(m, item) for item in forbidden)


@pytest.mark.parametrize(
    ("factory", "reason"),
    [
        (lambda: m.SourceDocument(source_id=" ", text=""), "empty"),
        (lambda: name("not-valid"), "identifier"),
        (lambda: m.SourcePosition(offset=-1, line=1, column=1), "non-negative"),
        (lambda: m.SourcePosition(offset=0, line=1, column=0), "one-based"),
        (
            lambda: m.SourceSpan(
                source_id="x",
                start=m.SourcePosition(offset=1, line=2, column=1),
                end=m.SourcePosition(offset=2, line=1, column=2),
            ),
            "end line",
        ),
        (
            lambda: m.SourceSpan(
                source_id="x",
                start=m.SourcePosition(offset=1, line=1, column=3),
                end=m.SourcePosition(offset=2, line=1, column=2),
            ),
            "end column",
        ),
        (lambda: m.IntegerSyntax(value=-1, text="1", span=span()), "unsigned"),
        (lambda: m.LogicValue(value=1), "bool"),  # type: ignore[arg-type]
        (lambda: m.IntegerValue(value=True), "int"),
        (
            lambda: m.ObjectValue(
                type_name=name("Duplicate"),
                fields=(
                    m.Binding(name=name("field"), value=m.TextValue(value="a")),
                    m.Binding(name=name("field"), value=m.TextValue(value="b")),
                ),
            ),
            "unique",
        ),
        (
            lambda: m.LocalState(
                bindings=(
                    m.Binding(name=name("item"), value=m.TextValue(value="a")),
                    m.Binding(name=name("item"), value=m.TextValue(value="b")),
                )
            ),
            "unique",
        ),
        (lambda: m.LocalState(revision=-1), "non-negative"),
        (lambda: m.MeaningKey(value="bad key"), "whitespace"),
        (
            lambda: m.SemanticDefinition(
                meaning_key=meaning("bad-signature"),
                kind=m.DefinitionKind.VALUE,
                description="bad",
                signature=("",),
            ),
            "signature",
        ),
        (
            lambda: m.ValueRequirement(label=name("value"), accepted_kinds=frozenset()),
            "at least one",
        ),
        (
            lambda: m.InputObligation(
                meaning_key=meaning("empty-input"),
                label=name("input"),
                accepted_kinds=frozenset(),
            ),
            "kind or definition",
        ),
        (
            lambda: m.ResultObligation(meaning_key=meaning("empty-result"), cases=()),
            "at least one",
        ),
    ],
)
def test_basic_record_invariants_reject_invalid_construction(
    factory: Callable[[], object],
    reason: str,
) -> None:
    with pytest.raises(m.ModelInvariantError, match=reason):
        factory()


def test_syntax_shape_invariants_cover_containment_and_order() -> None:
    first = m.NameSyntax(name=name("first"), span=span(2, 7))
    second = m.NameSyntax(name=name("second"), span=span(8, 14))
    with pytest.raises(m.ModelInvariantError, match="at least one segment"):
        m.PathSyntax(segments=(), span=span())
    with pytest.raises(m.ModelInvariantError, match="within"):
        m.PathSyntax(segments=(first,), span=span(0, 1))
    with pytest.raises(m.ModelInvariantError, match="ordered"):
        m.PathSyntax(segments=(second, first), span=span(0, 14))

    single = m.PathSyntax(segments=(first,), span=span(2, 7))
    with pytest.raises(m.ModelInvariantError, match="one dot"):
        m.ApplicationSyntax(path=single, arguments=(), span=span(2, 7))
    path = m.PathSyntax(segments=(first, second), span=span(2, 14))
    with pytest.raises(m.ModelInvariantError, match="path must lie"):
        m.ApplicationSyntax(path=path, arguments=(), span=span(0, 1))
    outside = m.IntegerSyntax(value=1, text="1", span=span(15, 16))
    with pytest.raises(m.ModelInvariantError, match="arguments"):
        m.ApplicationSyntax(path=path, arguments=(outside,), span=span(2, 14))

    application = m.ApplicationSyntax(path=path, arguments=(), span=span(2, 16))
    with pytest.raises(m.ModelInvariantError, match="action application"):
        m.ActionSyntax(application=application, span=span(0, 1))
    location = m.PathSyntax(segments=(first,), span=span(2, 7))
    with pytest.raises(m.ModelInvariantError, match="update parts"):
        m.UpdateSyntax(location=location, value=application, span=span(0, 1))
    with pytest.raises(m.ModelInvariantError, match="precede"):
        m.UpdateSyntax(location=location, value=application, span=span(2, 16))


def test_map_and_collection_records_are_immutable_and_queryable() -> None:
    value = m.IntegerValue(value=3)
    mapping = m.MapValue(entries=((m.TextValue(value="key"), value),))
    assert mapping.kind is m.ValueKind.MAP
    assert mapping.at("key") is value
    assert mapping.at(m.TextValue(value="missing")) is None
    assert m.LogicValue(value=True).kind is m.ValueKind.LOGIC
    with pytest.raises(m.ModelInvariantError, match="immutable pair"):
        m.MapValue(entries=((m.TextValue(value="key"),),))  # type: ignore[arg-type]
    with pytest.raises(m.ModelInvariantError, match="unique"):
        m.MapValue(
            entries=(
                (m.TextValue(value="key"), value),
                (m.TextValue(value="key"), m.IntegerValue(value=4)),
            )
        )


def test_registry_context_and_contract_defensive_invariants() -> None:
    item = definition("duplicate")
    with pytest.raises(m.DefinitionConflictError, match="duplicate"):
        m.DefinitionRegistry(definitions=(item, item))
    with pytest.raises(m.ModelInvariantError, match="distinct meanings"):
        m.ContextConflict(
            context_id="root",
            exposed_name=name("same"),
            meaning_keys=(item.meaning_key, item.meaning_key),
            provenance=provenance(),
        )
    candidate_contract = m.RelationshipContract(
        meaning_key=item.meaning_key,
        kind=m.DefinitionKind.VALUE,
        receiver=None,
        inputs=(),
        result=None,
    )
    with pytest.raises(m.ModelInvariantError, match="requires provenance"):
        m.RelationshipCandidate(
            exposed_name=name("item"),
            meaning_key=item.meaning_key,
            contract=candidate_contract,
            provenance=(),
        )
    with pytest.raises(m.ModelInvariantError, match="meanings must agree"):
        m.RelationshipCandidate(
            exposed_name=name("item"),
            meaning_key=meaning("other"),
            contract=candidate_contract,
            provenance=provenance(),
        )
    with pytest.raises(m.ModelInvariantError, match="must not be empty"):
        m.RelationshipCandidate(
            exposed_name=name("item"),
            meaning_key=item.meaning_key,
            contract=candidate_contract,
            provenance=provenance(),
            realization_ids=("",),
        )
    with pytest.raises(m.ModelInvariantError, match="duplicate names"):
        m._new_coherent_context(
            identifier="root",
            relationships=(
                m.RelationshipCandidate(
                    exposed_name=name("item"),
                    meaning_key=item.meaning_key,
                    contract=candidate_contract,
                    provenance=provenance(),
                ),
                m.RelationshipCandidate(
                    exposed_name=name("item"),
                    meaning_key=item.meaning_key,
                    contract=candidate_contract,
                    provenance=provenance("other"),
                ),
            ),
        )


def test_result_and_relationship_contract_invariants() -> None:
    duplicate_case = m.ResultCase(
        code=name("same"),
        description="same",
        kind=m.ResultKind.VALUE,
        value_kind=m.ValueKind.INTEGER,
    )
    with pytest.raises(m.ModelInvariantError, match="unique"):
        m.ResultObligation(
            meaning_key=meaning("duplicates"),
            cases=(duplicate_case, duplicate_case),
        )
    with pytest.raises(m.ModelInvariantError, match="receiver and result"):
        m.RelationshipContract(
            meaning_key=meaning("incomplete"),
            kind=m.DefinitionKind.ACTION,
            receiver=None,
            inputs=(),
            result=None,
        )
    with pytest.raises(m.ModelInvariantError, match="operation relationship"):
        m.OperationContract(relationship=action_contract().relationship)
    with pytest.raises(m.ModelInvariantError, match="action relationship"):
        m.ActionContract(
            relationship=operation_contract().relationship,
            system=meaning("external-system"),
        )
    wrong_system = m.RelationshipContract(
        meaning_key=meaning("wrong-system-action"),
        kind=m.DefinitionKind.ACTION,
        receiver=input_obligation("receiver", m.ValueKind.OBJECT),
        inputs=(),
        result=result_obligation("succeeded", m.ResultKind.ACTION_SUCCESS),
        effects=(
            m.EffectObligation(
                meaning_key=meaning("effect"),
                label=name("changed"),
                system=meaning("one-system"),
                effect=meaning("change"),
            ),
        ),
    )
    with pytest.raises(m.ModelInvariantError, match="declared system"):
        m.ActionContract(relationship=wrong_system, system=meaning("another-system"))


def test_realization_and_contract_check_invariants() -> None:
    operation = operation_contract()
    action = action_contract()
    with pytest.raises(m.ModelInvariantError, match="operation contract"):
        m.OperationImplementation(
            identifier="wrong-kind",
            operation=action.meaning_key,
            contract=action.relationship,
            evaluator_id="evaluate",
            estimator_id="estimate",
            classifier_id="classify",
            applicability_rule_id="applicable",
        )
    with pytest.raises(m.ModelInvariantError, match="meanings"):
        m.ActionRealization(
            identifier="wrong-meaning",
            action=meaning("other"),
            contract=action.relationship,
            executor_id="execute",
            observer_id="observe",
            estimator_id="estimate",
            classifier_id="classify",
            applicability_rule_id="applicable",
        )
    with pytest.raises(m.ModelInvariantError, match="action contract"):
        m.ActionRealization(
            identifier="wrong-kind",
            action=operation.meaning_key,
            contract=operation.relationship,
            executor_id="execute",
            observer_id="observe",
            estimator_id="estimate",
            classifier_id="classify",
            applicability_rule_id="applicable",
        )

    structural = m.RelationshipContract(
        meaning_key=meaning("field"),
        kind=m.DefinitionKind.VALUE,
        receiver=None,
        inputs=(),
        result=None,
        result_context_id="field-context",
    )
    realization = m.RelationshipRealization(
        identifier="field.v1",
        meaning_key=structural.meaning_key,
        contract=structural,
        materializer_id="materialize.field",
        applicability_rule_id="applicable.field",
    )
    assert realization.contract is structural
    with pytest.raises(m.ModelInvariantError, match="meanings"):
        m.RelationshipRealization(
            identifier="field.bad",
            meaning_key=meaning("other"),
            contract=structural,
            materializer_id="materialize.field",
            applicability_rule_id="applicable.field",
        )
    with pytest.raises(m.ModelInvariantError, match="structural or contextual"):
        m.RelationshipRealization(
            identifier="operation.bad",
            meaning_key=operation.meaning_key,
            contract=operation.relationship,
            materializer_id="materialize.operation",
            applicability_rule_id="applicable.operation",
        )
    with pytest.raises(m.ModelInvariantError, match="valid contract"):
        m.ContractCheck(valid=True, reasons=("unexpected",))
    with pytest.raises(m.ModelInvariantError, match="requires a reason"):
        m.ContractCheck(valid=False)


def test_resource_and_judgment_invariants() -> None:
    dependency = meaning("requests")
    other = meaning("other-resource")
    estimate = m.ResourceEstimate(
        realization_id="action.v1",
        dependency=dependency,
        amount=1,
        unit="requests",
        estimator_id="estimate",
    )
    observation = m.ResourceObservation(
        realization_id="action.v1",
        dependency=dependency,
        amount=1,
        unit="requests",
        observer_id="observe",
    )
    assert observation.amount == estimate.amount
    with pytest.raises(m.ModelInvariantError, match="only an unknown"):
        m.ObligationJudgment(
            obligation=meaning("condition"),
            rule_id="rule",
            evidence=(),
            conclusion=m.ObligationConclusion.SATISFIED,
            applicable_policy="policy",
            unknown_facts=("unexpected",),
        )
    with pytest.raises(m.ModelInvariantError, match="non-negative"):
        m.ResourceEstimate(
            realization_id="action.v1",
            dependency=dependency,
            amount=-1,
            unit="requests",
            estimator_id="estimate",
        )
    with pytest.raises(m.ModelInvariantError, match="non-negative"):
        m.ResourceObservation(
            realization_id="action.v1",
            dependency=dependency,
            amount=-1,
            unit="requests",
            observer_id="observe",
        )
    with pytest.raises(m.ModelInvariantError, match="non-negative"):
        m.ResourceLimit(
            dependency=dependency,
            amount=-1,
            unit="requests",
            policy_id="policy",
        )
    with pytest.raises(m.ModelInvariantError, match="estimate dependencies"):
        m.ResourceJudgment(
            dependency=other,
            estimate=estimate,
            limit=None,
            conclusion=m.ObligationConclusion.SATISFIED,
            reason="wrong",
        )
    with pytest.raises(m.ModelInvariantError, match="limit dependencies"):
        m.ResourceJudgment(
            dependency=dependency,
            estimate=estimate,
            limit=m.ResourceLimit(
                dependency=other,
                amount=2,
                unit="other",
                policy_id="policy",
            ),
            conclusion=m.ObligationConclusion.SATISFIED,
            reason="wrong",
        )
    with pytest.raises(m.ModelInvariantError, match="estimate or observation"):
        m.ResourceAccountingDiscrepancy(
            dependency=dependency,
            estimate=None,
            observation=None,
            reason="missing",
        )
    with pytest.raises(m.ModelInvariantError, match="estimate uses another"):
        m.ResourceAccountingDiscrepancy(
            dependency=other,
            estimate=estimate,
            observation=None,
            reason="wrong",
        )
    with pytest.raises(m.ModelInvariantError, match="observation uses another"):
        m.ResourceAccountingDiscrepancy(
            dependency=other,
            estimate=None,
            observation=observation,
            reason="wrong",
        )


def test_eligibility_selection_and_policy_invariants() -> None:
    with pytest.raises(m.ModelInvariantError, match="applicable realization"):
        m.RealizationEligibility(
            realization_id="eligible",
            applicable=True,
            obligation_judgments=(),
            resource_judgments=(),
            reasons=("should be absent",),
        )
    with pytest.raises(m.ModelInvariantError, match="requires rejection"):
        m.RealizationEligibility(
            realization_id="ineligible",
            applicable=False,
            obligation_judgments=(),
            resource_judgments=(),
        )
    with pytest.raises(m.ModelInvariantError, match="requires reasons"):
        m.RealizationRejection(realization_id="bad", reasons=())

    rejected_a = m.RealizationRejection(realization_id="a", reasons=("no",))
    rejected_b = m.RealizationRejection(realization_id="b", reasons=("no",))
    rejected_c = m.RealizationRejection(realization_id="c", reasons=("no",))
    base = {
        "meaning_key": meaning("choose"),
        "selected_realization_id": "a",
        "rejected": (),
        "selection_rule_id": "rule",
        "applicable_policy": "policy",
    }
    with pytest.raises(m.ModelInvariantError, match="must be eligible"):
        m.RealizationSelection(eligible_realization_ids=("b",), **base)  # type: ignore[arg-type]
    with pytest.raises(m.ModelInvariantError, match="unique and sorted"):
        m.RealizationSelection(
            eligible_realization_ids=("b", "a"),
            **base,  # type: ignore[arg-type]
        )
    with pytest.raises(m.ModelInvariantError, match="also be rejected"):
        m.RealizationSelection(
            eligible_realization_ids=("a",),
            rejected=(rejected_a,),
            **{key: value for key, value in base.items() if key != "rejected"},  # type: ignore[arg-type]
        )
    with pytest.raises(m.ModelInvariantError, match="only once"):
        m.RealizationSelection(
            eligible_realization_ids=("a",),
            rejected=(rejected_b, rejected_b),
            **{key: value for key, value in base.items() if key != "rejected"},  # type: ignore[arg-type]
        )
    with pytest.raises(m.ModelInvariantError, match="must be sorted"):
        m.RealizationSelection(
            eligible_realization_ids=("a",),
            rejected=(rejected_c, rejected_b),
            **{key: value for key, value in base.items() if key != "rejected"},  # type: ignore[arg-type]
        )
    with pytest.raises(m.ModelInvariantError, match="unique and sorted"):
        m.NoApplicableRealization(
            meaning_key=meaning("none"),
            rejected=(rejected_b, rejected_a),
        )
    with pytest.raises(m.ModelInvariantError, match="unique and sorted"):
        m.UnresolvedRealizationSelection(
            meaning_key=meaning("choose"),
            eligible_realization_ids=("b", "a"),
            reason="no preference",
        )
    with pytest.raises(m.ModelInvariantError, match="cannot be empty"):
        m.RealizationPreference(
            meaning_key=meaning("choose"),
            ordered_realization_ids=(),
            rule_id="rule",
        )
    with pytest.raises(m.ModelInvariantError, match="must be unique"):
        m.RealizationPreference(
            meaning_key=meaning("choose"),
            ordered_realization_ids=("a", "a"),
            rule_id="rule",
        )

    limit = m.ResourceLimit(
        dependency=meaning("requests"),
        amount=1,
        unit="requests",
        policy_id="policy",
    )
    with pytest.raises(m.ModelInvariantError, match="one limit"):
        m.SystemPolicy(
            identifier="policy",
            authority_rule_id="authority",
            resource_limits=(limit, limit),
        )
    preference = m.RealizationPreference(
        meaning_key=meaning("choose"),
        ordered_realization_ids=("a",),
        rule_id="rule",
    )
    with pytest.raises(m.ModelInvariantError, match="one preference"):
        m.SystemPolicy(
            identifier="policy",
            authority_rule_id="authority",
            preferences=(preference, preference),
        )


def test_resolution_evidence_and_typed_record_invariants() -> None:
    root = root_resolution()
    with pytest.raises(m.ModelInvariantError, match="binding provenance"):
        m.ResolutionAnchor(
            root_name=name("root"),
            context_id="root-context",
            definition=root.definition,
            binding_provenance=(),
        )
    contract = operation_contract()
    with pytest.raises(m.ModelInvariantError, match="requires provenance"):
        m.ResolutionStep(
            context_id="integer",
            exposed_name=name("calculate"),
            meaning_key=contract.meaning_key,
            contract=contract.relationship,
            realization_ids=(),
            provenance=(),
        )
    with pytest.raises(m.ModelInvariantError, match="meanings must agree"):
        m.ResolutionStep(
            context_id="integer",
            exposed_name=name("calculate"),
            meaning_key=meaning("other"),
            contract=contract.relationship,
            realization_ids=(),
            provenance=provenance(),
        )
    with pytest.raises(m.ModelInvariantError, match="value definition"):
        m.ResolvedValue(
            value=m.IntegerValue(value=1),
            definition=definition("context", m.DefinitionKind.CONTEXT),
            trace=root.trace,
        )
    with pytest.raises(m.ModelInvariantError, match="requires a path"):
        m.ResolvedLocation(path=(), root=root, definition=root.definition, trace=root.trace)
    with pytest.raises(m.ModelInvariantError, match="identify a value"):
        m.ResolvedLocation(
            path=(name("root"),),
            root=root,
            definition=definition("context", m.DefinitionKind.CONTEXT),
            trace=root.trace,
        )
    with pytest.raises(m.ModelInvariantError, match="explicit unbound evidence"):
        m.ResolvedLocation(path=(name("root"),), root=None, definition=None, trace=root.trace)

    operation = planned_operation().resolved
    with pytest.raises(m.ModelInvariantError, match="operation definition"):
        m.ResolvedOperation(
            root=root,
            definition=root.definition,
            contract=operation.contract,
            realization_ids=(),
            trace=operation.trace,
        )
    other_operation = operation_contract("other-operation")
    with pytest.raises(m.ModelInvariantError, match="identities"):
        m.ResolvedOperation(
            root=root,
            definition=operation.definition,
            contract=other_operation,
            realization_ids=(),
            trace=operation.trace,
        )
    action = planned_action().resolved
    with pytest.raises(m.ModelInvariantError, match="action definition"):
        m.ResolvedAction(
            root=root,
            definition=root.definition,
            contract=action.contract,
            realization_ids=(),
            trace=action.trace,
        )
    with pytest.raises(m.ModelInvariantError, match="identities"):
        m.ResolvedAction(
            root=root,
            definition=definition("other-action", m.DefinitionKind.ACTION),
            contract=action.contract,
            realization_ids=(),
            trace=action.trace,
        )
    with pytest.raises(m.ModelInvariantError, match="context definition"):
        m.ResolvedContext(
            context=m._new_coherent_context(identifier="x", relationships=()),
            definition=root.definition,
            trace=root.trace,
        )


def test_resolved_input_and_planned_working_invariants() -> None:
    root = root_resolution()
    with pytest.raises(m.ModelInvariantError, match="resolve the input value"):
        m.ResolvedInput(value=m.IntegerValue(value=2), named_resolution=root)
    with pytest.raises(m.ModelInvariantError, match="requires source text"):
        m.ResolvedInput(value=m.IntegerValue(value=2), literal_span=span())
    with pytest.raises(m.ModelInvariantError, match="cannot contain literal text"):
        m.ResolvedInput(
            value=root.value,
            named_resolution=root,
            literal_text="10",
        )
    operation = planned_operation()
    action = planned_action()
    with pytest.raises(m.ModelInvariantError, match="receiver path step"):
        m.PlannedOperation(
            resolved=operation.resolved,
            path_steps=(
                m.PlannedPathStep(
                    step=operation.resolved.trace.steps[0],
                    selection=operation.selection,
                    materialized=root,
                ),
            ),
            receiver=root,
            selection=operation.selection,
        )
    with pytest.raises(m.ModelInvariantError, match="selection meanings"):
        m.PlannedOperation(
            resolved=operation.resolved,
            path_steps=(),
            receiver=root,
            selection=selection("other", "op.v1"),
        )
    with pytest.raises(m.ModelInvariantError, match="receiver path step"):
        m.PlannedAction(
            resolved=action.resolved,
            path_steps=(
                m.PlannedPathStep(
                    step=action.resolved.trace.steps[0],
                    selection=action.selection,
                    materialized=root,
                ),
            ),
            receiver=root,
            selection=action.selection,
        )
    with pytest.raises(m.ModelInvariantError, match="selection meanings"):
        m.PlannedAction(
            resolved=action.resolved,
            path_steps=(),
            receiver=root,
            selection=selection("other", "action.v1"),
        )
    unbound = m.ResolvedLocation(
        path=(name("new"),),
        root=None,
        definition=None,
        trace=m.ResolutionTrace(
            anchor=m.UnboundLocationAnchor(root_name=name("new"), source_span=span())
        ),
    )
    with pytest.raises(m.ModelInvariantError, match="cannot have a current"):
        m.PlannedLocation(
            resolved=unbound,
            path_steps=(),
            current=m.TextValue(value="unexpected"),
        )
    bound = m.ResolvedLocation(
        path=(name("root"),),
        root=root,
        definition=root.definition,
        trace=root.trace,
    )
    with pytest.raises(m.ModelInvariantError, match="requires its current"):
        m.PlannedLocation(resolved=bound, path_steps=(), current=None)


def test_invocation_derivation_and_proposal_invariants() -> None:
    operation = planned_operation()
    cost = m.CostExplanation(
        implementation_id="wrong",
        dependencies=operation.resolved.contract.dependencies,
        summary="wrong realization",
    )
    with pytest.raises(m.ModelInvariantError, match="contract judgments"):
        m.OperationInvocation(
            operation=operation,
            inputs=(),
            contract_judgments=(),
            resource_estimates=(),
            cost_evidence=cost,
        )
    with pytest.raises(m.ModelInvariantError, match="requires an estimate"):
        m.OperationInvocation(
            operation=operation,
            inputs=(),
            contract_judgments=(satisfied_judgment(),),
            resource_estimates=(),
            cost_evidence=cost,
        )
    estimate = m.ResourceEstimate(
        realization_id="op.v1",
        dependency=operation.resolved.contract.relationship.resources[0].meaning_key,
        amount=1,
        unit="steps",
        estimator_id="estimate",
    )
    with pytest.raises(m.ModelInvariantError, match="selected realization"):
        m.OperationInvocation(
            operation=operation,
            inputs=(),
            contract_judgments=(satisfied_judgment(),),
            resource_estimates=(estimate,),
            cost_evidence=cost,
        )
    valid_cost = dataclasses.replace(cost, implementation_id="op.v1")
    with pytest.raises(m.ModelInvariantError, match="operation estimates"):
        m.OperationInvocation(
            operation=operation,
            inputs=(),
            contract_judgments=(satisfied_judgment(),),
            resource_estimates=(dataclasses.replace(estimate, realization_id="op.other"),),
            cost_evidence=valid_cost,
        )
    invocation = m.OperationInvocation(
        operation=operation,
        inputs=(),
        contract_judgments=(satisfied_judgment(),),
        resource_estimates=(estimate,),
        cost_evidence=valid_cost,
    )
    with pytest.raises(m.ModelInvariantError, match="value result case"):
        m.ValueDerivation(
            value=m.IntegerValue(value=1),
            result_case=m.ResultCase(
                code=name("absent"),
                description="absent",
                kind=m.ResultKind.ABSENCE,
            ),
            invocation=invocation,
        )
    derivation = m.ValueDerivation(
        value=m.IntegerValue(value=1),
        result_case=operation.resolved.contract.results[0],
        invocation=invocation,
    )
    with pytest.raises(m.ModelInvariantError, match="justify"):
        m.ValueProduced(value=m.IntegerValue(value=2), derivation=derivation)

    action_proposal = proposal()
    with pytest.raises(m.ModelInvariantError, match="obligation judgments"):
        dataclasses.replace(action_proposal, obligation_judgments=())
    with pytest.raises(m.ModelInvariantError, match="requires an estimate"):
        dataclasses.replace(action_proposal, resource_estimates=())
    with pytest.raises(m.ModelInvariantError, match="effects must come"):
        dataclasses.replace(action_proposal, expected_effects=())
    with pytest.raises(m.ModelInvariantError, match="selected realization"):
        dataclasses.replace(
            action_proposal,
            resource_estimates=(
                dataclasses.replace(action_proposal.resource_estimates[0], realization_id="other"),
            ),
        )


def successful_action_report() -> m.ActionReport:
    action_proposal = proposal()
    value = m.ObjectValue(type_name=name("Reported"))
    outcome = m.ActionSucceeded(proposal_id=action_proposal.identifier, reported_value=value)
    occurrence = m.ReportedOccurrence(
        host_type="fixture.Reported",
        stable_representation='{"type":"Reported"}',
        serialization_status=m.SerializationStatus.SERIALIZED,
        realization_id="action.v1",
        proposal_id=action_proposal.identifier,
    )
    execution = m.ExecutionRecord(
        proposal_id=action_proposal.identifier,
        realization_id="action.v1",
        reported_outcome=outcome,
        reported_occurrence=occurrence,
    )
    effect = action_proposal.expected_effects[0]
    observation = m.ObservationEstablished(
        system_changes=(
            m.SystemChange(
                system=effect.system,
                effect=effect.effect,
                description="declared change",
                before_revision=0,
                after_revision=1,
            ),
        ),
        resource_observations=(),
        observer_id="observe",
    )
    return m.ActionReport(
        proposal=action_proposal,
        appraisal=m.Admitted(
            proposal_id=action_proposal.identifier,
            reason="admitted",
        ),
        execution=execution,
        observation=observation,
        functional_outcome=outcome,
        conformance_judgments=(satisfied_judgment("result"),),
        resource_judgments=(),
        commitment=m.CommitmentNotApplicable(reason="standalone action"),
    )


def test_action_change_observation_and_trust_invariants() -> None:
    with pytest.raises(m.ModelInvariantError, match="authority evidence"):
        m.ActingContext(identifier="actor", authority=frozenset({""}))
    with pytest.raises(m.ModelInvariantError, match="missing authority"):
        m.Denied(proposal_id="proposal", reason="denied", missing_authority=frozenset())
    with pytest.raises(m.ModelInvariantError, match="failed condition"):
        m.Refused(proposal_id="proposal", reason="refused", failed_conditions=())
    with pytest.raises(m.ModelInvariantError, match="requires a path"):
        m.LocalChange(path=(), before=None, after=m.TextValue(value="new"))
    value = m.TextValue(value="same")
    with pytest.raises(m.ModelInvariantError, match="different values"):
        m.LocalChange(path=(name("value"),), before=value, after=value)

    system = meaning("system")
    effect = meaning("effect")
    with pytest.raises(m.ModelInvariantError, match="non-negative"):
        m.SystemChange(
            system=system,
            effect=effect,
            description="bad",
            before_revision=-1,
            after_revision=0,
        )
    with pytest.raises(m.ModelInvariantError, match="different revisions"):
        m.SystemChange(
            system=system,
            effect=effect,
            description="bad",
            before_revision=0,
            after_revision=0,
        )
    with pytest.raises(m.ModelInvariantError, match="unavailable serialization"):
        m.ReportedOccurrence(
            host_type="object",
            stable_representation="unexpected",
            serialization_status=m.SerializationStatus.UNAVAILABLE,
            realization_id="action.v1",
            proposal_id="proposal",
        )
    occurrence = m.ReportedOccurrence(
        host_type="object",
        stable_representation="{}",
        serialization_status=m.SerializationStatus.SERIALIZED,
        realization_id="action.v1",
        proposal_id="proposal",
    )
    with pytest.raises(m.ModelInvariantError, match="outcome proposal"):
        m.ExecutionRecord(
            proposal_id="proposal",
            realization_id="action.v1",
            reported_outcome=m.OperationalFailure(proposal_id="other", reason="failed"),
            reported_occurrence=occurrence,
        )
    with pytest.raises(m.ModelInvariantError, match="occurrence proposal"):
        m.ExecutionRecord(
            proposal_id="other",
            realization_id="action.v1",
            reported_outcome=None,
            reported_occurrence=occurrence,
        )
    with pytest.raises(m.ModelInvariantError, match="occurrence realization"):
        m.ExecutionRecord(
            proposal_id="proposal",
            realization_id="other.v1",
            reported_outcome=None,
            reported_occurrence=occurrence,
        )
    with pytest.raises(m.ModelInvariantError, match="requires contradictions"):
        m.ObservationContradictory(
            system_changes=(),
            resource_observations=(),
            observer_id="observe",
            contradictions=(),
        )
    contradictory = m.ObservationContradictory(
        system_changes=(),
        resource_observations=(),
        observer_id="observe",
        contradictions=("accounts disagree",),
    )
    assert contradictory.contradictions
    condition = m.WorldTrustCondition(
        affected_system=system,
        realization_id="action.v1",
        basis="observation unavailable",
    )
    assert condition.unresolved
    with pytest.raises(m.ModelInvariantError, match="different statuses"):
        m.WorldTrustChange(
            affected_system=system,
            realization_id="action.v1",
            previous_status=m.RealizationTrustStatus.AVAILABLE,
            current_status=m.RealizationTrustStatus.AVAILABLE,
            basis="no change",
        )


def test_preparation_commitment_and_action_report_invariants() -> None:
    root = root_resolution()
    bound = m.PlannedLocation(
        resolved=m.ResolvedLocation(
            path=(name("root"),),
            root=root,
            definition=root.definition,
            trace=root.trace,
        ),
        path_steps=(),
        current=root.value,
    )
    with pytest.raises(m.ModelInvariantError, match="non-negative"):
        m.PreparedReplacement(
            target=bound,
            expected_value_kind=m.ValueKind.INTEGER,
            expected_value_definition=None,
            accepted_result_obligation=meaning("result"),
            replacement_rule_id="replace",
            local_revision_basis=-1,
        )
    with pytest.raises(m.ModelInvariantError, match="expected value"):
        m.PreparedReplacement(
            target=bound,
            expected_value_kind=None,
            expected_value_definition=None,
            accepted_result_obligation=meaning("result"),
            replacement_rule_id="replace",
            local_revision_basis=0,
        )
    with pytest.raises(m.ModelInvariantError, match="cannot install"):
        m.PreparedReplacement(
            target=bound,
            expected_value_kind=m.ValueKind.INTEGER,
            expected_value_definition=None,
            accepted_result_obligation=meaning("result"),
            replacement_rule_id="replace",
            local_revision_basis=0,
            binding_definition=definition("extra"),
            binding_context_id="extra",
            binding_provenance=provenance(),
        )
    change = m.LocalChange(
        path=(name("root"),),
        before=m.IntegerValue(value=1),
        after=m.IntegerValue(value=2),
    )
    with pytest.raises(m.ModelInvariantError, match="advances"):
        m.CommitmentCommitted(change=change, before_revision=0, after_revision=2)
    with pytest.raises(m.ModelInvariantError, match="path and revision"):
        m.CommitmentAlreadySatisfied(path=(), revision=0)
    prepared = m.PreparedReplacement(
        target=bound,
        expected_value_kind=m.ValueKind.INTEGER,
        expected_value_definition=None,
        accepted_result_obligation=meaning("result"),
        replacement_rule_id="replace",
        local_revision_basis=0,
    )
    with pytest.raises(m.ModelInvariantError, match="non-negative"):
        m.CommitmentInvalidated(prepared=prepared, current_revision=-1, reason="invalid")
    with pytest.raises(m.ModelInvariantError, match="exactly one"):
        m.ReplacementBasis()
    with pytest.raises(m.ModelInvariantError, match="exactly one"):
        m.ReplacementBasis(
            derivation=planned_value_derivation(),
            action_report=successful_action_report(),
        )

    report = successful_action_report()
    with pytest.raises(m.ModelInvariantError, match="one proposal"):
        dataclasses.replace(
            report,
            appraisal=m.Admitted(proposal_id="other", reason="admitted"),
        )
    denied = m.Denied(
        proposal_id=report.proposal.identifier,
        reason="denied",
        missing_authority=frozenset({"perform"}),
    )
    with pytest.raises(m.ModelInvariantError, match="cannot carry"):
        dataclasses.replace(
            report,
            appraisal=denied,
            execution=None,
            observation=None,
            functional_outcome=None,
            commitment=m.CommitmentWithheld(reason="wrong"),
        )
    with pytest.raises(m.ModelInvariantError, match="conformance evidence"):
        dataclasses.replace(report, conformance_judgments=())
    with pytest.raises(m.ModelInvariantError, match="one proposal"):
        dataclasses.replace(
            report,
            execution=m.ExecutionRecord(
                proposal_id="other",
                realization_id="action.v1",
                reported_outcome=None,
                reported_occurrence=None,
            ),
        )
    with pytest.raises(m.ModelInvariantError, match="functional outcome"):
        dataclasses.replace(
            report,
            functional_outcome=m.OutcomeUncertain(proposal_id="other", reason="unknown"),
        )


def planned_value_derivation() -> m.ValueDerivation:
    operation = planned_operation()
    estimate = m.ResourceEstimate(
        realization_id="op.v1",
        dependency=operation.resolved.contract.relationship.resources[0].meaning_key,
        amount=1,
        unit="steps",
        estimator_id="estimate",
    )
    invocation = m.OperationInvocation(
        operation=operation,
        inputs=(),
        contract_judgments=(satisfied_judgment(),),
        resource_estimates=(estimate,),
        cost_evidence=m.CostExplanation(
            implementation_id="op.v1",
            dependencies=operation.resolved.contract.dependencies,
            summary="one step",
        ),
    )
    return m.ValueDerivation(
        value=m.IntegerValue(value=1),
        result_case=operation.resolved.contract.results[0],
        invocation=invocation,
    )
