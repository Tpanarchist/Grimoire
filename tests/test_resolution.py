from __future__ import annotations

import pytest

from grimoire.model import (
    ActingContext,
    ActionContract,
    ActionProposal,
    ActionSucceeded,
    Admitted,
    ApplicationSyntax,
    Binding,
    CollectionValue,
    ContextDraft,
    CostExplanation,
    DefinitionKind,
    Dependency,
    IntegerValue,
    LogicValue,
    Name,
    ObjectValue,
    OperationContract,
    OperationImplementation,
    Provenance,
    RelationshipCandidate,
    RelationshipOrigin,
    ResolvedAction,
    ResolvedContext,
    ResolvedOperation,
    ResolvedValue,
    ResultCase,
    SemanticDefinition,
    TextValue,
    UpdateSyntax,
    Value,
    ValueKind,
    ValueProduced,
    ValueRequirement,
    create_meaning_key,
)
from grimoire.resolution import (
    ResolutionError,
    ResolvedActionForm,
    ResolvedExpressionForm,
    check_form,
    resolve_application,
    resolve_context,
    resolve_form,
    resolve_location,
    resolve_path,
)
from grimoire.syntax import parse
from grimoire.world import (
    ActionExecution,
    ActionTarget,
    ContextTarget,
    OperationTarget,
    RuntimeWorld,
    StructuralTarget,
    WorldBuilder,
    WorldBuildError,
)


def _definition(name: str, kind: DefinitionKind) -> SemanticDefinition:
    return SemanticDefinition(
        meaning_key=create_meaning_key(namespace="test", name=name),
        kind=kind,
        description=f"test meaning for {name}",
    )


def _origin(detail: str) -> tuple[Provenance, ...]:
    return (
        Provenance(
            origin=RelationshipOrigin.STRUCTURE,
            contributor="test-world",
            detail=detail,
        ),
    )


def _relationship(
    exposed: str,
    definition: SemanticDefinition,
    target_id: str,
    *,
    contract_id: str | None = None,
) -> RelationshipCandidate:
    return RelationshipCandidate(
        exposed_name=Name(text=exposed),
        meaning_key=definition.meaning_key,
        provenance=_origin(exposed),
        target_ids=(target_id,),
        contract_ids=() if contract_id is None else (contract_id,),
    )


def _operation_contract(definition: SemanticDefinition) -> OperationContract:
    dependency = Dependency(
        name=Name(text="comparisons"),
        description="number of comparisons",
        unit="comparisons",
        bounded=True,
    )
    return OperationContract(
        meaning_key=definition.meaning_key,
        receiver=ValueRequirement(
            label=Name(text="receiver"),
            accepted_kinds=frozenset({ValueKind.COLLECTION}),
        ),
        inputs=(
            ValueRequirement(
                label=Name(text="candidate"),
                accepted_kinds=frozenset({ValueKind.TEXT}),
            ),
        ),
        results=(
            ResultCase(
                code=Name(text="produced"),
                description="a logical result",
                value_kind=ValueKind.LOGIC,
            ),
        ),
        dependencies=(dependency,),
    )


def _action_contract(definition: SemanticDefinition) -> ActionContract:
    return ActionContract(
        meaning_key=definition.meaning_key,
        system=Name(text="signal_system"),
        receiver=ValueRequirement(
            label=Name(text="receiver"),
            accepted_kinds=frozenset({ValueKind.OBJECT}),
        ),
        inputs=(
            ValueRequirement(
                label=Name(text="payload"),
                accepted_kinds=frozenset({ValueKind.TEXT}),
            ),
        ),
        results=(
            ResultCase(
                code=Name(text="completed"),
                description="the action completed",
                value_kind=ValueKind.TEXT,
            ),
        ),
        expected_effects=("append one signal",),
    )


def _world() -> RuntimeWorld:
    root_definition = _definition("root-value", DefinitionKind.VALUE)
    slot_definition = _definition("slot-value", DefinitionKind.VALUE)
    probe_definition = _definition("probe-value", DefinitionKind.VALUE)
    device_definition = _definition("device-value", DefinitionKind.VALUE)
    payload_definition = _definition("payload-value", DefinitionKind.VALUE)
    operation_definition = _definition("membership-operation", DefinitionKind.OPERATION)
    action_definition = _definition("emit-action", DefinitionKind.ACTION)
    domain_definition = _definition("domain-context", DefinitionKind.CONTEXT)
    section_definition = _definition("section-context", DefinitionKind.CONTEXT)

    operation_contract = _operation_contract(operation_definition)
    cost = CostExplanation(
        implementation_id="linear-scan-v0",
        dependencies=operation_contract.dependencies,
        summary="bounded by the receiver size",
    )
    implementation = OperationImplementation(
        identifier="linear-scan-v0",
        operation=operation_definition.meaning_key,
        cost=cost,
    )
    action_contract = _action_contract(action_definition)

    def operation_handler(
        receiver: Value,
        arguments: tuple[Value, ...],
        selected: OperationImplementation,
    ) -> ValueProduced:
        assert isinstance(receiver, CollectionValue)
        return ValueProduced(
            value=LogicValue(value=arguments[0] in receiver.items),
            cost=selected.cost,
        )

    def appraise(proposal: ActionProposal, _state: object) -> Admitted:
        return Admitted(proposal_id=proposal.identifier, reason="test authority is present")

    def execute(proposal: ActionProposal, state: object) -> ActionExecution:
        return ActionExecution(
            outcome=ActionSucceeded(
                proposal_id=proposal.identifier,
                reported_value=proposal.arguments[0],
            ),
            system_state=state,
        )

    definitions = (
        root_definition,
        slot_definition,
        probe_definition,
        device_definition,
        payload_definition,
        operation_definition,
        action_definition,
        domain_definition,
        section_definition,
    )
    builder = WorldBuilder()
    for definition in definitions:
        builder.add_definition(definition)

    builder.add_context(
        ContextDraft(
            identifier="root-value-context",
            candidates=(_relationship("slot", slot_definition, "root-slot-field"),),
        )
    )
    builder.add_context(
        ContextDraft(
            identifier="collection-context",
            candidates=(
                _relationship(
                    "includes",
                    operation_definition,
                    "membership-target",
                    contract_id="membership-contract",
                ),
            ),
        )
    )
    builder.add_context(
        ContextDraft(
            identifier="device-context",
            candidates=(
                _relationship(
                    "emit",
                    action_definition,
                    "emit-target",
                    contract_id="emit-contract",
                ),
            ),
        )
    )
    builder.add_context(ContextDraft(identifier="text-context"))
    builder.add_context(
        ContextDraft(
            identifier="domain-context",
            candidates=(_relationship("section", section_definition, "section-target"),),
        )
    )
    builder.add_context(ContextDraft(identifier="section-context"))

    builder.add_structural_target(
        StructuralTarget(
            identifier="root-slot-field",
            field=Name(text="slot"),
            definition=slot_definition,
            next_context_id="collection-context",
        )
    )
    builder.add_context_target(
        ContextTarget(
            identifier="section-target",
            definition=section_definition,
            context_id="section-context",
        )
    )
    builder.add_operation_target(
        OperationTarget(
            identifier="membership-target",
            contract_id="membership-contract",
            definition=operation_definition,
            contract=operation_contract,
            implementation=implementation,
        )
    )
    builder.add_action_target(
        ActionTarget(
            identifier="emit-target",
            contract_id="emit-contract",
            definition=action_definition,
            contract=action_contract,
        )
    )
    builder.register_operation_handler(
        meaning_key=operation_definition.meaning_key,
        handler=operation_handler,
    )
    builder.register_action_handler(
        meaning_key=action_definition.meaning_key,
        appraise=appraise,
        execute=execute,
    )
    builder.add_binding(
        name=Name(text="unit"),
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
        context_id="root-value-context",
    )
    builder.add_binding(
        name=Name(text="probe"),
        value=TextValue(value="glyph"),
        definition=probe_definition,
        context_id="text-context",
    )
    builder.add_binding(
        name=Name(text="device"),
        value=ObjectValue(type_name=Name(text="Device")),
        definition=device_definition,
        context_id="device-context",
    )
    builder.add_binding(
        name=Name(text="payload"),
        value=TextValue(value="hello"),
        definition=payload_definition,
        context_id="text-context",
    )
    builder.add_root_context(
        name=Name(text="domain"),
        definition=domain_definition,
        context_id="domain-context",
    )
    builder.set_actor(ActingContext(identifier="tester", authority=frozenset({"signal"})))
    return builder.build()


def test_application_resolution_is_a_typed_explicit_left_fold() -> None:
    world = _world()
    syntax = parse("unit.slot.includes(probe)")
    assert isinstance(syntax, ApplicationSyntax)

    resolved = resolve_application(syntax, world)

    assert isinstance(resolved.target, ResolvedOperation)
    assert resolved.target.receiver == CollectionValue(items=(TextValue(value="glyph"),))
    assert resolved.arguments == (TextValue(value="glyph"),)
    assert tuple(step.exposed_name.text for step in resolved.trace.steps) == (
        "slot",
        "includes",
    )
    assert tuple(step.context_id for step in resolved.trace.steps) == (
        "root-value-context",
        "collection-context",
    )
    assert all(step.provenance for step in resolved.trace.steps)


def test_plain_action_and_operation_under_do_fail_checking() -> None:
    plain_action = check_form(parse("device.emit(payload)"), _world())
    forced_operation = check_form(parse("do unit.slot.includes(probe)"), _world())

    assert not plain_action.contract.valid
    assert plain_action.contract.reasons == ("an action relationship requires 'do'",)
    assert not forced_operation.contract.valid
    assert forced_operation.contract.reasons == ("a pure operation cannot be invoked with 'do'",)


def test_action_and_expression_forms_remain_statically_distinct() -> None:
    world = _world()

    expression = resolve_form(parse("unit.slot.includes(probe)"), world)
    action = resolve_form(parse("do device.emit(payload)"), world)

    assert isinstance(expression, ResolvedExpressionForm)
    assert isinstance(expression.application.target, ResolvedOperation)
    assert isinstance(action, ResolvedActionForm)
    assert isinstance(action.application.target, ResolvedAction)
    assert check_form(parse("do device.emit(payload)"), world).contract.valid


def test_contract_check_reports_argument_kind_without_executing() -> None:
    checked = check_form(parse("unit.slot.includes(7)"), _world())

    assert not checked.contract.valid
    assert checked.contract.reasons == ("argument 1 requires text; received integer",)


def test_location_resolution_allows_root_creation_but_not_missing_nested_parts() -> None:
    world = _world()
    root_update = parse("result <- unit.slot.includes(probe)")
    nested_update = parse("unit.slot <- unit.slot.includes(probe)")
    missing_update = parse("unit.unknown <- unit.slot.includes(probe)")
    assert isinstance(root_update, UpdateSyntax)
    assert isinstance(nested_update, UpdateSyntax)
    assert isinstance(missing_update, UpdateSyntax)

    root = resolve_location(root_update.location, world)
    nested = resolve_location(nested_update.location, world)

    assert root.current is None
    assert root.definition is None
    assert nested.current == CollectionValue(items=(TextValue(value="glyph"),))
    assert tuple(step.exposed_name.text for step in nested.trace.steps) == ("slot",)
    with pytest.raises(ResolutionError, match="exposes no relationship"):
        resolve_location(missing_update.location, world)


def test_unknown_names_parse_then_fail_during_resolution() -> None:
    syntax = parse("unit.unknown(probe)")
    assert isinstance(syntax, ApplicationSyntax)

    with pytest.raises(ResolutionError, match="exposes no relationship"):
        resolve_application(syntax, _world())


def test_resolved_value_and_context_are_not_interchangeable() -> None:
    world = _world()
    root_update = parse("unit <- unit.slot.includes(probe)")
    context_source = parse("domain.section.unavailable()")
    assert isinstance(root_update, UpdateSyntax)
    assert isinstance(context_source, ApplicationSyntax)

    value = resolve_path(root_update.location, world)
    context_path = type(context_source.path)(
        segments=context_source.path.segments[:2],
        span=context_source.path.span,
    )
    context = resolve_context(context_path, world)

    assert isinstance(value, ResolvedValue)
    assert isinstance(context, ResolvedContext)
    assert context.context.identifier == "section-context"


def test_world_builder_rejects_unlinked_behavior() -> None:
    definition = _definition("unlinked-operation", DefinitionKind.OPERATION)
    builder = (
        WorldBuilder()
        .add_definition(definition)
        .add_context(
            ContextDraft(
                identifier="incomplete-context",
                candidates=(
                    _relationship(
                        "run",
                        definition,
                        "missing-target",
                        contract_id="missing-contract",
                    ),
                ),
            )
        )
    )

    with pytest.raises(WorldBuildError, match="no compatible target"):
        builder.build()


def test_resolution_does_not_treat_object_fields_as_undeclared_relationships() -> None:
    world = _world()
    unit = world.local_state.get("unit")
    assert isinstance(unit, ObjectValue)
    expanded = ObjectValue(
        type_name=unit.type_name,
        fields=(*unit.fields, Binding(name=Name(text="secret"), value=IntegerValue(value=9))),
    )
    changed_world = world.with_local_state(world.local_state.bind(Name(text="unit"), expanded))

    with pytest.raises(ResolutionError, match="exposes no relationship"):
        resolve_application(parse("unit.secret.run()"), changed_world)  # type: ignore[arg-type]
