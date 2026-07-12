from __future__ import annotations

import dataclasses
from dataclasses import FrozenInstanceError, fields, is_dataclass

import pytest

from grimoire.context import finalize_context
from grimoire.model import (
    Absent,
    ActingContext,
    ActionContract,
    ActionProposal,
    ActionSucceeded,
    ActionSyntax,
    Admitted,
    ApplicationSyntax,
    CollectionValue,
    ContextConflict,
    ContextDraft,
    ContractCheck,
    CostExplanation,
    DefinitionConflictError,
    DefinitionKind,
    DefinitionRegistry,
    Delivery,
    Denied,
    Dependency,
    IntegerSyntax,
    IntegerValue,
    Invalid,
    LocalChange,
    LocalState,
    LogicValue,
    MapValue,
    MeaningKey,
    MessengerState,
    ModelInvariantError,
    Name,
    NameSyntax,
    ObjectValue,
    OperationalFailure,
    OperationContract,
    OperationImplementation,
    PartialCompletion,
    PathSyntax,
    PipelineArtifact,
    PipelineReport,
    Provenance,
    ReceiptValue,
    Refused,
    RelationshipCandidate,
    RelationshipOrigin,
    ResolutionStep,
    ResolutionTrace,
    ResolvedAction,
    ResolvedContext,
    ResolvedLocation,
    ResolvedOperation,
    ResolvedValue,
    ResultCase,
    SemanticDefinition,
    SourceDocument,
    SourcePosition,
    SourceSpan,
    StageKind,
    SystemChange,
    TextValue,
    UpdateSyntax,
    ValueKind,
    ValueProduced,
    ValueRequirement,
    create_meaning_key,
)


def name(text: str) -> Name:
    return Name(text=text)


def meaning(label: str) -> MeaningKey:
    return create_meaning_key(namespace="test", name=label)


def definition(label: str, *, kind: DefinitionKind = DefinitionKind.VALUE) -> SemanticDefinition:
    return SemanticDefinition(
        meaning_key=meaning(label),
        kind=kind,
        description=f"the {label} definition",
    )


def provenance(contributor: str, *, origin: RelationshipOrigin) -> Provenance:
    return Provenance(origin=origin, contributor=contributor)


def span(start: int, end: int) -> SourceSpan:
    return SourceSpan(
        source_id="test.grim",
        start=SourcePosition(offset=start, line=1, column=start + 1),
        end=SourcePosition(offset=end, line=1, column=end + 1),
    )


def requirement(label: str, kind: ValueKind) -> ValueRequirement:
    return ValueRequirement(label=name(label), accepted_kinds=frozenset({kind}))


def test_names_positions_and_spans_reject_invalid_host_records() -> None:
    with pytest.raises(ModelInvariantError, match="identifier"):
        Name(text="not-a-name")
    with pytest.raises(ModelInvariantError, match="reserved"):
        Name(text="do")
    with pytest.raises(ModelInvariantError, match="one-based"):
        SourcePosition(offset=0, line=0, column=1)
    with pytest.raises(ModelInvariantError, match="precedes"):
        SourceSpan(
            source_id="test.grim",
            start=SourcePosition(offset=2, line=1, column=3),
            end=SourcePosition(offset=1, line=1, column=2),
        )


def test_all_trusted_record_classes_are_frozen_slotted_and_keyword_only() -> None:
    import grimoire.model as model

    record_classes = tuple(
        value
        for value in vars(model).values()
        if isinstance(value, type)
        and value.__module__ == model.__name__
        and dataclasses.is_dataclass(value)
    )

    assert record_classes
    for record_class in record_classes:
        parameters = vars(record_class)["__dataclass_params__"]
        assert parameters.frozen, record_class.__name__
        assert parameters.slots, record_class.__name__
        assert all(field.kw_only for field in dataclasses.fields(record_class))


def test_syntax_records_enforce_grammar_shape_and_containment() -> None:
    receiver = NameSyntax(name=name("subject"), span=span(0, 7))
    operation = NameSyntax(name=name("inspect"), span=span(8, 15))
    path = PathSyntax(segments=(receiver, operation), span=span(0, 15))
    argument = IntegerSyntax(value=3, span=span(16, 17))
    application = ApplicationSyntax(
        path=path,
        arguments=(argument,),
        span=span(0, 18),
    )
    action = ActionSyntax(application=application, span=span(0, 18))
    assert action.application is application

    update_location_name = NameSyntax(name=name("result"), span=span(0, 6))
    right_receiver = NameSyntax(name=name("subject"), span=span(10, 17))
    right_operation = NameSyntax(name=name("inspect"), span=span(18, 25))
    right_path = PathSyntax(segments=(right_receiver, right_operation), span=span(10, 25))
    right_application = ApplicationSyntax(path=right_path, arguments=(), span=span(10, 27))
    right_action = ActionSyntax(application=right_application, span=span(7, 27))

    assert (
        UpdateSyntax(
            location=PathSyntax(segments=(update_location_name,), span=span(0, 6)),
            value=right_action,
            span=span(0, 27),
        ).value
        is right_action
    )

    with pytest.raises(ModelInvariantError, match="one dot"):
        ApplicationSyntax(
            path=PathSyntax(segments=(receiver,), span=span(0, 7)),
            arguments=(),
            span=span(0, 7),
        )
    with pytest.raises(ModelInvariantError, match="unsigned"):
        IntegerSyntax(value=-1, span=span(0, 1))


def test_source_and_syntax_records_reject_all_incoherent_locations() -> None:
    with pytest.raises(ModelInvariantError, match="non-negative"):
        SourcePosition(offset=-1, line=1, column=1)
    with pytest.raises(ModelInvariantError, match="end line"):
        SourceSpan(
            source_id="test.grim",
            start=SourcePosition(offset=0, line=2, column=1),
            end=SourcePosition(offset=1, line=1, column=2),
        )
    with pytest.raises(ModelInvariantError, match="end column"):
        SourceSpan(
            source_id="test.grim",
            start=SourcePosition(offset=0, line=1, column=2),
            end=SourcePosition(offset=1, line=1, column=1),
        )

    first = NameSyntax(name=name("first"), span=span(2, 7))
    second = NameSyntax(name=name("second"), span=span(0, 6))
    with pytest.raises(ModelInvariantError, match="at least one segment"):
        PathSyntax(segments=(), span=span(0, 0))
    with pytest.raises(ModelInvariantError, match="within"):
        PathSyntax(segments=(first,), span=span(0, 1))
    with pytest.raises(ModelInvariantError, match="source ordered"):
        PathSyntax(segments=(first, second), span=span(0, 7))

    valid_root = NameSyntax(name=name("root"), span=span(0, 4))
    valid_operation = NameSyntax(name=name("inspect"), span=span(5, 12))
    valid_path = PathSyntax(segments=(valid_root, valid_operation), span=span(0, 12))
    argument = IntegerSyntax(value=1, span=span(13, 14))
    with pytest.raises(ModelInvariantError, match="path must lie"):
        ApplicationSyntax(path=valid_path, arguments=(), span=span(1, 15))
    with pytest.raises(ModelInvariantError, match="arguments"):
        ApplicationSyntax(path=valid_path, arguments=(argument,), span=span(0, 13))
    application = ApplicationSyntax(path=valid_path, arguments=(argument,), span=span(0, 15))
    with pytest.raises(ModelInvariantError, match="action application"):
        ActionSyntax(application=application, span=span(1, 15))

    location_name = NameSyntax(name=name("slot"), span=span(0, 4))
    location = PathSyntax(segments=(location_name,), span=span(0, 4))
    with pytest.raises(ModelInvariantError, match="update parts"):
        UpdateSyntax(location=location, value=application, span=span(0, 4))
    with pytest.raises(ModelInvariantError, match="precede"):
        UpdateSyntax(location=location, value=application, span=span(0, 15))


def test_values_and_state_are_deeply_immutable() -> None:
    label = name("amount")
    initial = IntegerValue(value=4)
    state = LocalState().bind(label, initial)
    changed = state.bind(label, IntegerValue(value=7))
    collection = CollectionValue(items=(LogicValue(value=False),))
    mapping = MapValue(entries=((TextValue(value="entry"), collection),))

    assert state.get(label) == initial
    assert changed.get(label) == IntegerValue(value=7)
    assert mapping.at("entry") is collection
    assert mapping.at("missing") is None
    with pytest.raises(FrozenInstanceError):
        initial.value = 9  # type: ignore[misc]
    with pytest.raises(ModelInvariantError, match="tuple"):
        CollectionValue(items=[initial])  # type: ignore[arg-type]


def test_value_kinds_and_payload_guards_are_explicit() -> None:
    with pytest.raises(ModelInvariantError, match="bool"):
        LogicValue(value=1)  # type: ignore[arg-type]
    with pytest.raises(ModelInvariantError, match="int"):
        IntegerValue(value=True)
    with pytest.raises(ModelInvariantError, match="pair"):
        MapValue(entries=((TextValue(value="entry"),),))  # type: ignore[arg-type]

    field_state = LocalState().bind(name("field"), TextValue(value="content"))
    object_value = ObjectValue(type_name=name("Entity"), fields=field_state.bindings)
    collection = CollectionValue(items=(object_value,))
    mapping = MapValue(entries=((TextValue(value="entry"), collection),))
    receipt = ReceiptValue(identifier="result-0002")

    assert LogicValue(value=True).kind is ValueKind.LOGIC
    assert IntegerValue(value=1).kind is ValueKind.INTEGER
    assert TextValue(value="content").kind is ValueKind.TEXT
    assert object_value.kind is ValueKind.OBJECT
    assert collection.kind is ValueKind.COLLECTION
    assert mapping.kind is ValueKind.MAP
    assert receipt.kind is ValueKind.RECEIPT
    assert object_value.field(name("field")) == TextValue(value="content")
    assert object_value.field("absent") is None
    assert mapping.at(TextValue(value="entry")) is collection


def test_object_map_and_state_reject_duplicate_names() -> None:
    duplicate_fields = (
        # Bindings are created through LocalState.bind in ordinary use; direct
        # construction still cannot smuggle in an incoherent record.
        LocalState().bind(name("member"), TextValue(value="a")).bindings[0],
        LocalState().bind(name("member"), TextValue(value="b")).bindings[0],
    )
    with pytest.raises(ModelInvariantError, match="field names"):
        ObjectValue(type_name=name("Entity"), fields=duplicate_fields)
    with pytest.raises(ModelInvariantError, match="binding names"):
        LocalState(bindings=duplicate_fields)
    with pytest.raises(ModelInvariantError, match="map keys"):
        MapValue(
            entries=(
                (TextValue(value="same"), IntegerValue(value=1)),
                (TextValue(value="same"), IntegerValue(value=2)),
            )
        )


def test_definition_registry_is_persistent_and_rejects_key_reuse() -> None:
    first = definition("member")
    registry = DefinitionRegistry.empty()
    registered = registry.register(first)

    assert registry.get(first.meaning_key) is None
    assert registered.get(first.meaning_key) is first
    assert registered.register(first) is registered

    incompatible = SemanticDefinition(
        meaning_key=first.meaning_key,
        kind=DefinitionKind.OPERATION,
        description="an incompatible operation",
    )
    with pytest.raises(DefinitionConflictError, match="incompatible"):
        registered.register(incompatible)


def test_semantic_identity_constructors_reject_every_unchecked_shape() -> None:
    valid = definition("stable")
    source = provenance("source", origin=RelationshipOrigin.STRUCTURE)

    with pytest.raises(ModelInvariantError, match="whitespace"):
        MeaningKey(value="not opaque")
    with pytest.raises(ModelInvariantError, match="namespace"):
        create_meaning_key(namespace="", name="stable")
    with pytest.raises(ModelInvariantError, match="meaning name"):
        create_meaning_key(namespace="test", name="")
    with pytest.raises(ModelInvariantError, match="description"):
        SemanticDefinition(
            meaning_key=valid.meaning_key,
            kind=DefinitionKind.VALUE,
            description="",
        )
    with pytest.raises(ModelInvariantError, match="tuple"):
        SemanticDefinition(
            meaning_key=valid.meaning_key,
            kind=DefinitionKind.VALUE,
            description="valid",
            signature=["value"],  # type: ignore[arg-type]
        )
    with pytest.raises(ModelInvariantError, match="signature"):
        SemanticDefinition(
            meaning_key=valid.meaning_key,
            kind=DefinitionKind.VALUE,
            description="valid",
            signature=("",),
        )
    with pytest.raises(ModelInvariantError, match="tuple"):
        DefinitionRegistry(definitions=[valid])  # type: ignore[arg-type]
    with pytest.raises(DefinitionConflictError, match="duplicate"):
        DefinitionRegistry(definitions=(valid, valid))
    with pytest.raises(ModelInvariantError, match="provenance"):
        RelationshipCandidate(
            exposed_name=name("member"),
            meaning_key=valid.meaning_key,
            provenance=(),
        )
    with pytest.raises(ModelInvariantError, match="tuple"):
        RelationshipCandidate(
            exposed_name=name("member"),
            meaning_key=valid.meaning_key,
            provenance=[source],  # type: ignore[arg-type]
        )
    with pytest.raises(ModelInvariantError, match="tuple"):
        RelationshipCandidate(
            exposed_name=name("member"),
            meaning_key=valid.meaning_key,
            provenance=(source,),
            target_ids=["temporary"],  # type: ignore[arg-type]
        )
    with pytest.raises(ModelInvariantError, match="tuple"):
        RelationshipCandidate(
            exposed_name=name("member"),
            meaning_key=valid.meaning_key,
            provenance=(source,),
            contract_ids=["temporary"],  # type: ignore[arg-type]
        )
    with pytest.raises(ModelInvariantError, match="references"):
        RelationshipCandidate(
            exposed_name=name("member"),
            meaning_key=valid.meaning_key,
            provenance=(source,),
            target_ids=("",),
        )
    with pytest.raises(ModelInvariantError, match="context identifier"):
        ContextDraft(identifier="")
    with pytest.raises(ModelInvariantError, match="tuple"):
        ContextDraft(identifier="valid", candidates=[])  # type: ignore[arg-type]
    with pytest.raises(ModelInvariantError, match="distinct meanings"):
        ContextConflict(
            context_id="valid",
            exposed_name=name("member"),
            meaning_keys=(valid.meaning_key, valid.meaning_key),
            provenance=(source,),
        )
    with pytest.raises(ModelInvariantError, match="contributor"):
        Provenance(origin=RelationshipOrigin.ROLE, contributor="")


def test_meaning_key_is_semantic_identity_not_temporary_references() -> None:
    shared = definition("shared")
    registry = DefinitionRegistry.empty().register(shared)
    first_source = provenance("structure", origin=RelationshipOrigin.STRUCTURE)
    second_source = provenance("role", origin=RelationshipOrigin.ROLE)
    draft = ContextDraft(
        identifier="context:alpha",
        candidates=(
            RelationshipCandidate(
                exposed_name=name("member"),
                meaning_key=shared.meaning_key,
                provenance=(first_source,),
                target_ids=("temporary-target-a",),
                contract_ids=("temporary-contract-a",),
            ),
            RelationshipCandidate(
                exposed_name=name("member"),
                meaning_key=shared.meaning_key,
                provenance=(second_source,),
                target_ids=("temporary-target-b",),
                contract_ids=("temporary-contract-b",),
            ),
        ),
    )

    finalized = finalize_context(draft, registry)

    assert not isinstance(finalized, ContextConflict)
    relationship = finalized.resolve("member")
    assert relationship is not None
    assert relationship.meaning_key == shared.meaning_key
    assert relationship.provenance == (second_source, first_source)
    assert relationship.target_ids == ("temporary-target-a", "temporary-target-b")
    assert relationship.contract_ids == (
        "temporary-contract-a",
        "temporary-contract-b",
    )


def test_same_temporary_references_do_not_merge_distinct_meanings() -> None:
    left = definition("left")
    right = definition("right")
    registry = DefinitionRegistry.empty().register(left).register(right)
    draft = ContextDraft(
        identifier="context:conflicted",
        candidates=(
            RelationshipCandidate(
                exposed_name=name("member"),
                meaning_key=left.meaning_key,
                provenance=(provenance("left", origin=RelationshipOrigin.COMPOSITION),),
                target_ids=("same-temporary-target",),
                contract_ids=("same-temporary-contract",),
            ),
            RelationshipCandidate(
                exposed_name=name("member"),
                meaning_key=right.meaning_key,
                provenance=(provenance("right", origin=RelationshipOrigin.SYSTEM),),
                target_ids=("same-temporary-target",),
                contract_ids=("same-temporary-contract",),
            ),
        ),
    )

    result = finalize_context(draft, registry)

    assert isinstance(result, ContextConflict)
    assert result.exposed_name == name("member")
    assert result.meaning_keys == (left.meaning_key, right.meaning_key)


def test_finalization_is_order_independent_and_requires_registered_meanings() -> None:
    semantic_definition = definition("branch")
    registry = DefinitionRegistry.empty().register(semantic_definition)
    candidates = (
        RelationshipCandidate(
            exposed_name=name("zeta"),
            meaning_key=semantic_definition.meaning_key,
            provenance=(provenance("z", origin=RelationshipOrigin.ROLE),),
        ),
        RelationshipCandidate(
            exposed_name=name("alpha"),
            meaning_key=semantic_definition.meaning_key,
            provenance=(provenance("a", origin=RelationshipOrigin.STRUCTURE),),
        ),
    )

    forward = finalize_context(
        ContextDraft(identifier="context:ordered", candidates=candidates), registry
    )
    reverse = finalize_context(
        ContextDraft(identifier="context:ordered", candidates=tuple(reversed(candidates))),
        registry,
    )
    assert forward == reverse

    unknown = RelationshipCandidate(
        exposed_name=name("unknown"),
        meaning_key=meaning("unregistered"),
        provenance=(provenance("external", origin=RelationshipOrigin.SYSTEM),),
    )
    with pytest.raises(ModelInvariantError, match="unregistered"):
        finalize_context(
            ContextDraft(identifier="context:unknown", candidates=(unknown,)), registry
        )


def test_coherent_context_has_no_public_unchecked_initializer() -> None:
    from grimoire.model import CoherentContext, _new_coherent_context

    assert is_dataclass(CoherentContext)
    assert tuple(field.name for field in fields(CoherentContext)) == (
        "identifier",
        "relationships",
    )
    with pytest.raises(TypeError):
        CoherentContext(identifier="unchecked", relationships=())  # type: ignore[call-arg]

    semantic_definition = definition("coherent")
    candidate = RelationshipCandidate(
        exposed_name=name("member"),
        meaning_key=semantic_definition.meaning_key,
        provenance=(provenance("source", origin=RelationshipOrigin.ROLE),),
    )
    with pytest.raises(ModelInvariantError, match="identifier"):
        _new_coherent_context(identifier="", relationships=())
    with pytest.raises(ModelInvariantError, match="tuple"):
        _new_coherent_context(identifier="valid", relationships=[])  # type: ignore[arg-type]
    with pytest.raises(ModelInvariantError, match="duplicate"):
        _new_coherent_context(identifier="valid", relationships=(candidate, candidate))

    coherent = _new_coherent_context(identifier="valid", relationships=(candidate,))
    assert coherent.resolve(name("member")) is candidate
    assert coherent.resolve("absent") is None


def test_contracts_require_nonempty_and_distinct_result_spaces() -> None:
    operation_key = meaning("calculate")
    receiver = requirement("receiver", ValueKind.INTEGER)
    result = ResultCase(
        code=name("value"),
        description="a calculated integer",
        value_kind=ValueKind.INTEGER,
    )

    contract = OperationContract(
        meaning_key=operation_key,
        receiver=receiver,
        inputs=(),
        results=(result,),
    )
    assert contract.results == (result,)
    with pytest.raises(ModelInvariantError, match="result space"):
        OperationContract(
            meaning_key=operation_key,
            receiver=receiver,
            inputs=(),
            results=(),
        )
    with pytest.raises(ModelInvariantError, match="unique"):
        OperationContract(
            meaning_key=operation_key,
            receiver=receiver,
            inputs=(),
            results=(result, result),
        )


def test_contract_cost_and_check_records_preserve_their_boundaries() -> None:
    operation_key = meaning("measure")
    receiver = requirement("receiver", ValueKind.INTEGER)
    result = ResultCase(
        code=name("value"),
        description="a measured value",
        value_kind=ValueKind.INTEGER,
    )
    dependency = Dependency(
        name=name("input_size"),
        description="depends on the input size",
        unit="items",
        bounded=True,
    )
    assert Dependency(name=name("fixed"), description="fixed local work").unit is None
    cost = CostExplanation(
        implementation_id="measure.linear",
        dependencies=(dependency,),
        summary="linear in the number of items",
    )
    implementation = OperationImplementation(
        identifier="measure.linear", operation=operation_key, cost=cost
    )
    contract = OperationContract(
        meaning_key=operation_key,
        receiver=receiver,
        inputs=(),
        results=(result,),
        dependencies=(dependency,),
    )

    assert implementation.cost.dependencies == (dependency,)
    assert contract.dependencies == (dependency,)
    assert ContractCheck(valid=True).reasons == ()
    assert ContractCheck(valid=False, reasons=("incompatible input",)).valid is False

    with pytest.raises(ModelInvariantError, match="at least one kind"):
        ValueRequirement(label=name("empty"), accepted_kinds=frozenset())
    with pytest.raises(ModelInvariantError, match="description"):
        Dependency(name=name("size"), description="")
    with pytest.raises(ModelInvariantError, match="unit"):
        Dependency(name=name("size"), description="valid", unit="")
    with pytest.raises(ModelInvariantError, match="implementation identifier"):
        CostExplanation(implementation_id="", dependencies=(), summary="valid")
    with pytest.raises(ModelInvariantError, match="tuple"):
        CostExplanation(
            implementation_id="valid",
            dependencies=[dependency],  # type: ignore[arg-type]
            summary="valid",
        )
    with pytest.raises(ModelInvariantError, match="cost summary"):
        CostExplanation(implementation_id="valid", dependencies=(), summary="")
    with pytest.raises(ModelInvariantError, match="implementation identifier"):
        OperationImplementation(identifier="", operation=operation_key, cost=cost)
    with pytest.raises(ModelInvariantError, match="must agree"):
        OperationImplementation(identifier="different", operation=operation_key, cost=cost)
    with pytest.raises(ModelInvariantError, match="valid contract"):
        ContractCheck(valid=True, reasons=("unexpected",))
    with pytest.raises(ModelInvariantError, match="requires a reason"):
        ContractCheck(valid=False)

    action_key = meaning("publish-checked")
    action_result = ResultCase(code=name("success"), description="done")
    action_receiver = requirement("receiver", ValueKind.OBJECT)
    with pytest.raises(ModelInvariantError, match="result space"):
        ActionContract(
            meaning_key=action_key,
            system=name("Archive"),
            receiver=action_receiver,
            inputs=(),
            results=(),
        )
    with pytest.raises(ModelInvariantError, match="authority"):
        ActionContract(
            meaning_key=action_key,
            system=name("Archive"),
            receiver=action_receiver,
            inputs=(),
            results=(action_result,),
            required_authority=frozenset({""}),
        )
    with pytest.raises(ModelInvariantError, match="conditions and effects"):
        ActionContract(
            meaning_key=action_key,
            system=name("Archive"),
            receiver=action_receiver,
            inputs=(),
            results=(action_result,),
            conditions=("",),
        )


def test_resolution_records_enforce_semantic_category() -> None:
    value_definition = definition("datum")
    operation_definition = definition("calculate", kind=DefinitionKind.OPERATION)
    context_definition = definition("scope", kind=DefinitionKind.CONTEXT)
    trace = ResolutionTrace()
    value = IntegerValue(value=1)

    assert ResolvedValue(value=value, definition=value_definition, trace=trace).value is value
    assert (
        ResolvedLocation(
            path=(name("datum"),),
            current=value,
            definition=value_definition,
            trace=trace,
        ).current
        is value
    )
    with pytest.raises(ModelInvariantError, match="value definition"):
        ResolvedValue(value=value, definition=operation_definition, trace=trace)
    with pytest.raises(ModelInvariantError, match="context definition"):
        ResolvedContext(
            context=finalize_context(ContextDraft(identifier="empty"), DefinitionRegistry.empty()),  # type: ignore[arg-type]
            definition=value_definition,
            trace=trace,
        )
    assert context_definition.kind is DefinitionKind.CONTEXT


def test_resolution_steps_and_typed_targets_reject_late_category_errors() -> None:
    source = provenance("source", origin=RelationshipOrigin.COMPOSITION)
    operation_key = meaning("calculate-typed")
    operation_definition = SemanticDefinition(
        meaning_key=operation_key,
        kind=DefinitionKind.OPERATION,
        description="calculate a value",
    )
    receiver = requirement("receiver", ValueKind.INTEGER)
    result = ResultCase(code=name("value"), description="a value", value_kind=ValueKind.INTEGER)
    operation_contract = OperationContract(
        meaning_key=operation_key,
        receiver=receiver,
        inputs=(),
        results=(result,),
    )
    cost = CostExplanation(
        implementation_id="calculate.direct",
        dependencies=(),
        summary="constant local work",
    )
    implementation = OperationImplementation(
        identifier="calculate.direct", operation=operation_key, cost=cost
    )
    trace = ResolutionTrace(
        steps=(
            ResolutionStep(
                context_id="context:value",
                exposed_name=name("calculate"),
                meaning_key=operation_key,
                provenance=(source,),
            ),
        )
    )
    resolved = ResolvedOperation(
        receiver=IntegerValue(value=2),
        definition=operation_definition,
        contract=operation_contract,
        implementation=implementation,
        trace=trace,
    )
    assert resolved.trace is trace

    with pytest.raises(ModelInvariantError, match="context identifier"):
        ResolutionStep(
            context_id="",
            exposed_name=name("calculate"),
            meaning_key=operation_key,
            provenance=(source,),
        )
    with pytest.raises(ModelInvariantError, match="requires provenance"):
        ResolutionStep(
            context_id="context:value",
            exposed_name=name("calculate"),
            meaning_key=operation_key,
            provenance=(),
        )
    with pytest.raises(ModelInvariantError, match="path"):
        ResolvedLocation(path=(), current=None, definition=None, trace=ResolutionTrace())
    with pytest.raises(ModelInvariantError, match="identify a value"):
        ResolvedLocation(
            path=(name("calculate"),),
            current=None,
            definition=operation_definition,
            trace=ResolutionTrace(),
        )
    with pytest.raises(ModelInvariantError, match="operation definition"):
        ResolvedOperation(
            receiver=IntegerValue(value=2),
            definition=definition("plain"),
            contract=operation_contract,
            implementation=implementation,
            trace=trace,
        )
    other_key = meaning("other-operation")
    with pytest.raises(ModelInvariantError, match="identities"):
        ResolvedOperation(
            receiver=IntegerValue(value=2),
            definition=operation_definition,
            contract=OperationContract(
                meaning_key=other_key,
                receiver=receiver,
                inputs=(),
                results=(result,),
            ),
            implementation=implementation,
            trace=trace,
        )

    action_key = meaning("act-typed")
    action_definition = SemanticDefinition(
        meaning_key=action_key,
        kind=DefinitionKind.ACTION,
        description="perform an action",
    )
    action_contract = ActionContract(
        meaning_key=action_key,
        system=name("Archive"),
        receiver=requirement("receiver", ValueKind.OBJECT),
        inputs=(),
        results=(ResultCase(code=name("success"), description="done"),),
    )
    with pytest.raises(ModelInvariantError, match="action definition"):
        ResolvedAction(
            receiver=ObjectValue(type_name=name("Archive")),
            definition=definition("plain-action"),
            contract=action_contract,
            trace=ResolutionTrace(),
        )
    with pytest.raises(ModelInvariantError, match="identities"):
        ResolvedAction(
            receiver=ObjectValue(type_name=name("Archive")),
            definition=action_definition,
            contract=ActionContract(
                meaning_key=meaning("different-action"),
                system=name("Archive"),
                receiver=requirement("receiver", ValueKind.OBJECT),
                inputs=(),
                results=(ResultCase(code=name("success"), description="done"),),
            ),
            trace=ResolutionTrace(),
        )

    empty_context = finalize_context(
        ContextDraft(identifier="empty-context"), DefinitionRegistry.empty()
    )
    assert not isinstance(empty_context, ContextConflict)
    assert (
        ResolvedContext(context=empty_context, definition=None, trace=ResolutionTrace()).definition
        is None
    )


def test_result_judgment_outcome_and_change_families_stay_distinct() -> None:
    value = ReceiptValue(identifier="result-0001")
    expression_results = (
        ValueProduced(value=value),
        Absent(reason="no matching value"),
        Invalid(reason="input is incompatible"),
    )
    appraisal_judgments = (
        Admitted(proposal_id="proposal-1", reason="conditions hold"),
        Denied(
            proposal_id="proposal-1",
            reason="authority is absent",
            missing_authority=frozenset({"write"}),
        ),
        Refused(
            proposal_id="proposal-1",
            reason="condition failed",
            failed_conditions=("payload is nonempty",),
        ),
    )
    execution_outcomes = (
        ActionSucceeded(proposal_id="proposal-1", reported_value=value),
        OperationalFailure(proposal_id="proposal-1", reason="adapter stopped"),
        PartialCompletion(proposal_id="proposal-1", reason="one effect observed"),
    )
    change = LocalChange(path=(name("result"),), before=None, after=value)

    assert not set(map(type, expression_results)) & set(map(type, appraisal_judgments))
    assert not set(map(type, appraisal_judgments)) & set(map(type, execution_outcomes))
    assert type(change) not in set(map(type, execution_outcomes))


def test_action_contract_requires_immutable_authority_and_results() -> None:
    action_key = meaning("publish")
    result = ResultCase(code=name("success"), description="publication completed")
    contract = ActionContract(
        meaning_key=action_key,
        system=name("Archive"),
        receiver=requirement("receiver", ValueKind.OBJECT),
        inputs=(requirement("content", ValueKind.TEXT),),
        results=(result,),
        required_authority=frozenset({"publish"}),
        conditions=("content is nonempty",),
        expected_effects=("one entry is appended",),
    )
    action_definition = SemanticDefinition(
        meaning_key=action_key,
        kind=DefinitionKind.ACTION,
        description="publish content",
    )
    resolved = ResolvedAction(
        receiver=ObjectValue(type_name=name("Archive")),
        definition=action_definition,
        contract=contract,
        trace=ResolutionTrace(),
    )

    assert resolved.contract is contract
    with pytest.raises(ModelInvariantError, match="frozenset"):
        ActionContract(
            meaning_key=action_key,
            system=name("Archive"),
            receiver=requirement("receiver", ValueKind.OBJECT),
            inputs=(),
            results=(result,),
            required_authority={"publish"},  # type: ignore[arg-type]
        )


def test_action_and_change_records_validate_each_semantic_family() -> None:
    action_key = meaning("store")
    action_definition = SemanticDefinition(
        meaning_key=action_key,
        kind=DefinitionKind.ACTION,
        description="store content",
    )
    action_contract = ActionContract(
        meaning_key=action_key,
        system=name("Archive"),
        receiver=requirement("receiver", ValueKind.OBJECT),
        inputs=(),
        results=(ResultCase(code=name("success"), description="stored"),),
    )
    resolved = ResolvedAction(
        receiver=ObjectValue(type_name=name("Archive")),
        definition=action_definition,
        contract=action_contract,
        trace=ResolutionTrace(),
    )
    actor = ActingContext(identifier="actor", authority=frozenset({"store"}))
    proposal = ActionProposal(
        identifier="proposal-store",
        action=resolved,
        arguments=(TextValue(value="content"),),
        actor=actor,
        expected_effects=("one entry is stored",),
    )
    assert proposal.actor is actor

    with pytest.raises(ModelInvariantError, match="acting context identifier"):
        ActingContext(identifier="")
    with pytest.raises(ModelInvariantError, match="frozenset"):
        ActingContext(identifier="actor", authority={"store"})  # type: ignore[arg-type]
    with pytest.raises(ModelInvariantError, match="authority evidence"):
        ActingContext(identifier="actor", authority=frozenset({""}))
    with pytest.raises(ModelInvariantError, match="proposal identifier"):
        ActionProposal(
            identifier="",
            action=resolved,
            arguments=(),
            actor=actor,
            expected_effects=(),
        )
    with pytest.raises(ModelInvariantError, match="arguments"):
        ActionProposal(
            identifier="proposal-store",
            action=resolved,
            arguments=[],  # type: ignore[arg-type]
            actor=actor,
            expected_effects=(),
        )
    with pytest.raises(ModelInvariantError, match="expected effects"):
        ActionProposal(
            identifier="proposal-store",
            action=resolved,
            arguments=(),
            actor=actor,
            expected_effects=[],  # type: ignore[arg-type]
        )
    with pytest.raises(ModelInvariantError, match="missing authority"):
        Denied(
            proposal_id="proposal-store",
            reason="not permitted",
            missing_authority=frozenset(),
        )
    with pytest.raises(ModelInvariantError, match="failed condition"):
        Refused(proposal_id="proposal-store", reason="not ready", failed_conditions=())

    before = TextValue(value="before")
    after = TextValue(value="after")
    assert LocalChange(path=(name("slot"),), before=before, after=after).after is after
    with pytest.raises(ModelInvariantError, match="requires a path"):
        LocalChange(path=(), before=before, after=after)
    with pytest.raises(ModelInvariantError, match="different values"):
        LocalChange(path=(name("slot"),), before=before, after=before)

    change = SystemChange(
        system=name("Archive"),
        description="one entry was stored",
        before_revision=0,
        after_revision=1,
    )
    assert change.after_revision == 1
    with pytest.raises(ModelInvariantError, match="description"):
        SystemChange(
            system=name("Archive"),
            description="",
            before_revision=0,
            after_revision=1,
        )
    with pytest.raises(ModelInvariantError, match="non-negative"):
        SystemChange(
            system=name("Archive"),
            description="changed",
            before_revision=-1,
            after_revision=1,
        )
    with pytest.raises(ModelInvariantError, match="different revisions"):
        SystemChange(
            system=name("Archive"),
            description="changed",
            before_revision=1,
            after_revision=1,
        )


def test_system_state_and_pipeline_records_reject_fabricated_changes() -> None:
    payload = TextValue(value="content")
    delivery = Delivery(identifier="delivery-0001", payload=payload, complete=True)
    state = MessengerState(deliveries=(delivery,), next_receipt=2)
    assert state.deliveries == (delivery,)

    with pytest.raises(ModelInvariantError, match="delivery identifier"):
        Delivery(identifier="", payload=payload, complete=True)
    with pytest.raises(ModelInvariantError, match="completeness"):
        Delivery(identifier="delivery-0001", payload=payload, complete=1)  # type: ignore[arg-type]
    with pytest.raises(ModelInvariantError, match="tuple"):
        MessengerState(deliveries=[delivery])  # type: ignore[arg-type]
    with pytest.raises(ModelInvariantError, match="positive"):
        MessengerState(next_receipt=0)
    with pytest.raises(ModelInvariantError, match="unique"):
        MessengerState(deliveries=(delivery, delivery))

    source = SourceDocument(source_id="test.grim", text="root.inspect()")
    source_artifact = PipelineArtifact(
        stage=StageKind.SOURCE,
        record_type="SourceDocument",
        summary="source received",
    )
    report = PipelineReport(source=source, artifacts=(source_artifact,))
    assert report.completed_stages == (StageKind.SOURCE,)
    with pytest.raises(ModelInvariantError, match="record type"):
        PipelineArtifact(stage=StageKind.SOURCE, record_type="", summary="valid")
    with pytest.raises(ModelInvariantError, match="summary"):
        PipelineArtifact(stage=StageKind.SOURCE, record_type="SourceDocument", summary="")
    with pytest.raises(ModelInvariantError, match="tuple"):
        PipelineReport(source=source, artifacts=[source_artifact])  # type: ignore[arg-type]
    with pytest.raises(ModelInvariantError, match="at most one"):
        PipelineReport(source=source, artifacts=(source_artifact, source_artifact))
    with pytest.raises(ModelInvariantError, match="begin"):
        PipelineReport(
            source=source,
            artifacts=(
                PipelineArtifact(
                    stage=StageKind.PARSED,
                    record_type="FormSyntax",
                    summary="parsed",
                ),
            ),
        )


def test_family_names_do_not_include_omnibus_target_or_outcome() -> None:
    import grimoire.model as model

    assert not hasattr(model, "ResolvedTarget")
    assert not hasattr(model, "Outcome")
    assert ResolvedOperation.__name__ != ResolvedAction.__name__
