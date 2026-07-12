"""Canonical semantic world built only through the public world constructor."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import cast

from grimoire.fixtures.messenger import (
    AuditEntry,
    Delivery,
    MessengerBoundaryResult,
    MessengerResultKind,
    MessengerState,
    receipt_value,
)
from grimoire.fixtures.options import CanonicalFault, CanonicalFixtureOptions
from grimoire.model import (
    Absent,
    ActingContext,
    ActionContract,
    ActionProposal,
    ActionRealization,
    ActionSucceeded,
    AuthorityObligation,
    Binding,
    CollectionValue,
    ConditionObligation,
    ContextDraft,
    DefinitionKind,
    Dependency,
    EffectObligation,
    ExecutionOutcome,
    InputObligation,
    IntegerValue,
    Invalid,
    JudgmentEvidence,
    LogicValue,
    MapValue,
    MeaningKey,
    Name,
    ObjectValue,
    ObligationConclusion,
    ObligationJudgment,
    ObservationEstablished,
    OperationalFailure,
    OperationContract,
    OperationImplementation,
    PartialCompletion,
    Provenance,
    RelationshipCandidate,
    RelationshipContract,
    RelationshipOrigin,
    ResolvedContext,
    ResolvedInput,
    ResolvedValue,
    ResourceEstimate,
    ResourceLimit,
    ResourceObligation,
    ResourceObservation,
    ResultCase,
    ResultKind,
    ResultObligation,
    SemanticDefinition,
    SystemChange,
    SystemPolicy,
    TextValue,
    Value,
    ValueKind,
    ValueProduced,
    create_meaning_key,
)
from grimoire.runtime import ResultClassification
from grimoire.world import (
    ActionExecutor,
    ActionObserver,
    HostActionExecution,
    HostActionObservation,
    Realization,
    ResultClassifier,
    RuntimeWorld,
    StructuralRealization,
    WorldBuilder,
)

_FIXTURE_ID = "canonical_messenger"
_ORIGIN = Provenance(
    origin=RelationshipOrigin.COMPOSITION,
    contributor="fixtures/canonical_world",
    detail="ordinary fixture contribution",
)


def _name(text: str) -> Name:
    return Name(text=text)


def _key(name: str) -> MeaningKey:
    return create_meaning_key(namespace="canonical", name=name)


def _definition(
    name: str,
    kind: DefinitionKind,
    description: str,
    *signature: str,
) -> SemanticDefinition:
    return SemanticDefinition(
        meaning_key=_key(name),
        kind=kind,
        description=description,
        signature=tuple(signature),
    )


def _input(
    name: str, *kinds: ValueKind, definitions: tuple[MeaningKey, ...] = ()
) -> InputObligation:
    return InputObligation(
        meaning_key=_key(f"obligation.input.{name}"),
        label=_name(name.replace(".", "_")),
        accepted_kinds=frozenset(kinds),
        accepted_definitions=frozenset(definitions),
    )


def _result(name: str, *cases: ResultCase) -> ResultObligation:
    return ResultObligation(
        meaning_key=_key(f"obligation.result.{name}"),
        cases=tuple(cases),
    )


def _case(
    name: str,
    description: str,
    kind: ResultKind,
    *,
    value_kind: ValueKind | None = None,
    value_definition: MeaningKey | None = None,
) -> ResultCase:
    return ResultCase(
        code=_name(name),
        description=description,
        kind=kind,
        value_kind=value_kind,
        value_definition=value_definition,
    )


def _relationship(
    exposed_name: str,
    definition: SemanticDefinition,
    contract: RelationshipContract,
    *realization_ids: str,
) -> RelationshipCandidate:
    return RelationshipCandidate(
        exposed_name=_name(exposed_name),
        meaning_key=definition.meaning_key,
        contract=contract,
        provenance=(_ORIGIN,),
        realization_ids=tuple(realization_ids),
    )


def _structural_contract(
    definition: SemanticDefinition,
    context_id: str,
) -> RelationshipContract:
    return RelationshipContract(
        meaning_key=definition.meaning_key,
        kind=DefinitionKind.VALUE,
        receiver=None,
        inputs=(),
        result=None,
        result_context_id=context_id,
    )


def load_canonical_world(options: Mapping[str, object]) -> RuntimeWorld:
    """Build a fresh canonical world from strictly validated causal options."""

    fixture_options = CanonicalFixtureOptions.from_mapping(options)
    definitions = {
        "player": _definition("player-value", DefinitionKind.VALUE, "a composed actor value"),
        "inventory": _definition("inventory-value", DefinitionKind.VALUE, "the actor's collection"),
        "health": _definition("health-value", DefinitionKind.VALUE, "the actor's integer"),
        "text": _definition("text-value", DefinitionKind.VALUE, "a text value"),
        "record": _definition("record-value", DefinitionKind.VALUE, "a keyed map value"),
        "endpoint": _definition(
            "endpoint-value", DefinitionKind.VALUE, "an external action endpoint"
        ),
        "receipt": _definition(
            "delivery-receipt", DefinitionKind.VALUE, "a reported delivery receipt"
        ),
        "contains": _definition(
            "collection-contains",
            DefinitionKind.OPERATION,
            "logical collection membership",
            "collection",
            "value",
            "logic",
        ),
        "subtract": _definition(
            "integer-subtract",
            DefinitionKind.OPERATION,
            "pure integer subtraction",
            "integer",
            "integer",
            "integer",
        ),
        "at": _definition(
            "map-at",
            DefinitionKind.OPERATION,
            "explicit dynamic map lookup",
            "map",
            "text",
            "value-or-absence",
        ),
        "send": _definition(
            "messenger-send",
            DefinitionKind.ACTION,
            "appraised delivery",
            "endpoint",
            "text",
            "receipt-or-failure",
        ),
    }
    system = _key("messaging-system")
    delivery_effect = _key("effect.delivery")
    audit_effect = _key("effect.audit")
    comparisons = _dependency("comparisons", "receiver elements examined", "elements")
    bit_length = _dependency("bit-length", "operand bit length", "bits")
    entries = _dependency("entries", "map entries examined", "entries")
    delivery_work = _dependency("delivery-work", "delivery work", "deliveries")
    undeclared_work = _key("resource.undeclared-audit-work")

    inventory_contract = _structural_contract(definitions["inventory"], "canonical.collection")
    health_contract = _structural_contract(definitions["health"], "canonical.integer")
    contains_relation = RelationshipContract(
        meaning_key=definitions["contains"].meaning_key,
        kind=DefinitionKind.OPERATION,
        receiver=_input("contains.receiver", ValueKind.COLLECTION),
        inputs=(_input("contains.value", *tuple(ValueKind)),),
        result=_result(
            "contains",
            _case(
                "produced",
                "a logical membership result",
                ResultKind.VALUE,
                value_kind=ValueKind.LOGIC,
            ),
            _case("invalid", "incompatible values", ResultKind.INVALID_INPUT),
        ),
        resources=(comparisons,),
        result_context_id="canonical.logic",
    )
    subtract_relation = RelationshipContract(
        meaning_key=definitions["subtract"].meaning_key,
        kind=DefinitionKind.OPERATION,
        receiver=_input("subtract.receiver", ValueKind.INTEGER),
        inputs=(_input("subtract.integer", ValueKind.INTEGER),),
        result=_result(
            "subtract",
            _case(
                "produced",
                "an integer difference",
                ResultKind.VALUE,
                value_kind=ValueKind.INTEGER,
            ),
            _case("invalid", "incompatible values", ResultKind.INVALID_INPUT),
        ),
        resources=(bit_length,),
        result_context_id="canonical.integer",
    )
    at_relation = RelationshipContract(
        meaning_key=definitions["at"].meaning_key,
        kind=DefinitionKind.OPERATION,
        receiver=_input("at.receiver", ValueKind.MAP),
        inputs=(_input("at.key", ValueKind.TEXT),),
        result=_result(
            "at",
            _case(
                "produced",
                "the associated text value",
                ResultKind.VALUE,
                value_kind=ValueKind.TEXT,
            ),
            _case("absent", "the key is absent", ResultKind.ABSENCE),
            _case("invalid", "incompatible values", ResultKind.INVALID_INPUT),
        ),
        resources=(entries,),
        result_context_id="canonical.text",
    )
    authority = AuthorityObligation(
        meaning_key=_key("obligation.authority.deliver"),
        label=_name("delivery_authority"),
        authority="deliver",
        rule_id="canonical.rule.authority",
    )
    nonempty = ConditionObligation(
        meaning_key=_key("obligation.condition.nonempty"),
        label=_name("nonempty_message"),
        rule_id="canonical.rule.nonempty",
    )
    delivery = EffectObligation(
        meaning_key=_key("obligation.effect.delivery"),
        label=_name("delivery"),
        system=system,
        effect=delivery_effect,
    )
    send_relation = RelationshipContract(
        meaning_key=definitions["send"].meaning_key,
        kind=DefinitionKind.ACTION,
        receiver=_input(
            "send.receiver",
            ValueKind.OBJECT,
            definitions=(definitions["endpoint"].meaning_key,),
        ),
        inputs=(_input("send.message", ValueKind.TEXT),),
        result=_result(
            "send",
            _case(
                "succeeded",
                "delivery completed with a receipt",
                ResultKind.ACTION_SUCCESS,
                value_kind=ValueKind.OBJECT,
                value_definition=definitions["receipt"].meaning_key,
            ),
            _case("failed", "delivery failed before an effect", ResultKind.OPERATIONAL_FAILURE),
            _case(
                "partial",
                "an incomplete delivery was observed",
                ResultKind.PARTIAL_COMPLETION,
            ),
        ),
        conditions=(nonempty,),
        authorities=(authority,),
        effects=(delivery,),
        resources=(delivery_work,),
        result_context_id="canonical.receipt",
    )

    contracts = (
        OperationContract(relationship=contains_relation),
        OperationContract(relationship=subtract_relation),
        OperationContract(relationship=at_relation),
    )
    action_contract = ActionContract(relationship=send_relation, system=system)
    implementations = (
        OperationImplementation(
            identifier="canonical.collection.contains.linear",
            operation=definitions["contains"].meaning_key,
            contract=contains_relation,
            evaluator_id="canonical.evaluate.contains",
            estimator_id="canonical.estimate.contains",
            classifier_id="canonical.classify.contains",
            applicability_rule_id="canonical.applicable",
        ),
        OperationImplementation(
            identifier="canonical.integer.subtract",
            operation=definitions["subtract"].meaning_key,
            contract=subtract_relation,
            evaluator_id="canonical.evaluate.subtract",
            estimator_id="canonical.estimate.subtract",
            classifier_id="canonical.classify.subtract",
            applicability_rule_id="canonical.applicable",
        ),
        OperationImplementation(
            identifier="canonical.map.at.linear",
            operation=definitions["at"].meaning_key,
            contract=at_relation,
            evaluator_id="canonical.evaluate.at",
            estimator_id="canonical.estimate.at",
            classifier_id="canonical.classify.at",
            applicability_rule_id="canonical.applicable",
        ),
    )
    action_realization = ActionRealization(
        identifier="canonical.messenger.memory.v1",
        action=definitions["send"].meaning_key,
        contract=send_relation,
        executor_id="canonical.messenger.memory.v1",
        observer_id="canonical.messenger.memory.v1",
        estimator_id="canonical.estimate.send",
        classifier_id="canonical.classify.action",
        applicability_rule_id="canonical.applicable",
    )

    builder = WorldBuilder()
    for definition in definitions.values():
        builder.add_definition(definition)
    builder.add_context(
        ContextDraft(
            identifier="canonical.player",
            candidates=(
                _relationship(
                    "inventory",
                    definitions["inventory"],
                    inventory_contract,
                    "canonical.field.inventory",
                ),
                _relationship(
                    "health",
                    definitions["health"],
                    health_contract,
                    "canonical.field.health",
                ),
            ),
        )
    )
    builder.add_context(
        ContextDraft(
            identifier="canonical.collection",
            candidates=(
                _relationship(
                    "contains",
                    definitions["contains"],
                    contains_relation,
                    implementations[0].identifier,
                ),
            ),
        )
    )
    builder.add_context(
        ContextDraft(
            identifier="canonical.integer",
            candidates=(
                _relationship(
                    "subtract",
                    definitions["subtract"],
                    subtract_relation,
                    implementations[1].identifier,
                ),
            ),
        )
    )
    builder.add_context(
        ContextDraft(
            identifier="canonical.map",
            candidates=(
                _relationship(
                    "at",
                    definitions["at"],
                    at_relation,
                    implementations[2].identifier,
                ),
            ),
        )
    )
    builder.add_context(
        ContextDraft(
            identifier="canonical.endpoint",
            candidates=(
                _relationship(
                    "send",
                    definitions["send"],
                    send_relation,
                    action_realization.identifier,
                ),
            ),
        )
    )
    for empty_context in ("canonical.text", "canonical.logic", "canonical.receipt"):
        builder.add_context(ContextDraft(identifier=empty_context))
    builder.add_structural_realization(
        StructuralRealization(
            identifier="canonical.field.inventory",
            meaning_key=definitions["inventory"].meaning_key,
            contract=inventory_contract,
            field=_name("inventory"),
            next_context_id="canonical.collection",
            applicability_rule_id="canonical.applicable",
            estimator_id="canonical.estimate.zero",
        )
    )
    builder.add_structural_realization(
        StructuralRealization(
            identifier="canonical.field.health",
            meaning_key=definitions["health"].meaning_key,
            contract=health_contract,
            field=_name("health"),
            next_context_id="canonical.integer",
            applicability_rule_id="canonical.applicable",
            estimator_id="canonical.estimate.zero",
        )
    )
    for contract in contracts:
        builder.add_operation_contract(contract)
    for implementation in implementations:
        builder.add_operation_realization(implementation)
    builder.add_action_contract(action_contract).add_action_realization(action_realization)

    builder.register_applicability(rule_id="canonical.applicable", handler=_always_applicable)
    builder.register_estimator(estimator_id="canonical.estimate.zero", handler=_estimate_zero)
    builder.register_estimator(
        estimator_id="canonical.estimate.contains", handler=_estimate_contains
    )
    builder.register_estimator(
        estimator_id="canonical.estimate.subtract", handler=_estimate_subtract
    )
    builder.register_estimator(estimator_id="canonical.estimate.at", handler=_estimate_at)
    builder.register_estimator(estimator_id="canonical.estimate.send", handler=_estimate_send)
    builder.register_operation_handler(
        implementation_id=implementations[0].identifier, handler=_contains
    )
    builder.register_operation_handler(
        implementation_id=implementations[1].identifier, handler=_subtract
    )
    builder.register_operation_handler(implementation_id=implementations[2].identifier, handler=_at)
    for implementation, contract in zip(implementations, contracts, strict=True):
        builder.register_classifier(
            classifier_id=implementation.classifier_id,
            handler=_operation_classifier(contract),
        )
    builder.register_classifier(
        classifier_id="canonical.classify.action",
        handler=_action_classifier(
            action_contract,
            receipt_definition=definitions["receipt"].meaning_key,
        ),
    )
    builder.register_obligation_evaluator(
        rule_id="canonical.rule.authority", handler=_evaluate_authority
    )
    builder.register_obligation_evaluator(
        rule_id="canonical.rule.nonempty", handler=_evaluate_nonempty
    )
    builder.register_action_adapter(
        adapter_id="canonical.messenger.memory.v1",
        execute=_send_executor(fixture_options),
        observe=_send_observer(
            fault=fixture_options.fault,
            system=system,
            delivery_effect=delivery_effect,
            audit_effect=audit_effect,
            delivery_work=delivery_work.meaning_key,
            undeclared_work=undeclared_work,
        ),
    )

    player = ObjectValue(
        type_name=_name("Player"),
        fields=(
            Binding(
                name=_name("inventory"),
                value=CollectionValue(items=(TextValue(value="key"), TextValue(value="map"))),
            ),
            Binding(name=_name("health"), value=IntegerValue(value=100)),
        ),
    )
    roots: tuple[tuple[str, Value, SemanticDefinition, str], ...] = (
        ("player", player, definitions["player"], "canonical.player"),
        ("key", TextValue(value="key"), definitions["text"], "canonical.text"),
        ("missing", TextValue(value="absent"), definitions["text"], "canonical.text"),
        (
            "record",
            MapValue(entries=((TextValue(value="key"), TextValue(value="stored")),)),
            definitions["record"],
            "canonical.map",
        ),
        (
            "messenger",
            ObjectValue(type_name=_name("Messenger")),
            definitions["endpoint"],
            "canonical.endpoint",
        ),
        (
            "message",
            TextValue(value=fixture_options.message),
            definitions["text"],
            "canonical.text",
        ),
    )
    for root_name, value, definition, context_id in roots:
        builder.add_binding(
            name=_name(root_name),
            value=value,
            definition=definition,
            context_id=context_id,
            provenance=(_ORIGIN,),
        )

    limits = tuple(
        ResourceLimit(
            dependency=delivery_work.meaning_key,
            amount=amount,
            unit="deliveries",
            policy_id="canonical.policy",
        )
        for name, amount in fixture_options.resource_limits.items()
        if name == "delivery_work"
    )
    options_json = json.dumps(
        fixture_options.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
    )
    return (
        builder.set_actor(
            ActingContext(
                identifier="canonical-actor",
                authority=frozenset(fixture_options.actor_authority),
            )
        )
        .set_system_state(MessengerState(), revision=0)
        .set_system_policy(
            SystemPolicy(
                identifier="canonical.policy",
                authority_rule_id="canonical.rule.authority",
                resource_limits=limits,
            )
        )
        .set_fixture_basis(identifier=_FIXTURE_ID, options_json=options_json)
        .build()
    )


def _dependency(name: str, description: str, unit: str) -> ResourceObligation:
    meaning = _key(f"resource.{name}")
    return ResourceObligation(
        meaning_key=meaning,
        dependency=Dependency(
            name=_name(name.replace("-", "_")),
            description=description,
            unit=unit,
            bounded=True,
        ),
    )


def _always_applicable(
    realization: Realization,
    _receiver: ResolvedValue | ResolvedContext,
    _inputs: tuple[ResolvedInput, ...],
    _system_state: object,
    _requirements: tuple[str, ...],
) -> tuple[ObligationJudgment, ...]:
    return (
        ObligationJudgment(
            obligation=_key("obligation.applicability"),
            rule_id=realization.applicability_rule_id,
            evidence=(JudgmentEvidence(label="fixture", value=_FIXTURE_ID),),
            conclusion=ObligationConclusion.SATISFIED,
            applicable_policy="canonical.policy",
        ),
    )


def _estimate(
    realization: Realization,
    dependency: str,
    amount: int,
    unit: str,
) -> tuple[ResourceEstimate, ...]:
    return (
        ResourceEstimate(
            realization_id=realization.identifier,
            dependency=_key(f"resource.{dependency}"),
            amount=amount,
            unit=unit,
            estimator_id=realization.estimator_id,
        ),
    )


def _estimate_zero(
    _realization: Realization,
    _receiver: ResolvedValue | ResolvedContext,
    _inputs: tuple[ResolvedInput, ...],
    _world: object,
) -> tuple[ResourceEstimate, ...]:
    return ()


def _estimate_contains(
    realization: Realization,
    receiver: ResolvedValue | ResolvedContext,
    _inputs: tuple[ResolvedInput, ...],
    _world: object,
) -> tuple[ResourceEstimate, ...]:
    value = receiver.value if isinstance(receiver, ResolvedValue) else None
    amount = len(value.items) if isinstance(value, CollectionValue) else 0
    return _estimate(realization, "comparisons", amount, "elements")


def _estimate_subtract(
    realization: Realization,
    receiver: ResolvedValue | ResolvedContext,
    inputs: tuple[ResolvedInput, ...],
    _world: object,
) -> tuple[ResourceEstimate, ...]:
    left = (
        receiver.value.value.bit_length()
        if isinstance(receiver, ResolvedValue) and isinstance(receiver.value, IntegerValue)
        else 0
    )
    right = (
        inputs[0].value.value.bit_length()
        if inputs and isinstance(inputs[0].value, IntegerValue)
        else 0
    )
    return _estimate(realization, "bit-length", max(left, right), "bits")


def _estimate_at(
    realization: Realization,
    receiver: ResolvedValue | ResolvedContext,
    _inputs: tuple[ResolvedInput, ...],
    _world: object,
) -> tuple[ResourceEstimate, ...]:
    amount = (
        len(receiver.value.entries)
        if isinstance(receiver, ResolvedValue) and isinstance(receiver.value, MapValue)
        else 0
    )
    return _estimate(realization, "entries", amount, "entries")


def _estimate_send(
    realization: Realization,
    _receiver: ResolvedValue | ResolvedContext,
    _inputs: tuple[ResolvedInput, ...],
    _world: object,
) -> tuple[ResourceEstimate, ...]:
    return _estimate(realization, "delivery-work", 1, "deliveries")


def _contains(receiver: Value, arguments: tuple[Value, ...]) -> ValueProduced | Invalid:
    if not isinstance(receiver, CollectionValue) or len(arguments) != 1:
        return Invalid(reason="contains received incompatible values")
    return ValueProduced(value=LogicValue(value=arguments[0] in receiver.items))


def _subtract(receiver: Value, arguments: tuple[Value, ...]) -> ValueProduced | Invalid:
    if (
        not isinstance(receiver, IntegerValue)
        or len(arguments) != 1
        or not isinstance(arguments[0], IntegerValue)
    ):
        return Invalid(reason="subtract received incompatible values")
    return ValueProduced(value=IntegerValue(value=receiver.value - arguments[0].value))


def _at(receiver: Value, arguments: tuple[Value, ...]) -> ValueProduced | Absent | Invalid:
    if (
        not isinstance(receiver, MapValue)
        or len(arguments) != 1
        or not isinstance(arguments[0], TextValue)
    ):
        return Invalid(reason="at received incompatible values")
    value = receiver.at(arguments[0])
    if value is None:
        return Absent(reason="the requested map key is absent")
    return ValueProduced(value=value)


def _operation_classifier(contract: OperationContract) -> ResultClassifier:
    by_kind = {case.kind: case for case in contract.results}

    def classify(
        value: object,
        _realization_id: str,
        _proposal_id: str | None,
    ) -> ResultClassification:
        if isinstance(value, ValueProduced):
            case = by_kind.get(ResultKind.VALUE)
        elif isinstance(value, Absent):
            case = by_kind.get(ResultKind.ABSENCE)
        elif isinstance(value, Invalid):
            case = by_kind.get(ResultKind.INVALID_INPUT)
        else:
            return ResultClassification(result_case=None)
        return ResultClassification(result_case=case, expression_result=value)

    return classify


def _action_classifier(
    contract: ActionContract,
    *,
    receipt_definition: MeaningKey,
) -> ResultClassifier:
    by_kind = {case.kind: case for case in contract.results}

    def classify(
        value: object,
        _realization_id: str,
        _proposal_id: str | None,
    ) -> ResultClassification:
        if not isinstance(value, MessengerBoundaryResult):
            return ResultClassification(result_case=None)
        if value.kind is MessengerResultKind.SUCCEEDED:
            assert value.receipt_identifier is not None
            success_outcome = ActionSucceeded(
                proposal_id=value.proposal_id,
                reported_value=receipt_value(value.receipt_identifier),
            )
            return ResultClassification(
                result_case=by_kind.get(ResultKind.ACTION_SUCCESS),
                functional_outcome=success_outcome,
                value_definition=receipt_definition,
            )
        assert value.reason is not None
        outcome: ExecutionOutcome
        if value.kind is MessengerResultKind.FAILED:
            outcome = OperationalFailure(
                proposal_id=value.proposal_id,
                reason=value.reason,
            )
            kind = ResultKind.OPERATIONAL_FAILURE
        else:
            outcome = PartialCompletion(
                proposal_id=value.proposal_id,
                reason=value.reason,
            )
            kind = ResultKind.PARTIAL_COMPLETION
        return ResultClassification(
            result_case=by_kind.get(kind),
            functional_outcome=outcome,
        )

    return classify


def _evaluate_authority(
    obligation: object,
    proposal: ActionProposal,
    world: RuntimeWorld,
) -> ObligationJudgment:
    authority = cast(AuthorityObligation, obligation)
    satisfied = authority.authority in proposal.actor.authority
    return ObligationJudgment(
        obligation=authority.meaning_key,
        rule_id=authority.rule_id,
        evidence=(
            JudgmentEvidence(
                label="authority",
                value="present" if satisfied else "absent",
            ),
        ),
        conclusion=(
            ObligationConclusion.SATISFIED if satisfied else ObligationConclusion.UNSATISFIED
        ),
        applicable_policy=world.system_policy.identifier,
    )


def _evaluate_nonempty(
    obligation: object,
    proposal: ActionProposal,
    world: RuntimeWorld,
) -> ObligationJudgment:
    condition = cast(ConditionObligation, obligation)
    payload = proposal.arguments[0].value if proposal.arguments else None
    satisfied = isinstance(payload, TextValue) and bool(payload.value)
    return ObligationJudgment(
        obligation=condition.meaning_key,
        rule_id=condition.rule_id,
        evidence=(
            JudgmentEvidence(
                label="message",
                value="nonempty" if satisfied else "empty-or-incompatible",
            ),
        ),
        conclusion=(
            ObligationConclusion.SATISFIED if satisfied else ObligationConclusion.UNSATISFIED
        ),
        applicable_policy=world.system_policy.identifier,
    )


def _send_executor(options: CanonicalFixtureOptions) -> ActionExecutor:
    def execute(proposal: ActionProposal, state: object) -> HostActionExecution:
        current = cast(MessengerState, state)
        realization_id = proposal.action.selection.selected_realization_id
        if options.fault is CanonicalFault.BEFORE_EFFECT:
            result = MessengerBoundaryResult(
                proposal_id=proposal.identifier,
                kind=MessengerResultKind.FAILED,
                reason="delivery failed before recording work",
            )
            return HostActionExecution(
                adapter_id=realization_id,
                boundary_output=result,
                resulting_state_hint=current,
            )

        payload_value = proposal.arguments[0].value
        payload = payload_value.value if isinstance(payload_value, TextValue) else ""
        incomplete = options.fault is CanonicalFault.AFTER_EFFECT_BEFORE_RESULT
        delivery = Delivery(
            identifier=f"delivery-{len(current.deliveries) + 1:04d}",
            payload=payload,
            complete=not incomplete,
        )
        audit_entries = current.audit_entries
        if options.fault is CanonicalFault.UNDECLARED_EFFECT:
            audit_entries = (
                *audit_entries,
                AuditEntry(
                    identifier=f"audit-{len(audit_entries) + 1:04d}",
                    description="undeclared delivery audit",
                ),
            )
        updated = MessengerState(
            deliveries=(*current.deliveries, delivery),
            audit_entries=audit_entries,
            next_receipt=current.next_receipt + (0 if incomplete else 1),
            revision=current.revision + 1,
        )
        if incomplete:
            result = MessengerBoundaryResult(
                proposal_id=proposal.identifier,
                kind=MessengerResultKind.PARTIAL,
                reason="delivery was recorded but no receipt was produced",
            )
        else:
            result = MessengerBoundaryResult(
                proposal_id=proposal.identifier,
                kind=MessengerResultKind.SUCCEEDED,
                receipt_identifier=f"receipt-{current.next_receipt:04d}",
            )
        return HostActionExecution(
            adapter_id=realization_id,
            boundary_output=result,
            resulting_state_hint=updated,
        )

    return execute


def _send_observer(
    *,
    fault: CanonicalFault,
    system: MeaningKey,
    delivery_effect: MeaningKey,
    audit_effect: MeaningKey,
    delivery_work: MeaningKey,
    undeclared_work: MeaningKey,
) -> ActionObserver:
    def observe(
        proposal: ActionProposal,
        before: object,
        execution: HostActionExecution,
    ) -> HostActionObservation:
        prior = cast(MessengerState, before)
        after = cast(MessengerState, execution.resulting_state_hint)
        changes: list[SystemChange] = []
        observations: list[ResourceObservation] = []
        if after.deliveries != prior.deliveries:
            changes.append(
                SystemChange(
                    system=system,
                    effect=delivery_effect,
                    description=(
                        "recorded a complete delivery"
                        if after.deliveries[-1].complete
                        else "recorded an incomplete delivery"
                    ),
                    before_revision=prior.revision,
                    after_revision=after.revision,
                )
            )
            amount = 2 if fault is CanonicalFault.INACCURATE_RESOURCE else 1
            observations.append(
                ResourceObservation(
                    realization_id=proposal.action.selection.selected_realization_id,
                    dependency=delivery_work,
                    amount=amount,
                    unit="deliveries",
                    observer_id="canonical.messenger.memory.v1",
                )
            )
        elif fault is CanonicalFault.BEFORE_EFFECT:
            observations.append(
                ResourceObservation(
                    realization_id=proposal.action.selection.selected_realization_id,
                    dependency=delivery_work,
                    amount=1,
                    unit="deliveries",
                    observer_id="canonical.messenger.memory.v1",
                )
            )
        if after.audit_entries != prior.audit_entries:
            changes.append(
                SystemChange(
                    system=system,
                    effect=audit_effect,
                    description="recorded an undeclared audit entry",
                    before_revision=prior.revision,
                    after_revision=after.revision,
                )
            )
        if fault is CanonicalFault.UNDECLARED_RESOURCE:
            observations.append(
                ResourceObservation(
                    realization_id=proposal.action.selection.selected_realization_id,
                    dependency=undeclared_work,
                    amount=1,
                    unit="entries",
                    observer_id="canonical.messenger.memory.v1",
                )
            )
        status = ObservationEstablished(
            system_changes=tuple(changes),
            resource_observations=tuple(observations),
            observer_id="canonical.messenger.memory.v1",
        )
        return HostActionObservation(
            status=status,
            best_system_state=after,
            system_revision=after.revision,
        )

    return observe


__all__ = ["load_canonical_world"]
