from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

import pytest

from grimoire.context import finalize_context
from grimoire.model import (
    ActingContext,
    ActionContract,
    ActionProposal,
    ActionSucceeded,
    Admitted,
    ApplicationSyntax,
    Binding,
    CoherentContext,
    CollectionValue,
    ContextDraft,
    CostExplanation,
    DefinitionKind,
    DefinitionRegistry,
    IntegerValue,
    LocalState,
    LogicValue,
    Name,
    ObjectValue,
    OperationContract,
    OperationImplementation,
    Provenance,
    RelationshipCandidate,
    RelationshipOrigin,
    ResolutionTrace,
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
    ResolvedApplication,
    check_application,
    resolve_application,
    resolve_context,
    resolve_location,
    resolve_path,
    resolve_value,
)
from grimoire.syntax import parse
from grimoire.world import (
    ActionExecution,
    ActionTarget,
    ContextTarget,
    OperationTarget,
    RootContextBinding,
    RootValueBinding,
    RuntimeWorld,
    StructuralTarget,
    WorldBuilder,
    WorldBuildError,
    resolved_action_handler,
)


@dataclass(frozen=True, slots=True)
class _Definitions:
    aggregate: SemanticDefinition
    component: SemanticDefinition
    token: SemanticDefinition
    endpoint: SemanticDefinition
    operation: SemanticDefinition
    action: SemanticDefinition
    domain: SemanticDefinition
    sector: SemanticDefinition

    def all(self) -> tuple[SemanticDefinition, ...]:
        return (
            self.aggregate,
            self.component,
            self.token,
            self.endpoint,
            self.operation,
            self.action,
            self.domain,
            self.sector,
        )


def _definition(name: str, kind: DefinitionKind) -> SemanticDefinition:
    return SemanticDefinition(
        meaning_key=create_meaning_key(namespace="kernel-edge", name=name),
        kind=kind,
        description=f"generic {name} meaning",
    )


def _definitions() -> _Definitions:
    return _Definitions(
        aggregate=_definition("aggregate", DefinitionKind.VALUE),
        component=_definition("component", DefinitionKind.VALUE),
        token=_definition("token", DefinitionKind.VALUE),
        endpoint=_definition("endpoint", DefinitionKind.VALUE),
        operation=_definition("calculate", DefinitionKind.OPERATION),
        action=_definition("dispatch", DefinitionKind.ACTION),
        domain=_definition("domain", DefinitionKind.CONTEXT),
        sector=_definition("sector", DefinitionKind.CONTEXT),
    )


def _provenance(detail: str = "declared") -> tuple[Provenance, ...]:
    return (
        Provenance(
            origin=RelationshipOrigin.STRUCTURE,
            contributor="generic-fixture",
            detail=detail,
        ),
    )


def _relationship(
    exposed_name: str,
    definition: SemanticDefinition,
    *target_ids: str,
    contract_ids: tuple[str, ...] = (),
) -> RelationshipCandidate:
    return RelationshipCandidate(
        exposed_name=Name(text=exposed_name),
        meaning_key=definition.meaning_key,
        provenance=_provenance(exposed_name),
        target_ids=target_ids,
        contract_ids=contract_ids,
    )


def _requirement(label: str, *kinds: ValueKind) -> ValueRequirement:
    return ValueRequirement(
        label=Name(text=label),
        accepted_kinds=frozenset(kinds),
    )


def _operation_contract(definition: SemanticDefinition) -> OperationContract:
    return OperationContract(
        meaning_key=definition.meaning_key,
        receiver=_requirement("receiver", ValueKind.COLLECTION),
        inputs=(_requirement("operand", ValueKind.TEXT),),
        results=(
            ResultCase(
                code=Name(text="produced"),
                description="a logical result",
                value_kind=ValueKind.LOGIC,
            ),
        ),
    )


def _implementation(definition: SemanticDefinition) -> OperationImplementation:
    return OperationImplementation(
        identifier="generic-scan-v0",
        operation=definition.meaning_key,
        cost=CostExplanation(
            implementation_id="generic-scan-v0",
            dependencies=(),
            summary="bounded generic scan",
        ),
    )


def _action_contract(definition: SemanticDefinition) -> ActionContract:
    return ActionContract(
        meaning_key=definition.meaning_key,
        system=Name(text="relay"),
        receiver=_requirement("receiver", ValueKind.OBJECT),
        inputs=(_requirement("payload", ValueKind.TEXT),),
        results=(
            ResultCase(
                code=Name(text="completed"),
                description="the dispatch completed",
                value_kind=ValueKind.TEXT,
            ),
        ),
    )


def _operation_handler(
    receiver: Value,
    arguments: tuple[Value, ...],
    selected: OperationImplementation,
) -> ValueProduced:
    assert isinstance(receiver, CollectionValue)
    return ValueProduced(
        value=LogicValue(value=arguments[0] in receiver.items),
        cost=selected.cost,
    )


def _appraise(proposal: ActionProposal, _state: object) -> Admitted:
    return Admitted(proposal_id=proposal.identifier, reason="generic authority is present")


def _execute(proposal: ActionProposal, state: object) -> ActionExecution:
    return ActionExecution(
        outcome=ActionSucceeded(
            proposal_id=proposal.identifier,
            reported_value=proposal.arguments[0],
        ),
        system_state=state,
    )


def _world() -> RuntimeWorld:
    definitions = _definitions()
    operation_contract = _operation_contract(definitions.operation)
    action_contract = _action_contract(definitions.action)
    builder = WorldBuilder()
    for definition in definitions.all():
        builder.add_definition(definition)

    builder.add_context(
        ContextDraft(
            identifier="aggregate-context",
            candidates=(
                _relationship("component", definitions.component, "component-field"),
                _relationship("portal", definitions.sector, "portal-context"),
            ),
        )
    )
    builder.add_context(
        ContextDraft(
            identifier="collection-context",
            candidates=(
                _relationship(
                    "calculate",
                    definitions.operation,
                    "calculate-target",
                    contract_ids=("calculate-contract",),
                ),
            ),
        )
    )
    builder.add_context(
        ContextDraft(
            identifier="endpoint-context",
            candidates=(
                _relationship(
                    "dispatch",
                    definitions.action,
                    "dispatch-target",
                    contract_ids=("dispatch-contract",),
                ),
            ),
        )
    )
    builder.add_context(ContextDraft(identifier="text-context"))
    builder.add_context(
        ContextDraft(
            identifier="domain-context",
            candidates=(_relationship("sector", definitions.sector, "sector-context"),),
        )
    )
    builder.add_context(
        ContextDraft(
            identifier="sector-context",
            candidates=(
                _relationship(
                    "calculate",
                    definitions.operation,
                    "calculate-target",
                    contract_ids=("calculate-contract",),
                ),
            ),
        )
    )
    builder.add_structural_target(
        StructuralTarget(
            identifier="component-field",
            field=Name(text="component"),
            definition=definitions.component,
            next_context_id="collection-context",
        )
    )
    builder.add_context_target(
        ContextTarget(
            identifier="portal-context",
            definition=definitions.sector,
            context_id="sector-context",
        )
    )
    builder.add_context_target(
        ContextTarget(
            identifier="sector-context",
            definition=definitions.sector,
            context_id="sector-context",
        )
    )
    builder.add_operation_target(
        OperationTarget(
            identifier="calculate-target",
            contract_id="calculate-contract",
            definition=definitions.operation,
            contract=operation_contract,
            implementation=_implementation(definitions.operation),
        )
    )
    builder.add_action_target(
        ActionTarget(
            identifier="dispatch-target",
            contract_id="dispatch-contract",
            definition=definitions.action,
            contract=action_contract,
        )
    )
    builder.register_operation_handler(
        meaning_key=definitions.operation.meaning_key,
        handler=_operation_handler,
    )
    builder.register_action_handler(
        meaning_key=definitions.action.meaning_key,
        appraise=_appraise,
        execute=_execute,
    )
    builder.add_binding(
        name=Name(text="aggregate"),
        value=ObjectValue(
            type_name=Name(text="Aggregate"),
            fields=(
                Binding(
                    name=Name(text="component"),
                    value=CollectionValue(items=(TextValue(value="sigil"),)),
                ),
            ),
        ),
        definition=definitions.aggregate,
        context_id="aggregate-context",
    )
    builder.add_binding(
        name=Name(text="token"),
        value=TextValue(value="sigil"),
        definition=definitions.token,
        context_id="text-context",
    )
    builder.add_binding(
        name=Name(text="endpoint"),
        value=ObjectValue(type_name=Name(text="Endpoint")),
        definition=definitions.endpoint,
        context_id="endpoint-context",
    )
    builder.add_root_context(
        name=Name(text="domain"),
        definition=definitions.domain,
        context_id="domain-context",
    )
    return builder.set_actor(ActingContext(identifier="generic-actor")).build()


def _application(source: str) -> ApplicationSyntax:
    syntax = parse(source)
    assert isinstance(syntax, ApplicationSyntax)
    return syntax


def _location(source: str) -> UpdateSyntax:
    syntax = parse(source)
    assert isinstance(syntax, UpdateSyntax)
    return syntax


def _without_local(world: RuntimeWorld, name: str) -> RuntimeWorld:
    return replace(
        world,
        local_state=LocalState(
            bindings=tuple(
                binding for binding in world.local_state.bindings if binding.name.text != name
            )
        ),
    )


def _registered_context(
    identifier: str,
    registry: DefinitionRegistry,
    *relationships: RelationshipCandidate,
) -> CoherentContext:
    result = finalize_context(
        ContextDraft(identifier=identifier, candidates=relationships),
        registry,
    )
    assert isinstance(result, CoherentContext)
    return result


def test_root_and_relationship_target_records_reject_invalid_shapes() -> None:
    definitions = _definitions()
    operation_contract = _operation_contract(definitions.operation)
    action_contract = _action_contract(definitions.action)

    invalid_factories: tuple[Callable[[], object], ...] = (
        lambda: RootValueBinding(
            name=Name(text="root"), definition=definitions.domain, context_id="context"
        ),
        lambda: RootValueBinding(
            name=Name(text="root"), definition=definitions.aggregate, context_id=" "
        ),
        lambda: RootContextBinding(
            name=Name(text="root"), definition=definitions.aggregate, context_id="context"
        ),
        lambda: RootContextBinding(
            name=Name(text="root"), definition=definitions.domain, context_id=""
        ),
        lambda: StructuralTarget(
            identifier=" ",
            field=Name(text="part"),
            definition=definitions.component,
            next_context_id="context",
        ),
        lambda: StructuralTarget(
            identifier="field",
            field=Name(text="part"),
            definition=definitions.domain,
            next_context_id="context",
        ),
        lambda: StructuralTarget(
            identifier="field",
            field=Name(text="part"),
            definition=definitions.component,
            next_context_id=" ",
        ),
        lambda: ContextTarget(identifier="", definition=definitions.sector, context_id="context"),
        lambda: ContextTarget(
            identifier="context-target", definition=definitions.sector, context_id=" "
        ),
        lambda: ContextTarget(
            identifier="context-target",
            definition=definitions.component,
            context_id="context",
        ),
        lambda: OperationTarget(
            identifier="",
            contract_id="contract",
            definition=definitions.operation,
            contract=operation_contract,
            implementation=_implementation(definitions.operation),
        ),
        lambda: OperationTarget(
            identifier="target",
            contract_id=" ",
            definition=definitions.operation,
            contract=operation_contract,
            implementation=_implementation(definitions.operation),
        ),
        lambda: OperationTarget(
            identifier="target",
            contract_id="contract",
            definition=definitions.component,
            contract=operation_contract,
            implementation=_implementation(definitions.operation),
        ),
        lambda: OperationTarget(
            identifier="target",
            contract_id="contract",
            definition=definitions.operation,
            contract=_operation_contract(_definition("other-op", DefinitionKind.OPERATION)),
            implementation=_implementation(definitions.operation),
        ),
        lambda: ActionTarget(
            identifier="",
            contract_id="contract",
            definition=definitions.action,
            contract=action_contract,
        ),
        lambda: ActionTarget(
            identifier="target",
            contract_id=" ",
            definition=definitions.action,
            contract=action_contract,
        ),
        lambda: ActionTarget(
            identifier="target",
            contract_id="contract",
            definition=definitions.component,
            contract=action_contract,
        ),
        lambda: ActionTarget(
            identifier="target",
            contract_id="contract",
            definition=definitions.action,
            contract=_action_contract(_definition("other-action", DefinitionKind.ACTION)),
        ),
    )

    for factory in invalid_factories:
        with pytest.raises(WorldBuildError):
            factory()


def test_builder_rejects_duplicate_context_roots_targets_and_handlers() -> None:
    definitions = _definitions()
    builder = (
        WorldBuilder().add_definition(definitions.aggregate).add_definition(definitions.domain)
    )
    builder.add_context(ContextDraft(identifier="shared-context"))
    with pytest.raises(WorldBuildError, match="duplicate context"):
        builder.add_context(ContextDraft(identifier="shared-context"))

    builder.add_binding(
        name=Name(text="root"),
        value=ObjectValue(type_name=Name(text="Root")),
        definition=definitions.aggregate,
        context_id="shared-context",
    )
    with pytest.raises(WorldBuildError, match="duplicate root"):
        builder.add_root_context(
            name=Name(text="root"),
            definition=definitions.domain,
            context_id="shared-context",
        )

    builder.add_structural_target(
        StructuralTarget(
            identifier="shared-target",
            field=Name(text="part"),
            definition=definitions.aggregate,
            next_context_id="shared-context",
        )
    )
    with pytest.raises(WorldBuildError, match="duplicate relationship target"):
        builder.add_context_target(
            ContextTarget(
                identifier="shared-target",
                definition=definitions.domain,
                context_id="shared-context",
            )
        )

    builder.register_operation_handler(
        meaning_key=definitions.operation.meaning_key,
        handler=_operation_handler,
    )
    with pytest.raises(WorldBuildError, match="duplicate operation handler"):
        builder.register_operation_handler(
            meaning_key=definitions.operation.meaning_key,
            handler=_operation_handler,
        )
    builder.register_action_handler(
        meaning_key=definitions.action.meaning_key,
        appraise=_appraise,
        execute=_execute,
    )
    with pytest.raises(WorldBuildError, match="duplicate action handler"):
        builder.register_action_handler(
            meaning_key=definitions.action.meaning_key,
            appraise=_appraise,
            execute=_execute,
        )


def test_builder_requires_definitions_to_be_registered_before_use() -> None:
    definitions = _definitions()
    attempts: tuple[Callable[[WorldBuilder], object], ...] = (
        lambda builder: builder.add_binding(
            name=Name(text="root"),
            value=ObjectValue(type_name=Name(text="Root")),
            definition=definitions.aggregate,
            context_id="context",
        ),
        lambda builder: builder.add_root_context(
            name=Name(text="domain"),
            definition=definitions.domain,
            context_id="context",
        ),
        lambda builder: builder.add_structural_target(
            StructuralTarget(
                identifier="field",
                field=Name(text="part"),
                definition=definitions.component,
                next_context_id="context",
            )
        ),
        lambda builder: builder.add_context_target(
            ContextTarget(
                identifier="context-target",
                definition=definitions.sector,
                context_id="context",
            )
        ),
        lambda builder: builder.add_operation_target(
            OperationTarget(
                identifier="operation-target",
                contract_id="operation-contract",
                definition=definitions.operation,
                contract=_operation_contract(definitions.operation),
                implementation=_implementation(definitions.operation),
            )
        ),
        lambda builder: builder.add_action_target(
            ActionTarget(
                identifier="action-target",
                contract_id="action-contract",
                definition=definitions.action,
                contract=_action_contract(definitions.action),
            )
        ),
    )

    for attempt in attempts:
        with pytest.raises(WorldBuildError, match="must be registered first"):
            attempt(WorldBuilder())


def test_builder_rejects_context_conflicts_and_missing_contexts() -> None:
    definitions = _definitions()
    conflict = WorldBuilder()
    conflict.add_definition(definitions.component).add_definition(definitions.sector)
    conflict.add_context(
        ContextDraft(
            identifier="conflicted",
            candidates=(
                _relationship("shared", definitions.component, "field"),
                _relationship("shared", definitions.sector, "context"),
            ),
        )
    )
    with pytest.raises(WorldBuildError, match="conflicts"):
        conflict.build()

    missing_root_context = WorldBuilder().add_definition(definitions.aggregate)
    missing_root_context.add_binding(
        name=Name(text="root"),
        value=ObjectValue(type_name=Name(text="Root")),
        definition=definitions.aggregate,
        context_id="unavailable",
    )
    with pytest.raises(WorldBuildError, match="unknown context"):
        missing_root_context.build()

    missing_structural_context = WorldBuilder().add_definition(definitions.component)
    missing_structural_context.add_structural_target(
        StructuralTarget(
            identifier="field",
            field=Name(text="part"),
            definition=definitions.component,
            next_context_id="unavailable",
        )
    )
    with pytest.raises(WorldBuildError, match="unknown context"):
        missing_structural_context.build()

    missing_target_context = WorldBuilder().add_definition(definitions.sector)
    missing_target_context.add_context_target(
        ContextTarget(
            identifier="context-target",
            definition=definitions.sector,
            context_id="unavailable",
        )
    )
    with pytest.raises(WorldBuildError, match="unknown context"):
        missing_target_context.build()


def _single_relationship_builder(
    definition: SemanticDefinition,
    relationship: RelationshipCandidate,
) -> WorldBuilder:
    return (
        WorldBuilder()
        .add_definition(definition)
        .add_context(ContextDraft(identifier="link-context", candidates=(relationship,)))
        .add_context(ContextDraft(identifier="next-context"))
    )


def test_builder_rejects_missing_or_incompatible_relationship_targets() -> None:
    definitions = _definitions()
    missing_cases = (
        (definitions.component, _relationship("field", definitions.component, "missing")),
        (definitions.sector, _relationship("scope", definitions.sector, "missing")),
        (
            definitions.operation,
            _relationship(
                "calculate",
                definitions.operation,
                "missing",
                contract_ids=("operation-contract",),
            ),
        ),
        (
            definitions.action,
            _relationship(
                "dispatch",
                definitions.action,
                "missing",
                contract_ids=("action-contract",),
            ),
        ),
    )
    for definition, relationship in missing_cases:
        with pytest.raises(WorldBuildError, match="no compatible target"):
            _single_relationship_builder(definition, relationship).build()

    unlinked = _single_relationship_builder(
        definitions.component,
        _relationship("field", definitions.component, "field", "missing"),
    )
    unlinked.add_structural_target(
        StructuralTarget(
            identifier="field",
            field=Name(text="field"),
            definition=definitions.component,
            next_context_id="next-context",
        )
    )
    with pytest.raises(WorldBuildError, match="unlinked target"):
        unlinked.build()

    other_value = _definition("other-value", DefinitionKind.VALUE)
    mismatched = _single_relationship_builder(
        definitions.component,
        _relationship("field", definitions.component, "field"),
    ).add_definition(other_value)
    mismatched.add_structural_target(
        StructuralTarget(
            identifier="field",
            field=Name(text="field"),
            definition=other_value,
            next_context_id="next-context",
        )
    )
    with pytest.raises(WorldBuildError, match="meaning does not agree"):
        mismatched.build()

    contracted_value = _single_relationship_builder(
        definitions.component,
        _relationship(
            "field",
            definitions.component,
            "field",
            contract_ids=("not-permitted",),
        ),
    )
    contracted_value.add_structural_target(
        StructuralTarget(
            identifier="field",
            field=Name(text="field"),
            definition=definitions.component,
            next_context_id="next-context",
        )
    )
    with pytest.raises(WorldBuildError, match="cannot reference a contract"):
        contracted_value.build()


def test_builder_rejects_unlinked_contracts_and_missing_handlers() -> None:
    definitions = _definitions()
    operation_contract = _operation_contract(definitions.operation)
    extra_contract = _single_relationship_builder(
        definitions.operation,
        _relationship(
            "calculate",
            definitions.operation,
            "operation-target",
            contract_ids=("operation-contract", "unlinked-contract"),
        ),
    )
    extra_contract.add_operation_target(
        OperationTarget(
            identifier="operation-target",
            contract_id="operation-contract",
            definition=definitions.operation,
            contract=operation_contract,
            implementation=_implementation(definitions.operation),
        )
    )
    extra_contract.register_operation_handler(
        meaning_key=definitions.operation.meaning_key,
        handler=_operation_handler,
    )
    with pytest.raises(WorldBuildError, match="unlinked contract"):
        extra_contract.build()

    missing_operation_handler = _single_relationship_builder(
        definitions.operation,
        _relationship(
            "calculate",
            definitions.operation,
            "operation-target",
            contract_ids=("operation-contract",),
        ),
    )
    missing_operation_handler.add_operation_target(
        OperationTarget(
            identifier="operation-target",
            contract_id="operation-contract",
            definition=definitions.operation,
            contract=operation_contract,
            implementation=_implementation(definitions.operation),
        )
    )
    with pytest.raises(WorldBuildError, match="lacks a handler"):
        missing_operation_handler.build()

    missing_action_handler = _single_relationship_builder(
        definitions.action,
        _relationship(
            "dispatch",
            definitions.action,
            "action-target",
            contract_ids=("action-contract",),
        ),
    )
    missing_action_handler.add_action_target(
        ActionTarget(
            identifier="action-target",
            contract_id="action-contract",
            definition=definitions.action,
            contract=_action_contract(definitions.action),
        )
    )
    with pytest.raises(WorldBuildError, match="lacks a handler"):
        missing_action_handler.build()


def test_builder_accepts_root_contexts_and_context_targets() -> None:
    world = _world()
    application = _application("domain.sector.calculate(token)")
    context_path = replace(
        application.path,
        segments=application.path.segments[:2],
    )

    resolved = resolve_context(context_path, world)

    assert resolved.context.identifier == "sector-context"
    assert world.root("domain") == RootContextBinding(
        name=Name(text="domain"),
        definition=_definitions().domain,
        context_id="domain-context",
    )
    assert world.context_target("sector-context") is not None
    assert world.operation_handler(_definitions().operation.meaning_key) is _operation_handler
    assert world.action_handler(_definitions().action.meaning_key) is not None
    assert (
        world.operation_handler(create_meaning_key(namespace="missing", name="operation")) is None
    )
    assert world.action_handler(create_meaning_key(namespace="missing", name="action")) is None
    assert world.with_system_state("changed").system_state == "changed"


def test_malformed_world_target_validation_reports_lost_definitions() -> None:
    world = _world()
    relationship_key = world.context("aggregate-context").relationships[0].meaning_key  # type: ignore[union-attr]
    malformed = replace(
        world,
        registry=DefinitionRegistry(
            definitions=tuple(
                definition
                for definition in world.registry.definitions
                if definition.meaning_key != relationship_key
            )
        ),
    )

    with pytest.raises(WorldBuildError, match="lost its definition"):
        WorldBuilder._validate_relationship_targets(malformed)


def test_resolution_reports_unknown_or_incomplete_roots_and_contexts() -> None:
    world = _world()
    with pytest.raises(ResolutionError, match="unknown root name"):
        resolve_application(_application("unknown.calculate(token)"), world)

    missing_root_context = replace(
        world,
        contexts=tuple(
            context for context in world.contexts if context.identifier != "aggregate-context"
        ),
    )
    with pytest.raises(ResolutionError, match="semantic context"):
        resolve_application(
            _application("aggregate.component.calculate(token)"),
            missing_root_context,
        )

    with pytest.raises(ResolutionError, match="has no local binding"):
        resolve_application(
            _application("aggregate.component.calculate(token)"),
            _without_local(world, "aggregate"),
        )

    missing_target_context = replace(
        world,
        structural_targets=(
            replace(world.structural_targets[0], next_context_id="unavailable-context"),
        ),
    )
    with pytest.raises(ResolutionError, match="semantic context"):
        resolve_application(
            _application("aggregate.component.calculate(token)"),
            missing_target_context,
        )


def test_resolution_reports_missing_relationship_meanings_and_targets() -> None:
    world = _world()
    operation_key = _definitions().operation.meaning_key
    missing_meaning = replace(
        world,
        registry=DefinitionRegistry(
            definitions=tuple(
                definition
                for definition in world.registry.definitions
                if definition.meaning_key != operation_key
            )
        ),
    )
    with pytest.raises(ResolutionError, match="no registered meaning"):
        resolve_application(
            _application("aggregate.component.calculate(token)"),
            missing_meaning,
        )

    with pytest.raises(ResolutionError, match="value relationship has no linked target"):
        resolve_path(
            _location("aggregate.component <- aggregate.component.calculate(token)").location,
            replace(world, structural_targets=()),
        )

    context_application = _application("domain.sector.calculate(token)")
    context_path = replace(context_application.path, segments=context_application.path.segments[:2])
    with pytest.raises(ResolutionError, match="context relationship has no linked target"):
        resolve_context(context_path, replace(world, context_targets=()))

    with pytest.raises(ResolutionError, match="operation has no linked implementation"):
        resolve_application(
            _application("aggregate.component.calculate(token)"),
            replace(world, operation_targets=()),
        )

    with pytest.raises(ResolutionError, match="action has no linked adapter"):
        resolve_application(
            _application("endpoint.dispatch(token)"),
            replace(world, action_targets=()),
        )


def test_resolution_rejects_invalid_structural_receivers_and_fields() -> None:
    world = _world()
    wrong_receiver = world.with_local_state(
        world.local_state.bind(Name(text="aggregate"), TextValue(value="not structural"))
    )
    with pytest.raises(ResolutionError, match="requires an object receiver"):
        resolve_application(
            _application("aggregate.component.calculate(token)"),
            wrong_receiver,
        )

    missing_field = world.with_local_state(
        world.local_state.bind(
            Name(text="aggregate"),
            ObjectValue(type_name=Name(text="Aggregate")),
        )
    )
    with pytest.raises(ResolutionError, match="declared structural field"):
        resolve_application(
            _application("aggregate.component.calculate(token)"),
            missing_field,
        )

    with pytest.raises(ResolutionError, match="cannot be traversed"):
        resolve_application(
            _application("aggregate.component.calculate.extra(token)"),
            world,
        )


def test_value_context_and_location_resolution_are_statically_distinct() -> None:
    world = _world()
    context_application = _application("domain.sector.calculate(token)")
    context_path = replace(context_application.path, segments=context_application.path.segments[:2])
    value_path = _location("aggregate <- aggregate.component.calculate(token)").location

    assert resolve_value(value_path, world).value == world.local_state.get("aggregate")
    assert resolve_location(value_path, world).current == world.local_state.get("aggregate")
    with pytest.raises(ResolutionError, match="context, not a value"):
        resolve_value(context_path, world)
    with pytest.raises(ResolutionError, match="value, not a context"):
        resolve_context(value_path, world)
    with pytest.raises(ResolutionError, match="not a replaceable location"):
        resolve_location(
            _location("domain <- aggregate.component.calculate(token)").location, world
        )
    with pytest.raises(ResolutionError, match="no current value"):
        resolve_location(
            value_path,
            _without_local(world, "aggregate"),
        )
    with pytest.raises(ResolutionError, match="not a replaceable structural location"):
        resolve_location(
            _location("aggregate.portal <- aggregate.component.calculate(token)").location,
            world,
        )


def test_application_rejects_context_receivers_and_nonbehavior_terminals() -> None:
    world = _world()
    with pytest.raises(ResolutionError, match="requires a value receiver"):
        resolve_application(_application("domain.sector.calculate(token)"), world)
    with pytest.raises(ResolutionError, match="not behavior"):
        resolve_application(_application("aggregate.component()"), world)
    with pytest.raises(ResolutionError, match="not behavior"):
        resolve_application(_application("aggregate.portal()"), world)


def test_arguments_must_be_known_bound_values() -> None:
    world = _world()
    with pytest.raises(ResolutionError, match="unknown argument"):
        resolve_application(
            _application("aggregate.component.calculate(unknown)"),
            world,
        )
    with pytest.raises(ResolutionError, match="context cannot be supplied"):
        resolve_application(
            _application("aggregate.component.calculate(domain)"),
            world,
        )
    with pytest.raises(ResolutionError, match="has no local value"):
        resolve_application(
            _application("aggregate.component.calculate(token)"),
            _without_local(world, "token"),
        )

    integer_argument = resolve_application(
        _application("aggregate.component.calculate(12)"),
        world,
    )
    assert integer_argument.arguments == (IntegerValue(value=12),)


def test_resolved_application_requires_immutable_arguments_and_matching_trace() -> None:
    resolved = resolve_application(
        _application("aggregate.component.calculate(token)"),
        _world(),
    )
    with pytest.raises(TypeError, match="immutable tuple"):
        ResolvedApplication(
            target=resolved.target,
            arguments=list(resolved.arguments),  # type: ignore[arg-type]
            trace=resolved.trace,
        )
    with pytest.raises(ValueError, match="traces must agree"):
        ResolvedApplication(
            target=resolved.target,
            arguments=resolved.arguments,
            trace=ResolutionTrace(),
        )


def test_contract_check_reports_receiver_arity_and_input_failures() -> None:
    resolved = resolve_application(
        _application("aggregate.component.calculate(token)"),
        _world(),
    )
    wrong_receiver = replace(
        resolved,
        target=replace(resolved.target, receiver=IntegerValue(value=3)),
    )
    receiver_check = check_application(wrong_receiver, action_requested=False)
    assert receiver_check.reasons == ("receiver requires collection; received integer",)

    missing_argument = replace(resolved, arguments=())
    arity_check = check_application(missing_argument, action_requested=False)
    assert arity_check.reasons == ("expected 1 arguments; received 0",)

    wrong_input = replace(resolved, arguments=(IntegerValue(value=4),))
    input_check = check_application(wrong_input, action_requested=False)
    assert input_check.reasons == ("argument 1 requires text; received integer",)


def test_resolved_action_handler_rejects_a_malformed_handlerless_world() -> None:
    world = _world()
    resolved = resolve_application(_application("endpoint.dispatch(token)"), world)
    assert resolved.target.definition.kind is DefinitionKind.ACTION

    with pytest.raises(WorldBuildError, match="no registered handler"):
        resolved_action_handler(
            replace(world, action_handlers=()),
            resolved.target,  # type: ignore[arg-type]
        )
