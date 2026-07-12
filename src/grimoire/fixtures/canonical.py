"""The canonical V0 demonstration world, constructed through public APIs only."""

from __future__ import annotations

from grimoire.model import (
    Absent,
    ActingContext,
    ActionContract,
    ActionProposal,
    ActionSucceeded,
    Admitted,
    AppraisalJudgment,
    Binding,
    CollectionValue,
    ContextDraft,
    CostExplanation,
    DefinitionKind,
    Delivery,
    Denied,
    Dependency,
    IntegerValue,
    Invalid,
    LogicValue,
    MapValue,
    MessengerMode,
    MessengerState,
    Name,
    ObjectValue,
    OperationalFailure,
    OperationContract,
    OperationImplementation,
    PartialCompletion,
    Provenance,
    ReceiptValue,
    Refused,
    RelationshipCandidate,
    RelationshipOrigin,
    ResultCase,
    SemanticDefinition,
    SystemChange,
    TextValue,
    Value,
    ValueKind,
    ValueProduced,
    ValueRequirement,
    create_meaning_key,
)
from grimoire.world import (
    ActionExecution,
    ActionTarget,
    ExecutionHandler,
    OperationTarget,
    RuntimeWorld,
    StructuralTarget,
    WorldBuilder,
)

_ORIGIN = Provenance(
    origin=RelationshipOrigin.COMPOSITION,
    contributor="fixtures/canonical_world",
    detail="ordinary fixture contribution",
)


def _name(text: str) -> Name:
    return Name(text=text)


def _definition(
    label: str,
    kind: DefinitionKind,
    description: str,
    *signature: str,
) -> SemanticDefinition:
    return SemanticDefinition(
        meaning_key=create_meaning_key(namespace="canonical", name=label),
        kind=kind,
        description=description,
        signature=tuple(signature),
    )


def _requirement(label: str, *kinds: ValueKind) -> ValueRequirement:
    return ValueRequirement(label=_name(label), accepted_kinds=frozenset(kinds))


def _relationship(
    exposed_name: str,
    definition: SemanticDefinition,
    target_id: str,
    *,
    contract_id: str | None = None,
) -> RelationshipCandidate:
    return RelationshipCandidate(
        exposed_name=_name(exposed_name),
        meaning_key=definition.meaning_key,
        provenance=(_ORIGIN,),
        target_ids=(target_id,),
        contract_ids=() if contract_id is None else (contract_id,),
    )


def _operation_cost(
    identifier: str,
    dependency: Dependency,
    summary: str,
) -> CostExplanation:
    return CostExplanation(
        implementation_id=identifier,
        dependencies=(dependency,),
        summary=summary,
    )


def load_canonical_world(*, scenario: str | MessengerMode = "success") -> RuntimeWorld:
    """Build a fresh canonical world without consulting kernel-specific shortcuts."""

    mode = scenario if isinstance(scenario, MessengerMode) else MessengerMode(scenario)
    definitions = {
        "player": _definition("player-value", DefinitionKind.VALUE, "a composed actor value"),
        "inventory": _definition("inventory-value", DefinitionKind.VALUE, "the actor's collection"),
        "health": _definition("health-value", DefinitionKind.VALUE, "the actor's integer"),
        "text": _definition("text-value", DefinitionKind.VALUE, "a text value"),
        "record": _definition("record-value", DefinitionKind.VALUE, "a keyed map value"),
        "messenger": _definition(
            "messenger-value", DefinitionKind.VALUE, "an external messaging endpoint"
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
            "value-or-absent",
        ),
        "send": _definition(
            "messenger-send",
            DefinitionKind.ACTION,
            "appraised message delivery",
            "messenger",
            "text",
            "receipt-or-failure",
        ),
    }

    comparisons = Dependency(
        name=_name("comparisons"),
        description="receiver elements examined",
        unit="elements",
        bounded=True,
    )
    bit_length = Dependency(
        name=_name("bit_length"),
        description="operand bit length",
        unit="bits",
        bounded=True,
    )
    entries = Dependency(
        name=_name("entries"),
        description="map entries examined",
        unit="entries",
        bounded=True,
    )
    delivery_work = Dependency(
        name=_name("delivery_work"),
        description="work explicitly reported by the messaging System",
        unit="deliveries",
        bounded=True,
    )

    contains_contract = OperationContract(
        meaning_key=definitions["contains"].meaning_key,
        receiver=_requirement("collection", ValueKind.COLLECTION),
        inputs=(_requirement("value", *tuple(ValueKind)),),
        results=(
            ResultCase(
                code=_name("produced"), description="a logical result", value_kind=ValueKind.LOGIC
            ),
            ResultCase(
                code=_name("invalid"),
                description="the supplied values are incompatible",
            ),
        ),
        dependencies=(comparisons,),
    )
    contains_implementation = OperationImplementation(
        identifier="canonical.collection.contains.linear",
        operation=definitions["contains"].meaning_key,
        cost=_operation_cost(
            "canonical.collection.contains.linear",
            comparisons,
            "at most the collection length in equality comparisons",
        ),
    )
    subtract_contract = OperationContract(
        meaning_key=definitions["subtract"].meaning_key,
        receiver=_requirement("integer", ValueKind.INTEGER),
        inputs=(_requirement("integer", ValueKind.INTEGER),),
        results=(
            ResultCase(
                code=_name("produced"),
                description="an integer result",
                value_kind=ValueKind.INTEGER,
            ),
            ResultCase(
                code=_name("invalid"),
                description="the supplied values are incompatible",
            ),
        ),
        dependencies=(bit_length,),
    )
    subtract_implementation = OperationImplementation(
        identifier="canonical.integer.subtract",
        operation=definitions["subtract"].meaning_key,
        cost=_operation_cost(
            "canonical.integer.subtract",
            bit_length,
            "work depends on the operands' bit length",
        ),
    )
    at_contract = OperationContract(
        meaning_key=definitions["at"].meaning_key,
        receiver=_requirement("map", ValueKind.MAP),
        inputs=(_requirement("text", ValueKind.TEXT),),
        results=(
            ResultCase(code=_name("produced"), description="the associated value"),
            ResultCase(code=_name("absent"), description="the key is absent"),
            ResultCase(
                code=_name("invalid"),
                description="the supplied values are incompatible",
            ),
        ),
        dependencies=(entries,),
    )
    at_implementation = OperationImplementation(
        identifier="canonical.map.at.linear",
        operation=definitions["at"].meaning_key,
        cost=_operation_cost(
            "canonical.map.at.linear",
            entries,
            "at most the map entry count in key comparisons",
        ),
    )
    send_contract = ActionContract(
        meaning_key=definitions["send"].meaning_key,
        system=_name("messaging"),
        receiver=_requirement("endpoint", ValueKind.OBJECT),
        inputs=(_requirement("text", ValueKind.TEXT),),
        results=(
            ResultCase(
                code=_name("succeeded"),
                description="delivery with receipt",
                value_kind=ValueKind.RECEIPT,
            ),
            ResultCase(code=_name("failed"), description="no delivery was recorded"),
            ResultCase(code=_name("partial"), description="an incomplete delivery was recorded"),
        ),
        required_authority=frozenset({"deliver"}),
        conditions=("message must be non-empty",),
        expected_effects=("append a delivery to the messaging System",),
        dependencies=(delivery_work,),
    )

    builder = WorldBuilder()
    for definition in definitions.values():
        builder.add_definition(definition)

    builder.add_context(
        ContextDraft(
            identifier="canonical.player",
            candidates=(
                _relationship("inventory", definitions["inventory"], "field.inventory"),
                _relationship("health", definitions["health"], "field.health"),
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
                    "operation.contains",
                    contract_id="contract.contains",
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
                    "operation.subtract",
                    contract_id="contract.subtract",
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
                    "operation.at",
                    contract_id="contract.at",
                ),
            ),
        )
    )
    builder.add_context(
        ContextDraft(
            identifier="canonical.messenger",
            candidates=(
                _relationship(
                    "send",
                    definitions["send"],
                    "action.send",
                    contract_id="contract.send",
                ),
            ),
        )
    )
    builder.add_context(ContextDraft(identifier="canonical.text"))

    builder.add_structural_target(
        StructuralTarget(
            identifier="field.inventory",
            field=_name("inventory"),
            definition=definitions["inventory"],
            next_context_id="canonical.collection",
        )
    )
    builder.add_structural_target(
        StructuralTarget(
            identifier="field.health",
            field=_name("health"),
            definition=definitions["health"],
            next_context_id="canonical.integer",
        )
    )
    builder.add_operation_target(
        OperationTarget(
            identifier="operation.contains",
            contract_id="contract.contains",
            definition=definitions["contains"],
            contract=contains_contract,
            implementation=contains_implementation,
        )
    )
    builder.add_operation_target(
        OperationTarget(
            identifier="operation.subtract",
            contract_id="contract.subtract",
            definition=definitions["subtract"],
            contract=subtract_contract,
            implementation=subtract_implementation,
        )
    )
    builder.add_operation_target(
        OperationTarget(
            identifier="operation.at",
            contract_id="contract.at",
            definition=definitions["at"],
            contract=at_contract,
            implementation=at_implementation,
        )
    )
    builder.add_action_target(
        ActionTarget(
            identifier="action.send",
            contract_id="contract.send",
            definition=definitions["send"],
            contract=send_contract,
        )
    )
    builder.register_operation_handler(
        meaning_key=definitions["contains"].meaning_key,
        handler=_contains,
    )
    builder.register_operation_handler(
        meaning_key=definitions["subtract"].meaning_key,
        handler=_subtract,
    )
    builder.register_operation_handler(
        meaning_key=definitions["at"].meaning_key,
        handler=_at,
    )
    builder.register_action_handler(
        meaning_key=definitions["send"].meaning_key,
        appraise=_appraise_send,
        execute=_send_executor(mode),
    )

    inventory = CollectionValue(
        items=(TextValue(value="key"), TextValue(value="map")),
    )
    player = ObjectValue(
        type_name=_name("Player"),
        fields=(
            Binding(name=_name("inventory"), value=inventory),
            Binding(name=_name("health"), value=IntegerValue(value=100)),
        ),
    )
    message = TextValue(value="" if mode is MessengerMode.REFUSED else "hello")
    values: tuple[tuple[str, Value, SemanticDefinition, str], ...] = (
        ("player", player, definitions["player"], "canonical.player"),
        ("key", TextValue(value="key"), definitions["text"], "canonical.text"),
        (
            "missing",
            TextValue(value="absent"),
            definitions["text"],
            "canonical.text",
        ),
        (
            "record",
            MapValue(entries=((TextValue(value="key"), TextValue(value="stored")),)),
            definitions["record"],
            "canonical.map",
        ),
        (
            "messenger",
            ObjectValue(type_name=_name("Messenger")),
            definitions["messenger"],
            "canonical.messenger",
        ),
        ("message", message, definitions["text"], "canonical.text"),
    )
    for root_name, value, definition, context_id in values:
        builder.add_binding(
            name=_name(root_name),
            value=value,
            definition=definition,
            context_id=context_id,
        )

    authority = frozenset() if mode is MessengerMode.DENIED else frozenset({"deliver"})
    return (
        builder.set_actor(ActingContext(identifier="canonical-actor", authority=authority))
        .set_system_state(MessengerState())
        .build()
    )


def _contains(
    receiver: Value,
    arguments: tuple[Value, ...],
    implementation: OperationImplementation,
) -> ValueProduced | Invalid:
    if not isinstance(receiver, CollectionValue) or len(arguments) != 1:
        return Invalid(reason="contains received incompatible values")
    return ValueProduced(
        value=LogicValue(value=arguments[0] in receiver.items),
        cost=implementation.cost,
    )


def _subtract(
    receiver: Value,
    arguments: tuple[Value, ...],
    implementation: OperationImplementation,
) -> ValueProduced | Invalid:
    if (
        not isinstance(receiver, IntegerValue)
        or len(arguments) != 1
        or not isinstance(arguments[0], IntegerValue)
    ):
        return Invalid(reason="subtract received incompatible values")
    return ValueProduced(
        value=IntegerValue(value=receiver.value - arguments[0].value),
        cost=implementation.cost,
    )


def _at(
    receiver: Value,
    arguments: tuple[Value, ...],
    implementation: OperationImplementation,
) -> ValueProduced | Absent | Invalid:
    if (
        not isinstance(receiver, MapValue)
        or len(arguments) != 1
        or not isinstance(arguments[0], TextValue)
    ):
        return Invalid(reason="at received incompatible values")
    value = receiver.at(arguments[0])
    if value is None:
        return Absent(reason="the requested map key is absent", cost=implementation.cost)
    return ValueProduced(value=value, cost=implementation.cost)


def _appraise_send(proposal: ActionProposal, _state: object) -> AppraisalJudgment:
    missing = proposal.action.contract.required_authority - proposal.actor.authority
    if missing:
        return Denied(
            proposal_id=proposal.identifier,
            reason="required delivery authority is absent",
            missing_authority=missing,
        )
    payload = proposal.arguments[0] if proposal.arguments else None
    if not isinstance(payload, TextValue) or not payload.value:
        return Refused(
            proposal_id=proposal.identifier,
            reason="the message precondition is not satisfied",
            failed_conditions=("message must be non-empty",),
        )
    return Admitted(proposal_id=proposal.identifier, reason="authority and conditions hold")


def _send_executor(mode: MessengerMode) -> ExecutionHandler:
    def execute(proposal: ActionProposal, state: object) -> ActionExecution:
        if not isinstance(state, MessengerState):
            return ActionExecution(
                outcome=OperationalFailure(
                    proposal_id=proposal.identifier,
                    reason="messaging System state is unavailable",
                ),
                system_state=state,
            )
        payload = proposal.arguments[0]
        if not isinstance(payload, TextValue):
            return ActionExecution(
                outcome=OperationalFailure(
                    proposal_id=proposal.identifier,
                    reason="delivery payload is not text",
                ),
                system_state=state,
            )
        if mode is MessengerMode.FAILED:
            return ActionExecution(
                outcome=OperationalFailure(
                    proposal_id=proposal.identifier,
                    reason="delivery failed before recording work",
                ),
                system_state=state,
            )

        delivery_number = len(state.deliveries) + 1
        complete = mode is not MessengerMode.PARTIAL
        delivery = Delivery(
            identifier=f"delivery-{delivery_number:04d}",
            payload=payload,
            complete=complete,
        )
        updated = MessengerState(
            deliveries=(*state.deliveries, delivery),
            next_receipt=state.next_receipt + (1 if complete else 0),
        )
        change = SystemChange(
            system=_name("messaging"),
            description=(
                "recorded a complete delivery" if complete else "recorded an incomplete delivery"
            ),
            before_revision=len(state.deliveries),
            after_revision=len(updated.deliveries),
        )
        if not complete:
            return ActionExecution(
                outcome=PartialCompletion(
                    proposal_id=proposal.identifier,
                    reason="delivery was recorded but no receipt was produced",
                ),
                system_state=updated,
                change=change,
            )
        return ActionExecution(
            outcome=ActionSucceeded(
                proposal_id=proposal.identifier,
                reported_value=ReceiptValue(identifier=f"receipt-{state.next_receipt:04d}"),
            ),
            system_state=updated,
            change=change,
        )

    return execute


__all__ = ["load_canonical_world"]
