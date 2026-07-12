from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import cast

import pytest

from grimoire.context import finalize_context
from grimoire.model import (
    ActionContract,
    ActionRealization,
    Binding,
    CoherentContext,
    CollectionValue,
    ContextDraft,
    DefinitionKind,
    DefinitionRegistry,
    Dependency,
    GuaranteeObligation,
    InputObligation,
    JudgmentEvidence,
    MeaningKey,
    Name,
    NoApplicableRealization,
    ObjectValue,
    ObligationConclusion,
    ObligationJudgment,
    OperationContract,
    OperationImplementation,
    PlannedAction,
    PlannedLocation,
    PlannedOperation,
    Provenance,
    RealizationPreference,
    RealizationSelection,
    RelationshipContract,
    RelationshipOrigin,
    ResolutionAnchor,
    ResolutionStep,
    ResolutionTrace,
    ResolvedAction,
    ResolvedContext,
    ResolvedInput,
    ResolvedLocation,
    ResolvedOperation,
    ResolvedValue,
    ResourceEstimate,
    ResourceLimit,
    ResourceObligation,
    ResultCase,
    ResultKind,
    ResultObligation,
    SemanticDefinition,
    SourcePosition,
    SourceSpan,
    SystemPolicy,
    TextValue,
    UnboundLocationAnchor,
    UnresolvedRealizationSelection,
    ValueKind,
    create_meaning_key,
)
from grimoire.planning import (
    ApplicabilityHandler,
    PlanningError,
    PlanningResult,
    PlanningWorld,
    Realization,
    ResourceEstimator,
    plan_action,
    plan_location,
    plan_operation,
    plan_realization,
)
from grimoire.world import ContextRealization, StructuralRealization


def _key(name: str) -> MeaningKey:
    return create_meaning_key(namespace="planning-test", name=name)


def _definition(name: str, kind: DefinitionKind) -> SemanticDefinition:
    return SemanticDefinition(
        meaning_key=_key(name),
        kind=kind,
        description=f"planning definition for {name}",
    )


def _input(name: str, kind: ValueKind) -> InputObligation:
    return InputObligation(
        meaning_key=_key(f"{name}-input"),
        label=Name(text=name.replace("-", "_")),
        accepted_kinds=frozenset({kind}),
    )


def _result(name: str, kind: ValueKind) -> ResultObligation:
    return ResultObligation(
        meaning_key=_key(f"{name}-result"),
        cases=(
            ResultCase(
                code=Name(text="value"),
                description="produced value",
                kind=ResultKind.VALUE,
                value_kind=kind,
            ),
        ),
    )


def _provenance() -> tuple[Provenance, ...]:
    return (
        Provenance(
            origin=RelationshipOrigin.STRUCTURE,
            contributor="planning-test",
        ),
    )


def _span() -> SourceSpan:
    return SourceSpan(
        source_id="<planning-test>",
        start=SourcePosition(offset=0, line=1, column=1),
        end=SourcePosition(offset=1, line=1, column=2),
    )


@dataclass(slots=True)
class FakeWorld:
    registry: DefinitionRegistry
    system_policy: SystemPolicy
    structural: dict[str, StructuralRealization]
    contextual: dict[str, ContextRealization]
    operations: dict[str, OperationImplementation]
    actions: dict[str, ActionRealization]
    contexts: dict[str, CoherentContext]
    applicability: dict[str, ApplicabilityHandler]
    estimators: dict[str, ResourceEstimator]
    system_state: object = field(default_factory=dict)

    def structural_realization(self, identifier: str) -> StructuralRealization | None:
        return self.structural.get(identifier)

    def context_realization(self, identifier: str) -> ContextRealization | None:
        return self.contextual.get(identifier)

    def operation_realization(self, identifier: str) -> OperationImplementation | None:
        return self.operations.get(identifier)

    def action_realization(self, identifier: str) -> ActionRealization | None:
        return self.actions.get(identifier)

    def applicability_handler(self, identifier: str) -> ApplicabilityHandler | None:
        return self.applicability.get(identifier)

    def estimator(self, identifier: str) -> ResourceEstimator | None:
        return self.estimators.get(identifier)

    def context(self, identifier: str) -> CoherentContext | None:
        return self.contexts.get(identifier)


@dataclass(frozen=True, slots=True)
class Setup:
    world: FakeWorld
    root: ResolvedValue
    collection: ResolvedValue
    argument: ResolvedInput
    operation: ResolvedOperation
    action: ResolvedAction
    location: ResolvedLocation
    operation_contract: RelationshipContract
    slot_contract: RelationshipContract
    dependency: MeaningKey


def _setup() -> Setup:
    root_definition = _definition("root", DefinitionKind.VALUE)
    slot_definition = _definition("slot", DefinitionKind.VALUE)
    operation_definition = _definition("operation", DefinitionKind.OPERATION)
    action_definition = _definition("action", DefinitionKind.ACTION)
    system = _key("system")
    dependency = _key("comparisons")

    slot_contract = RelationshipContract(
        meaning_key=slot_definition.meaning_key,
        kind=DefinitionKind.VALUE,
        receiver=_input("object", ValueKind.OBJECT),
        inputs=(),
        result=None,
        result_context_id="collection-context",
    )
    operation_contract = RelationshipContract(
        meaning_key=operation_definition.meaning_key,
        kind=DefinitionKind.OPERATION,
        receiver=_input("collection", ValueKind.COLLECTION),
        inputs=(_input("candidate", ValueKind.TEXT),),
        result=_result("logic", ValueKind.LOGIC),
        resources=(
            ResourceObligation(
                meaning_key=dependency,
                dependency=Dependency(
                    name=Name(text="comparisons"),
                    description="comparison count",
                    unit="comparisons",
                    bounded=True,
                ),
            ),
        ),
    )
    action_relationship = RelationshipContract(
        meaning_key=action_definition.meaning_key,
        kind=DefinitionKind.ACTION,
        receiver=_input("object-action", ValueKind.OBJECT),
        inputs=(_input("text-action", ValueKind.TEXT),),
        result=_result("action-value", ValueKind.TEXT),
    )

    registry = DefinitionRegistry.empty()
    for definition in (root_definition, slot_definition, operation_definition, action_definition):
        registry = registry.register(definition)

    empty_context = finalize_context(ContextDraft(identifier="collection-context"), registry)
    assert isinstance(empty_context, CoherentContext)

    anchor = ResolutionAnchor(
        root_name=Name(text="unit"),
        context_id="root-context",
        definition=root_definition,
        binding_provenance=_provenance(),
    )
    root_value = ResolvedValue(
        value=ObjectValue(
            type_name=Name(text="Unit"),
            fields=(
                Binding(
                    name=Name(text="slot"),
                    value=CollectionValue(items=(TextValue(value="glyph"),)),
                ),
            ),
        ),
        definition=root_definition,
        trace=ResolutionTrace(anchor=anchor),
    )
    collection_trace = ResolutionTrace(
        anchor=anchor,
        steps=(
            ResolutionStep(
                context_id="root-context",
                exposed_name=Name(text="slot"),
                meaning_key=slot_definition.meaning_key,
                contract=slot_contract,
                realization_ids=("slot-v1",),
                provenance=_provenance(),
            ),
        ),
    )
    collection = ResolvedValue(
        value=CollectionValue(items=(TextValue(value="glyph"),)),
        definition=slot_definition,
        trace=collection_trace,
    )
    operation_trace = ResolutionTrace(
        anchor=anchor,
        steps=(
            *collection_trace.steps,
            ResolutionStep(
                context_id="collection-context",
                exposed_name=Name(text="includes"),
                meaning_key=operation_definition.meaning_key,
                contract=operation_contract,
                realization_ids=("operation-z", "operation-a"),
                provenance=_provenance(),
            ),
        ),
    )
    operation = ResolvedOperation(
        root=root_value,
        definition=operation_definition,
        contract=OperationContract(relationship=operation_contract),
        realization_ids=("operation-z", "operation-a"),
        trace=operation_trace,
    )
    action_trace = ResolutionTrace(
        anchor=anchor,
        steps=(
            ResolutionStep(
                context_id="root-context",
                exposed_name=Name(text="act"),
                meaning_key=action_definition.meaning_key,
                contract=action_relationship,
                realization_ids=("action-v1",),
                provenance=_provenance(),
            ),
        ),
    )
    action = ResolvedAction(
        root=root_value,
        definition=action_definition,
        contract=ActionContract(relationship=action_relationship, system=system),
        realization_ids=("action-v1",),
        trace=action_trace,
    )
    argument = ResolvedInput(
        value=TextValue(value="glyph"),
        literal_span=_span(),
        literal_text="glyph",
    )

    def applicable(
        realization: Realization,
        receiver: ResolvedValue | object,
        inputs: tuple[ResolvedInput, ...],
        state: object,
        requirements: tuple[str, ...],
    ) -> tuple[ObligationJudgment, ...]:
        del receiver, inputs, state
        return (
            ObligationJudgment(
                obligation=_key(f"{realization.identifier}-applicable"),
                rule_id=realization.applicability_rule_id,
                evidence=(
                    JudgmentEvidence(
                        label="requirements",
                        value=",".join(requirements) or "none",
                    ),
                ),
                conclusion=ObligationConclusion.SATISFIED,
                applicable_policy="policy-v1",
            ),
        )

    def empty_estimator(
        realization: Realization,
        receiver: object,
        inputs: tuple[ResolvedInput, ...],
        state: object,
    ) -> tuple[ResourceEstimate, ...]:
        del realization, receiver, inputs, state
        return ()

    def operation_estimator(
        realization: Realization,
        receiver: object,
        inputs: tuple[ResolvedInput, ...],
        state: object,
    ) -> tuple[ResourceEstimate, ...]:
        del receiver, inputs, state
        return (
            ResourceEstimate(
                realization_id=realization.identifier,
                dependency=dependency,
                amount=2,
                unit="comparisons",
                estimator_id=realization.estimator_id,
            ),
        )

    slot_realization = StructuralRealization(
        identifier="slot-v1",
        meaning_key=slot_definition.meaning_key,
        contract=slot_contract,
        field=Name(text="slot"),
        next_context_id="collection-context",
        applicability_rule_id="applicable",
        estimator_id="empty",
    )
    operations = {
        identifier: OperationImplementation(
            identifier=identifier,
            operation=operation_definition.meaning_key,
            contract=operation_contract,
            evaluator_id=f"evaluate-{identifier}",
            estimator_id="operation-estimate",
            classifier_id=f"classify-{identifier}",
            applicability_rule_id="applicable",
        )
        for identifier in ("operation-a", "operation-z")
    }
    action_realization = ActionRealization(
        identifier="action-v1",
        action=action_definition.meaning_key,
        contract=action_relationship,
        executor_id="execute-action",
        observer_id="observe-action",
        estimator_id="empty",
        classifier_id="classify-action",
        applicability_rule_id="applicable",
    )
    policy = SystemPolicy(
        identifier="policy-v1",
        authority_rule_id="authority-v1",
        resource_limits=(
            ResourceLimit(
                dependency=dependency,
                amount=10,
                unit="comparisons",
                policy_id="policy-v1",
            ),
        ),
    )
    world = FakeWorld(
        registry=registry,
        system_policy=policy,
        structural={"slot-v1": slot_realization},
        contextual={},
        operations=operations,
        actions={"action-v1": action_realization},
        contexts={"collection-context": empty_context},
        applicability={"applicable": cast(ApplicabilityHandler, applicable)},
        estimators={
            "empty": cast(ResourceEstimator, empty_estimator),
            "operation-estimate": cast(ResourceEstimator, operation_estimator),
        },
    )
    location = ResolvedLocation(
        path=(Name(text="unit"), Name(text="slot")),
        root=root_value,
        definition=slot_definition,
        trace=collection_trace,
    )
    return Setup(
        world=world,
        root=root_value,
        collection=collection,
        argument=argument,
        operation=operation,
        action=action,
        location=location,
        operation_contract=operation_contract,
        slot_contract=slot_contract,
        dependency=dependency,
    )


def _planning_world(world: FakeWorld) -> PlanningWorld:
    return cast(PlanningWorld, world)


def test_multiple_eligible_realizations_never_use_contribution_order() -> None:
    setup = _setup()
    world = _planning_world(setup.world)
    forward = plan_realization(
        contract=setup.operation_contract,
        realization_ids=("operation-z", "operation-a"),
        receiver=setup.collection,
        inputs=(setup.argument,),
        world=world,
    )
    reverse = plan_realization(
        contract=setup.operation_contract,
        realization_ids=("operation-a", "operation-z"),
        receiver=setup.collection,
        inputs=(setup.argument,),
        world=world,
    )
    assert forward == reverse
    assert isinstance(forward.decision, UnresolvedRealizationSelection)
    assert forward.decision.eligible_realization_ids == ("operation-a", "operation-z")


def test_policy_preference_records_selected_and_all_eligible_alternatives() -> None:
    setup = _setup()
    preference = RealizationPreference(
        meaning_key=setup.operation_contract.meaning_key,
        ordered_realization_ids=("operation-z", "operation-a"),
        rule_id="prefer-z",
    )
    setup.world.system_policy = replace(setup.world.system_policy, preferences=(preference,))
    planned = plan_realization(
        contract=setup.operation_contract,
        realization_ids=("operation-a", "operation-z"),
        receiver=setup.collection,
        inputs=(setup.argument,),
        world=_planning_world(setup.world),
        caller_requirements=("low-latency",),
    )
    assert isinstance(planned.decision, RealizationSelection)
    assert planned.decision.selected_realization_id == "operation-z"
    assert planned.decision.eligible_realization_ids == ("operation-a", "operation-z")
    assert planned.decision.selection_rule_id == "prefer-z"
    assert planned.decision.caller_requirements == ("low-latency",)


def test_selected_evidence_excludes_rejected_candidate_evidence() -> None:
    setup = _setup()
    guarantee_key = _key("selected-audited")
    guarantee = GuaranteeObligation(
        meaning_key=_key("selected-audited-obligation"),
        label=Name(text="audited"),
        guarantee=guarantee_key,
    )
    contract = replace(setup.operation_contract, guarantees=(guarantee,))
    for identifier in ("operation-a", "operation-z"):
        setup.world.operations[identifier] = replace(
            setup.world.operations[identifier],
            contract=contract,
            guarantees=frozenset({guarantee_key}),
        )
    setup.world.operations["operation-b"] = replace(
        setup.world.operations["operation-a"],
        identifier="operation-b",
        evaluator_id="evaluate-operation-b",
        estimator_id="bad-operation-estimate",
        classifier_id="classify-operation-b",
        guarantees=frozenset(),
    )

    def bad_estimate(
        realization: Realization,
        receiver: object,
        inputs: tuple[ResolvedInput, ...],
        state: object,
    ) -> tuple[ResourceEstimate, ...]:
        del realization, receiver, inputs, state
        return (
            ResourceEstimate(
                realization_id="another-realization",
                dependency=setup.dependency,
                amount=99,
                unit="comparisons",
                estimator_id="bad-operation-estimate",
            ),
        )

    setup.world.estimators["bad-operation-estimate"] = cast(ResourceEstimator, bad_estimate)
    setup.world.system_policy = replace(
        setup.world.system_policy,
        preferences=(
            RealizationPreference(
                meaning_key=contract.meaning_key,
                ordered_realization_ids=("operation-z", "operation-a"),
                rule_id="prefer-z-with-audited-fallback",
            ),
        ),
    )

    planned = plan_realization(
        contract=contract,
        realization_ids=("operation-b", "operation-a", "operation-z"),
        receiver=setup.collection,
        inputs=(setup.argument,),
        world=_planning_world(setup.world),
    )

    assert isinstance(planned.decision, RealizationSelection)
    assert planned.decision.selected_realization_id == "operation-z"
    rejected = {item.realization_id: item.reasons for item in planned.decision.rejected}
    assert any("contract guarantee" in reason for reason in rejected["operation-b"])
    assert any("another realization" in reason for reason in rejected["operation-b"])

    all_guarantee_realizations = {
        evidence.value
        for judgment in planned.obligation_judgments
        if judgment.obligation == guarantee.meaning_key
        for evidence in judgment.evidence
        if evidence.label == "realization"
    }
    selected_guarantee_realizations = {
        evidence.value
        for judgment in planned.selected_obligation_judgments
        if judgment.obligation == guarantee.meaning_key
        for evidence in judgment.evidence
        if evidence.label == "realization"
    }
    assert all_guarantee_realizations == {
        "operation-a",
        "operation-b",
        "operation-z",
    }
    assert selected_guarantee_realizations == {"operation-z"}
    assert {item.realization_id for item in planned.resource_estimates} == {
        "another-realization",
        "operation-a",
        "operation-z",
    }
    assert {item.realization_id for item in planned.selected_resource_estimates} == {"operation-z"}
    assert {item.estimate.realization_id for item in planned.selected_resource_judgments} == {
        "operation-z"
    }
    assert len(planned.obligation_judgments) > len(planned.selected_obligation_judgments)
    assert len(planned.resource_judgments) > len(planned.selected_resource_judgments)


def test_sole_eligible_selection_still_records_rejected_alternative() -> None:
    setup = _setup()
    setup.world.system_policy = replace(
        setup.world.system_policy,
        disabled_realizations=frozenset({"operation-z"}),
    )
    planned = plan_realization(
        contract=setup.operation_contract,
        realization_ids=("operation-z", "operation-a"),
        receiver=setup.collection,
        inputs=(setup.argument,),
        world=_planning_world(setup.world),
    )
    assert isinstance(planned.decision, RealizationSelection)
    assert planned.decision.selected_realization_id == "operation-a"
    assert planned.decision.selection_rule_id == "grimoire.selection.sole-eligible"
    assert planned.decision.rejected[0].realization_id == "operation-z"
    assert "disabled" in planned.decision.rejected[0].reasons[0]


def test_zero_references_is_explicit_no_applicable_realization() -> None:
    setup = _setup()
    planned = plan_realization(
        contract=setup.operation_contract,
        realization_ids=(),
        receiver=setup.collection,
        inputs=(setup.argument,),
        world=_planning_world(setup.world),
    )
    assert planned.decision == NoApplicableRealization(
        meaning_key=setup.operation_contract.meaning_key,
        rejected=(),
    )


def test_resource_limit_is_retained_for_appraisal_without_rejecting_realization() -> None:
    setup = _setup()
    setup.world.system_policy = replace(
        setup.world.system_policy,
        resource_limits=(
            ResourceLimit(
                dependency=setup.dependency,
                amount=1,
                unit="comparisons",
                policy_id="policy-v1",
            ),
        ),
    )
    planned = plan_realization(
        contract=setup.operation_contract,
        realization_ids=("operation-a",),
        receiver=setup.collection,
        inputs=(setup.argument,),
        world=_planning_world(setup.world),
    )
    assert isinstance(planned.decision, RealizationSelection)
    assert planned.resource_judgments[0].conclusion is ObligationConclusion.UNSATISFIED
    assert "exceeds limit" in planned.resource_judgments[0].reason


def test_unknown_applicability_and_missing_guarantee_reject() -> None:
    setup = _setup()
    guarantee = _key("audited")
    setup.world.system_policy = replace(
        setup.world.system_policy,
        required_guarantees=frozenset({guarantee}),
    )

    def unknown(
        realization: Realization,
        receiver: object,
        inputs: tuple[ResolvedInput, ...],
        state: object,
        requirements: tuple[str, ...],
    ) -> tuple[ObligationJudgment, ...]:
        del receiver, inputs, state, requirements
        return (
            ObligationJudgment(
                obligation=_key("unknown"),
                rule_id=realization.applicability_rule_id,
                evidence=(JudgmentEvidence(label="fact", value="missing"),),
                conclusion=ObligationConclusion.UNKNOWN,
                applicable_policy="policy-v1",
                unknown_facts=("current capacity",),
            ),
        )

    setup.world.applicability["applicable"] = cast(ApplicabilityHandler, unknown)
    planned = plan_realization(
        contract=setup.operation_contract,
        realization_ids=("operation-a",),
        receiver=setup.collection,
        inputs=(setup.argument,),
        world=_planning_world(setup.world),
    )
    assert isinstance(planned.decision, NoApplicableRealization)
    reasons = planned.decision.rejected[0].reasons
    assert any("lacks required guarantees" in reason for reason in reasons)
    assert any("was unknown" in reason for reason in reasons)


def test_contract_guarantees_are_discharged_independently_of_policy() -> None:
    setup = _setup()
    guarantee_key = _key("contract-audited")
    obligation = GuaranteeObligation(
        meaning_key=_key("contract-audited-obligation"),
        label=Name(text="audited"),
        guarantee=guarantee_key,
    )
    contract = replace(setup.operation_contract, guarantees=(obligation,))
    original = setup.world.operations["operation-a"]
    setup.world.operations["operation-a"] = replace(original, contract=contract)

    missing = plan_realization(
        contract=contract,
        realization_ids=("operation-a",),
        receiver=setup.collection,
        inputs=(setup.argument,),
        world=_planning_world(setup.world),
    )
    assert isinstance(missing.decision, NoApplicableRealization)
    judgment = next(
        item for item in missing.obligation_judgments if item.obligation == obligation.meaning_key
    )
    assert judgment.conclusion is ObligationConclusion.UNSATISFIED
    assert {item.label for item in judgment.evidence} == {"guarantee", "realization"}
    assert any(
        "does not discharge contract guarantee" in reason
        for reason in missing.decision.rejected[0].reasons
    )
    assert missing.selected_obligation_judgments == ()
    assert missing.selected_resource_estimates == ()
    assert missing.selected_resource_judgments == ()
    assert setup.world.system_policy.required_guarantees == frozenset()

    setup.world.operations["operation-a"] = replace(
        original,
        contract=contract,
        guarantees=frozenset({guarantee_key}),
    )
    satisfied = plan_realization(
        contract=contract,
        realization_ids=("operation-a",),
        receiver=setup.collection,
        inputs=(setup.argument,),
        world=_planning_world(setup.world),
    )
    assert isinstance(satisfied.decision, RealizationSelection)
    judgment = next(
        item for item in satisfied.obligation_judgments if item.obligation == obligation.meaning_key
    )
    assert judgment.conclusion is ObligationConclusion.SATISFIED


def test_contract_guarantees_apply_to_action_structural_and_context_realizations() -> None:
    setup = _setup()
    guarantee_key = _key("portable")
    obligation = GuaranteeObligation(
        meaning_key=_key("portable-obligation"),
        label=Name(text="portable"),
        guarantee=guarantee_key,
    )

    action_contract = replace(setup.action.contract.relationship, guarantees=(obligation,))
    setup.world.actions["action-v1"] = replace(
        setup.world.actions["action-v1"],
        contract=action_contract,
    )
    action = plan_realization(
        contract=action_contract,
        realization_ids=("action-v1",),
        receiver=setup.root,
        inputs=(setup.argument,),
        world=_planning_world(setup.world),
    )
    assert isinstance(action.decision, NoApplicableRealization)
    assert any(
        item.obligation == obligation.meaning_key
        and item.conclusion is ObligationConclusion.UNSATISFIED
        for item in action.obligation_judgments
    )

    structural_contract = replace(setup.slot_contract, guarantees=(obligation,))
    setup.world.structural["slot-v1"] = replace(
        setup.world.structural["slot-v1"],
        contract=structural_contract,
        guarantees=frozenset({guarantee_key}),
    )
    structural = plan_realization(
        contract=structural_contract,
        realization_ids=("slot-v1",),
        receiver=setup.root,
        inputs=(),
        world=_planning_world(setup.world),
    )
    assert isinstance(structural.decision, RealizationSelection)
    assert any(
        item.obligation == obligation.meaning_key
        and item.conclusion is ObligationConclusion.SATISFIED
        for item in structural.obligation_judgments
    )

    context_definition = _definition("linked-context", DefinitionKind.CONTEXT)
    context_contract = RelationshipContract(
        meaning_key=context_definition.meaning_key,
        kind=DefinitionKind.CONTEXT,
        receiver=None,
        inputs=(),
        result=None,
        guarantees=(obligation,),
        result_context_id="collection-context",
    )
    setup.world.contextual["context-v1"] = ContextRealization(
        identifier="context-v1",
        meaning_key=context_definition.meaning_key,
        contract=context_contract,
        context_id="collection-context",
        applicability_rule_id="applicable",
        estimator_id="empty",
        guarantees=frozenset({guarantee_key}),
    )
    contextual = plan_realization(
        contract=context_contract,
        realization_ids=("context-v1",),
        receiver=setup.root,
        inputs=(),
        world=_planning_world(setup.world),
    )
    assert isinstance(contextual.decision, RealizationSelection)
    assert any(
        item.obligation == obligation.meaning_key
        and item.conclusion is ObligationConclusion.SATISFIED
        for item in contextual.obligation_judgments
    )


def test_operation_plan_materializes_path_then_selects_terminal() -> None:
    setup = _setup()
    setup.world.operations.pop("operation-z")
    planned = plan_operation(
        setup.operation,
        (setup.argument,),
        _planning_world(setup.world),
    )
    assert planned.failure is None
    assert isinstance(planned.artifact, PlannedOperation)
    assert planned.artifact.receiver.value == setup.collection.value
    assert tuple(
        item.selection.selected_realization_id for item in planned.artifact.path_steps
    ) == ("slot-v1",)
    assert planned.artifact.selection.selected_realization_id == "operation-a"
    assert tuple(item.selected_realization_id for item in planned.selections) == (
        "slot-v1",
        "operation-a",
    )


def test_selected_resource_evidence_accumulates_across_structural_and_context_plans() -> None:
    setup = _setup()
    path_dependency = _key("path-lookups")
    path_resource = ResourceObligation(
        meaning_key=path_dependency,
        dependency=Dependency(
            name=Name(text="path_lookups"),
            description="structural or context lookups",
            unit="lookups",
            bounded=True,
        ),
    )
    path_contract = replace(setup.slot_contract, resources=(path_resource,))
    setup.world.structural["slot-v1"] = replace(
        setup.world.structural["slot-v1"],
        contract=path_contract,
        estimator_id="path-estimate",
    )

    def path_estimate(
        realization: Realization,
        receiver: object,
        inputs: tuple[ResolvedInput, ...],
        state: object,
    ) -> tuple[ResourceEstimate, ...]:
        del receiver, inputs, state
        return (
            ResourceEstimate(
                realization_id=realization.identifier,
                dependency=path_dependency,
                amount=1,
                unit="lookups",
                estimator_id=realization.estimator_id,
            ),
        )

    setup.world.estimators["path-estimate"] = cast(ResourceEstimator, path_estimate)
    setup.world.system_policy = replace(
        setup.world.system_policy,
        resource_limits=(
            *setup.world.system_policy.resource_limits,
            ResourceLimit(
                dependency=path_dependency,
                amount=4,
                unit="lookups",
                policy_id="policy-v1",
            ),
        ),
    )
    setup.world.operations.pop("operation-z")
    path_step = replace(setup.operation.trace.steps[0], contract=path_contract)
    operation = replace(
        setup.operation,
        trace=ResolutionTrace(
            anchor=setup.operation.trace.anchor,
            steps=(path_step, setup.operation.trace.steps[-1]),
        ),
    )

    planned = plan_operation(
        operation,
        (setup.argument,),
        _planning_world(setup.world),
    )
    assert isinstance(planned.artifact, PlannedOperation)
    assert tuple(item.realization_id for item in planned.selected_resource_estimates) == (
        "slot-v1",
        "operation-a",
    )
    assert tuple(item.estimate.realization_id for item in planned.selected_resource_judgments) == (
        "slot-v1",
        "operation-a",
    )
    assert planned.selected_resource_estimates == planned.resource_estimates
    assert planned.selected_resource_judgments == planned.resource_judgments

    context_definition = _definition("resource-context", DefinitionKind.CONTEXT)
    context_contract = RelationshipContract(
        meaning_key=context_definition.meaning_key,
        kind=DefinitionKind.CONTEXT,
        receiver=None,
        inputs=(),
        result=None,
        resources=(path_resource,),
        result_context_id="collection-context",
    )
    setup.world.contextual["context-resource-v1"] = ContextRealization(
        identifier="context-resource-v1",
        meaning_key=context_definition.meaning_key,
        contract=context_contract,
        context_id="collection-context",
        applicability_rule_id="applicable",
        estimator_id="path-estimate",
    )
    contextual = plan_realization(
        contract=context_contract,
        realization_ids=("context-resource-v1",),
        receiver=setup.root,
        inputs=(),
        world=_planning_world(setup.world),
    )
    assert isinstance(contextual.decision, RealizationSelection)
    assert tuple(item.realization_id for item in contextual.selected_resource_estimates) == (
        "context-resource-v1",
    )
    assert tuple(
        item.estimate.realization_id for item in contextual.selected_resource_judgments
    ) == ("context-resource-v1",)


def test_action_and_location_planning_use_same_selection_laws() -> None:
    setup = _setup()
    action = plan_action(
        setup.action,
        (setup.argument,),
        _planning_world(setup.world),
    )
    location = plan_location(setup.location, _planning_world(setup.world))
    assert isinstance(action.artifact, PlannedAction)
    assert action.artifact.selection.selected_realization_id == "action-v1"
    assert isinstance(location.artifact, PlannedLocation)
    assert location.artifact.current == setup.collection.value


def test_unbound_location_requires_no_realization_or_current_value() -> None:
    setup = _setup()
    span = _span()
    resolved = ResolvedLocation(
        path=(Name(text="created"),),
        root=None,
        definition=None,
        trace=ResolutionTrace(
            anchor=UnboundLocationAnchor(
                root_name=Name(text="created"),
                source_span=span,
            )
        ),
    )
    planned = plan_location(resolved, _planning_world(setup.world))
    assert isinstance(planned.artifact, PlannedLocation)
    assert planned.artifact.current is None
    assert planned.selections == ()


def test_materialization_rejects_absent_structural_field() -> None:
    setup = _setup()
    setup.world.structural["slot-v1"] = replace(
        setup.world.structural["slot-v1"],
        field=Name(text="absent"),
    )
    setup.world.operations.pop("operation-z")
    with pytest.raises(PlanningError, match="absent field"):
        plan_operation(
            setup.operation,
            (setup.argument,),
            _planning_world(setup.world),
        )


def test_context_realization_uses_same_explicit_selection_rule() -> None:
    setup = _setup()
    context_definition = _definition("section", DefinitionKind.CONTEXT)
    setup.world.registry = setup.world.registry.register(context_definition)
    contract = RelationshipContract(
        meaning_key=context_definition.meaning_key,
        kind=DefinitionKind.CONTEXT,
        receiver=None,
        inputs=(),
        result=None,
        result_context_id="collection-context",
    )
    setup.world.contextual["context-v1"] = ContextRealization(
        identifier="context-v1",
        meaning_key=context_definition.meaning_key,
        contract=contract,
        context_id="collection-context",
        applicability_rule_id="applicable",
        estimator_id="empty",
    )
    planned = plan_realization(
        contract=contract,
        realization_ids=("context-v1",),
        receiver=setup.root,
        inputs=(),
        world=_planning_world(setup.world),
    )
    assert isinstance(planned.decision, RealizationSelection)
    assert planned.decision.selected_realization_id == "context-v1"


def test_malformed_candidate_evidence_is_rejected_without_selection() -> None:
    setup = _setup()
    candidate = setup.world.operations["operation-a"]
    object.__setattr__(candidate, "operation", _key("another-operation"))
    object.__setattr__(
        candidate,
        "contract",
        replace(setup.operation_contract, result_context_id="other-context"),
    )
    object.__setattr__(candidate, "applicability_rule_id", "missing-applicability")
    object.__setattr__(candidate, "estimator_id", "missing-estimator")
    planned = plan_realization(
        contract=setup.operation_contract,
        realization_ids=("unavailable", "operation-a"),
        receiver=setup.root,
        inputs=(setup.argument,),
        world=_planning_world(setup.world),
    )
    assert isinstance(planned.decision, NoApplicableRealization)
    by_id = {item.realization_id: item.reasons for item in planned.decision.rejected}
    assert by_id["unavailable"] == ("referenced realization is unavailable",)
    assert any("another semantic meaning" in reason for reason in by_id["operation-a"])
    assert any("shared relationship contract" in reason for reason in by_id["operation-a"])
    assert any("receiver requires" in reason for reason in by_id["operation-a"])
    assert any("applicability rule" in reason for reason in by_id["operation-a"])
    assert any("resource estimator" in reason for reason in by_id["operation-a"])


@pytest.mark.parametrize("mutable_kind", ["applicability", "estimator"])
def test_mutable_rule_results_are_rejected(mutable_kind: str) -> None:
    setup = _setup()
    if mutable_kind == "applicability":
        setup.world.applicability["applicable"] = cast(ApplicabilityHandler, lambda *args: [])
    else:
        setup.world.estimators["operation-estimate"] = cast(
            ResourceEstimator,
            lambda *args: [],
        )
    planned = plan_realization(
        contract=setup.operation_contract,
        realization_ids=("operation-a",),
        receiver=setup.collection,
        inputs=(setup.argument,),
        world=_planning_world(setup.world),
    )
    assert isinstance(planned.decision, NoApplicableRealization)
    assert any("mutable result" in reason for reason in planned.decision.rejected[0].reasons)


def test_empty_or_wrong_policy_applicability_evidence_rejects() -> None:
    setup = _setup()
    setup.world.applicability["applicable"] = cast(ApplicabilityHandler, lambda *args: ())
    empty = plan_realization(
        contract=setup.operation_contract,
        realization_ids=("operation-a",),
        receiver=setup.collection,
        inputs=(setup.argument,),
        world=_planning_world(setup.world),
    )
    assert isinstance(empty.decision, NoApplicableRealization)
    assert "no judgment evidence" in empty.decision.rejected[0].reasons[0]

    def wrong_policy(*args: object) -> tuple[ObligationJudgment, ...]:
        return (
            ObligationJudgment(
                obligation=_key("applicable"),
                rule_id="applicable",
                evidence=(JudgmentEvidence(label="fact", value="known"),),
                conclusion=ObligationConclusion.SATISFIED,
                applicable_policy="another-policy",
            ),
        )

    setup.world.applicability["applicable"] = cast(ApplicabilityHandler, wrong_policy)
    wrong = plan_realization(
        contract=setup.operation_contract,
        realization_ids=("operation-a",),
        receiver=setup.collection,
        inputs=(setup.argument,),
        world=_planning_world(setup.world),
    )
    assert isinstance(wrong.decision, NoApplicableRealization)
    assert any("another policy" in reason for reason in wrong.decision.rejected[0].reasons)


def test_resource_estimate_identity_dependency_and_units_are_checked() -> None:
    setup = _setup()
    other_dependency = _key("undeclared")

    def malformed(
        realization: Realization,
        receiver: object,
        inputs: tuple[ResolvedInput, ...],
        state: object,
    ) -> tuple[ResourceEstimate, ...]:
        del receiver, inputs, state
        return (
            ResourceEstimate(
                realization_id="another-realization",
                dependency=setup.dependency,
                amount=1,
                unit="seconds",
                estimator_id="another-estimator",
            ),
            ResourceEstimate(
                realization_id=realization.identifier,
                dependency=setup.dependency,
                amount=1,
                unit="seconds",
                estimator_id=realization.estimator_id,
            ),
            ResourceEstimate(
                realization_id=realization.identifier,
                dependency=other_dependency,
                amount=1,
                unit="items",
                estimator_id=realization.estimator_id,
            ),
        )

    setup.world.estimators["operation-estimate"] = cast(ResourceEstimator, malformed)
    planned = plan_realization(
        contract=setup.operation_contract,
        realization_ids=("operation-a",),
        receiver=setup.collection,
        inputs=(setup.argument,),
        world=_planning_world(setup.world),
    )
    assert isinstance(planned.decision, NoApplicableRealization)
    reasons = planned.decision.rejected[0].reasons
    assert any("another realization" in reason for reason in reasons)
    assert any("another estimator" in reason for reason in reasons)
    assert any("undeclared resource" in reason for reason in reasons)
    assert any("duplicate resource" in reason for reason in reasons)
    assert any("differs from declared" in reason for reason in reasons)


def test_missing_resource_estimate_and_no_limit_are_distinct() -> None:
    setup = _setup()
    setup.world.estimators["operation-estimate"] = cast(ResourceEstimator, lambda *args: ())
    missing = plan_realization(
        contract=setup.operation_contract,
        realization_ids=("operation-a",),
        receiver=setup.collection,
        inputs=(setup.argument,),
        world=_planning_world(setup.world),
    )
    assert isinstance(missing.decision, NoApplicableRealization)
    assert any(
        "missing resource estimate" in reason for reason in missing.decision.rejected[0].reasons
    )

    setup = _setup()
    setup.world.system_policy = replace(setup.world.system_policy, resource_limits=())
    unlimited = plan_realization(
        contract=setup.operation_contract,
        realization_ids=("operation-a",),
        receiver=setup.collection,
        inputs=(setup.argument,),
        world=_planning_world(setup.world),
    )
    assert isinstance(unlimited.decision, RealizationSelection)
    assert unlimited.resource_judgments[0].reason == "policy sets no limit"


def test_path_selection_failure_is_retained_for_every_plan_family() -> None:
    setup = _setup()
    action_with_path = replace(
        setup.action,
        trace=ResolutionTrace(
            anchor=setup.action.trace.anchor,
            steps=(setup.location.trace.steps[0], setup.action.trace.steps[-1]),
        ),
    )
    setup.world.structural.clear()
    operation = plan_operation(
        setup.operation,
        (setup.argument,),
        _planning_world(setup.world),
    )
    action = plan_action(
        action_with_path,
        (setup.argument,),
        _planning_world(setup.world),
    )
    location = plan_location(setup.location, _planning_world(setup.world))
    assert isinstance(operation.failure, NoApplicableRealization)
    assert isinstance(action.failure, NoApplicableRealization)
    assert isinstance(location.failure, NoApplicableRealization)
    assert operation.artifact is None
    assert action.artifact is None
    assert location.artifact is None


def test_terminal_selection_failures_are_retained_for_behaviors() -> None:
    setup = _setup()
    setup.world.operations.clear()
    setup.world.actions.clear()
    operation = plan_operation(
        setup.operation,
        (setup.argument,),
        _planning_world(setup.world),
    )
    action = plan_action(
        setup.action,
        (setup.argument,),
        _planning_world(setup.world),
    )
    assert isinstance(operation.failure, NoApplicableRealization)
    assert isinstance(action.failure, NoApplicableRealization)


def test_planning_result_requires_exactly_one_artifact_or_failure() -> None:
    with pytest.raises(ValueError, match="exactly one"):
        PlanningResult[PlannedOperation](
            artifact=None,
            failure=None,
            selections=(),
            obligation_judgments=(),
            resource_estimates=(),
            resource_judgments=(),
        )


def test_receiver_context_and_definition_requirements_are_distinct() -> None:
    setup = _setup()
    context_receiver = ResolvedContext(
        context=setup.world.contexts["collection-context"],
        definition=None,
        trace=setup.root.trace,
    )
    rejected = plan_realization(
        contract=setup.operation_contract,
        realization_ids=("operation-a",),
        receiver=context_receiver,
        inputs=(setup.argument,),
        world=_planning_world(setup.world),
    )
    assert isinstance(rejected.decision, NoApplicableRealization)
    assert any(
        "requires a value receiver" in reason for reason in rejected.decision.rejected[0].reasons
    )

    definition_receiver = InputObligation(
        meaning_key=_key("definition-receiver"),
        label=Name(text="collection"),
        accepted_kinds=frozenset(),
        accepted_definitions=frozenset({setup.collection.definition.meaning_key}),
    )
    contract = replace(setup.operation_contract, receiver=definition_receiver)
    realization = setup.world.operations["operation-a"]
    object.__setattr__(realization, "contract", contract)
    accepted = plan_realization(
        contract=contract,
        realization_ids=("operation-a",),
        receiver=setup.collection,
        inputs=(setup.argument,),
        world=_planning_world(setup.world),
    )
    assert isinstance(accepted.decision, RealizationSelection)


def test_resource_limit_unit_mismatch_is_explicit() -> None:
    setup = _setup()
    setup.world.system_policy = replace(
        setup.world.system_policy,
        resource_limits=(
            ResourceLimit(
                dependency=setup.dependency,
                amount=10,
                unit="seconds",
                policy_id="policy-v1",
            ),
        ),
    )
    planned = plan_realization(
        contract=setup.operation_contract,
        realization_ids=("operation-a",),
        receiver=setup.collection,
        inputs=(setup.argument,),
        world=_planning_world(setup.world),
    )
    assert isinstance(planned.decision, NoApplicableRealization)
    assert any("limit unit" in reason for reason in planned.decision.rejected[0].reasons)


def test_path_materialization_detects_lost_definition_and_realization() -> None:
    setup = _setup()
    assert setup.location.definition is not None
    slot_key = setup.location.definition.meaning_key
    setup.world.registry = DefinitionRegistry(
        definitions=tuple(
            item for item in setup.world.registry.definitions if item.meaning_key != slot_key
        )
    )
    with pytest.raises(PlanningError, match="no registered definition"):
        plan_location(setup.location, _planning_world(setup.world))

    setup = _setup()
    original = setup.world.applicability["applicable"]

    def disappear(
        realization: Realization,
        receiver: ResolvedValue | ResolvedContext,
        inputs: tuple[ResolvedInput, ...],
        state: object,
        requirements: tuple[str, ...],
    ) -> tuple[ObligationJudgment, ...]:
        result = original(realization, receiver, inputs, state, requirements)
        setup.world.structural.clear()
        return result

    setup.world.applicability["applicable"] = cast(ApplicabilityHandler, disappear)
    with pytest.raises(PlanningError, match="disappeared"):
        plan_location(setup.location, _planning_world(setup.world))


def test_structural_materialization_requires_object_and_shared_context() -> None:
    setup = _setup()
    text_root = ResolvedValue(
        value=TextValue(value="not-object"),
        definition=setup.root.definition,
        trace=setup.root.trace,
    )
    object.__setattr__(setup.slot_contract, "receiver", _input("text", ValueKind.TEXT))
    invalid_location = replace(setup.location, root=text_root)
    with pytest.raises(PlanningError, match="object value receiver"):
        plan_location(invalid_location, _planning_world(setup.world))

    setup = _setup()
    object.__setattr__(setup.world.structural["slot-v1"], "next_context_id", "other")
    with pytest.raises(PlanningError, match="disagrees with the shared result context"):
        plan_location(setup.location, _planning_world(setup.world))


def test_context_materialization_cannot_masquerade_as_behavior_or_location_value() -> None:
    setup = _setup()
    context_definition = _definition("narrowed", DefinitionKind.CONTEXT)
    setup.world.registry = setup.world.registry.register(context_definition)
    context_contract = RelationshipContract(
        meaning_key=context_definition.meaning_key,
        kind=DefinitionKind.CONTEXT,
        receiver=None,
        inputs=(),
        result=None,
        result_context_id="collection-context",
    )
    setup.world.contextual["context-v1"] = ContextRealization(
        identifier="context-v1",
        meaning_key=context_definition.meaning_key,
        contract=context_contract,
        context_id="collection-context",
        applicability_rule_id="applicable",
        estimator_id="empty",
    )
    context_step = ResolutionStep(
        context_id="root-context",
        exposed_name=Name(text="narrowed"),
        meaning_key=context_definition.meaning_key,
        contract=context_contract,
        realization_ids=("context-v1",),
        provenance=_provenance(),
    )
    context_anchor = ResolutionAnchor(
        root_name=Name(text="scope"),
        context_id="collection-context",
        definition=context_definition,
        binding_provenance=_provenance(),
    )
    context_root = ResolvedContext(
        context=setup.world.contexts["collection-context"],
        definition=context_definition,
        trace=ResolutionTrace(anchor=context_anchor),
    )
    operation = replace(
        setup.operation,
        root=context_root,
        trace=ResolutionTrace(
            anchor=context_anchor,
            steps=(context_step, setup.operation.trace.steps[-1]),
        ),
    )
    action = replace(
        setup.action,
        root=context_root,
        trace=ResolutionTrace(
            anchor=context_anchor,
            steps=(context_step, setup.action.trace.steps[-1]),
        ),
    )
    location = replace(
        setup.location,
        trace=ResolutionTrace(anchor=setup.root.trace.anchor, steps=(context_step,)),
    )
    with pytest.raises(PlanningError, match="operation receiver"):
        plan_operation(operation, (setup.argument,), _planning_world(setup.world))
    with pytest.raises(PlanningError, match="action receiver"):
        plan_action(action, (setup.argument,), _planning_world(setup.world))
    with pytest.raises(PlanningError, match="location did not materialize"):
        plan_location(location, _planning_world(setup.world))


def test_behavior_relationship_cannot_masquerade_as_a_path_step() -> None:
    setup = _setup()
    malformed = replace(
        setup.operation,
        trace=ResolutionTrace(
            anchor=setup.operation.trace.anchor,
            steps=(setup.action.trace.steps[0], setup.operation.trace.steps[-1]),
        ),
    )
    with pytest.raises(PlanningError, match="only structural and context"):
        plan_operation(
            malformed,
            (setup.argument,),
            _planning_world(setup.world),
        )


def test_context_realization_disagreement_or_missing_context_is_malformed_world() -> None:
    setup = _setup()
    context_definition = _definition("section_two", DefinitionKind.CONTEXT)
    setup.world.registry = setup.world.registry.register(context_definition)
    contract = RelationshipContract(
        meaning_key=context_definition.meaning_key,
        kind=DefinitionKind.CONTEXT,
        receiver=None,
        inputs=(),
        result=None,
        result_context_id="collection-context",
    )
    realization = ContextRealization(
        identifier="context-v1",
        meaning_key=context_definition.meaning_key,
        contract=contract,
        context_id="collection-context",
        applicability_rule_id="applicable",
        estimator_id="empty",
    )
    setup.world.contextual[realization.identifier] = realization
    step = ResolutionStep(
        context_id="root-context",
        exposed_name=Name(text="section_two"),
        meaning_key=context_definition.meaning_key,
        contract=contract,
        realization_ids=(realization.identifier,),
        provenance=_provenance(),
    )
    location = replace(
        setup.location,
        trace=ResolutionTrace(anchor=setup.root.trace.anchor, steps=(step,)),
    )
    object.__setattr__(realization, "context_id", "another")
    with pytest.raises(PlanningError, match="disagrees with the shared result context"):
        plan_location(location, _planning_world(setup.world))

    object.__setattr__(realization, "context_id", "collection-context")
    setup.world.contexts.clear()
    with pytest.raises(PlanningError, match="unavailable context"):
        plan_location(location, _planning_world(setup.world))
