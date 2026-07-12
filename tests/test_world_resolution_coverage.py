from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from types import SimpleNamespace
from typing import cast

import pytest

import grimoire.planning as planning_module
import grimoire.resolution as resolution_module
import grimoire.world as world_module
from grimoire.boundary import FixtureRequest
from grimoire.context import finalize_context
from grimoire.fixtures import fixture_registry
from grimoire.model import (
    ActionContract,
    ApplicationSyntax,
    CoherentContext,
    ContextDraft,
    DefinitionKind,
    DefinitionRegistry,
    InputObligation,
    IntegerSyntax,
    IntegerValue,
    JudgmentEvidence,
    LocalState,
    MeaningKey,
    Name,
    NameSyntax,
    ObligationConclusion,
    ObligationJudgment,
    ObservationUnavailable,
    PlannedPathStep,
    Provenance,
    RelationshipCandidate,
    RelationshipContract,
    RelationshipOrigin,
    ResolutionTrace,
    ResolvedContext,
    ResolvedInput,
    ResolvedLocation,
    ResolvedValue,
    ResourceEstimate,
    ResultCase,
    ResultKind,
    ResultObligation,
    SemanticDefinition,
    SourcePosition,
    SourceSpan,
    SystemPolicy,
    UnboundLocationAnchor,
    UpdateSyntax,
    ValueKind,
    create_meaning_key,
)
from grimoire.planning import PlanningError, PlanningWorld, plan_location
from grimoire.resolution import (
    ResolutionError,
    ResolvedExpressionForm,
    check_form,
    resolve_application,
    resolve_context,
    resolve_form,
    resolve_location,
    resolve_path,
    resolve_root,
    resolve_value,
)
from grimoire.syntax import parse
from grimoire.world import (
    ContextRealization,
    HostActionObservation,
    RootContextBinding,
    RootValueBinding,
    RuntimeWorld,
    StructuralRealization,
    WorldBuilder,
    WorldBuildError,
)

_PROVENANCE = (
    Provenance(
        origin=RelationshipOrigin.COMPOSITION,
        contributor="tests/world-resolution-coverage",
    ),
)


def _name(text: str) -> Name:
    return Name(text=text)


def _key(text: str) -> MeaningKey:
    return create_meaning_key(namespace="coverage", name=text)


def _definition(text: str, kind: DefinitionKind) -> SemanticDefinition:
    return SemanticDefinition(
        meaning_key=_key(text),
        kind=kind,
        description=f"coverage definition {text}",
    )


def _span(text: str = "x") -> SourceSpan:
    return SourceSpan(
        source_id="<coverage>",
        start=SourcePosition(offset=0, line=1, column=1),
        end=SourcePosition(offset=len(text), line=1, column=len(text) + 1),
    )


def _always_applicable(
    realization: world_module.Realization,
    _receiver: ResolvedValue | ResolvedContext,
    _inputs: tuple[ResolvedInput, ...],
    _state: object,
    _requirements: tuple[str, ...],
) -> tuple[ObligationJudgment, ...]:
    return (
        ObligationJudgment(
            obligation=_key("applicable"),
            rule_id=realization.applicability_rule_id,
            evidence=(JudgmentEvidence(label="test", value="yes"),),
            conclusion=ObligationConclusion.SATISFIED,
            applicable_policy="coverage.policy",
        ),
    )


def _zero_estimator(
    _realization: world_module.Realization,
    _receiver: ResolvedValue | ResolvedContext,
    _inputs: tuple[ResolvedInput, ...],
    _state: object,
) -> tuple[ResourceEstimate, ...]:
    return ()


def _canonical_world() -> RuntimeWorld:
    return fixture_registry().load(
        FixtureRequest(fixture="canonical_messenger", fixture_options={})
    )


def _context_world() -> RuntimeWorld:
    scope = _definition("scope", DefinitionKind.CONTEXT)
    child = _definition("child", DefinitionKind.CONTEXT)
    contract = RelationshipContract(
        meaning_key=child.meaning_key,
        kind=DefinitionKind.CONTEXT,
        receiver=None,
        inputs=(),
        result=None,
        result_context_id="coverage.child",
    )
    candidate = RelationshipCandidate(
        exposed_name=_name("child"),
        meaning_key=child.meaning_key,
        contract=contract,
        provenance=_PROVENANCE,
        realization_ids=("coverage.context.child",),
    )
    builder = WorldBuilder()
    for definition in (scope, child):
        builder.add_definition(definition)
    builder.add_context(ContextDraft(identifier="coverage.scope", candidates=(candidate,)))
    builder.add_context(ContextDraft(identifier="coverage.child"))
    builder.add_root_context(
        name=_name("scope"),
        definition=scope,
        context_id="coverage.scope",
        provenance=_PROVENANCE,
    )
    builder.add_context_realization(
        ContextRealization(
            identifier="coverage.context.child",
            meaning_key=child.meaning_key,
            contract=contract,
            context_id="coverage.child",
            applicability_rule_id="coverage.applicable",
            estimator_id="coverage.estimate.zero",
        )
    )
    builder.register_applicability(
        rule_id="coverage.applicable",
        handler=_always_applicable,
    )
    builder.register_estimator(
        estimator_id="coverage.estimate.zero",
        handler=_zero_estimator,
    )
    builder.set_system_policy(
        SystemPolicy(
            identifier="coverage.policy",
            authority_rule_id="coverage.authority",
        )
    )
    return builder.build()


def _clone_builder(
    world: RuntimeWorld,
    *,
    omit: frozenset[str] = frozenset(),
    contexts: tuple[ContextDraft, ...] | None = None,
) -> WorldBuilder:
    builder = WorldBuilder()
    for definition in world.registry.definitions:
        builder.add_definition(definition)
    drafts = (
        tuple(
            ContextDraft(
                identifier=context.identifier,
                candidates=context.relationships,
            )
            for context in world.contexts
        )
        if contexts is None
        else contexts
    )
    for draft in drafts:
        builder.add_context(draft)
    for root in world.roots:
        if isinstance(root, RootValueBinding):
            value = world.local_state.get(root.name)
            assert value is not None
            builder.add_binding(
                name=root.name,
                value=value,
                definition=root.definition,
                context_id=root.context_id,
                provenance=root.provenance,
            )
        else:
            builder.add_root_context(
                name=root.name,
                definition=root.definition,
                context_id=root.context_id,
                provenance=root.provenance,
            )
    for structural in world.structural_realizations:
        builder.add_structural_realization(structural)
    for contextual in world.context_realizations:
        builder.add_context_realization(contextual)
    for operation_contract in world.operation_contracts:
        if "operation_contract" not in omit:
            builder.add_operation_contract(operation_contract)
    for action_contract in world.action_contracts:
        if "action_contract" not in omit:
            builder.add_action_contract(action_contract)
    for operation in world.operation_realizations:
        builder.add_operation_realization(operation)
    for action in world.action_realizations:
        builder.add_action_realization(action)

    applicability_ids = {item.applicability_rule_id for item in world.structural_realizations}
    applicability_ids.update(item.applicability_rule_id for item in world.context_realizations)
    applicability_ids.update(item.applicability_rule_id for item in world.operation_realizations)
    applicability_ids.update(item.applicability_rule_id for item in world.action_realizations)
    for identifier in applicability_ids:
        applicability = world.applicability_handler(identifier)
        assert applicability is not None
        builder.register_applicability(rule_id=identifier, handler=applicability)
    estimator_ids = {item.estimator_id for item in world.structural_realizations}
    estimator_ids.update(item.estimator_id for item in world.context_realizations)
    estimator_ids.update(item.estimator_id for item in world.operation_realizations)
    estimator_ids.update(item.estimator_id for item in world.action_realizations)
    for identifier in estimator_ids:
        if "action_estimator" in omit and any(
            item.estimator_id == identifier for item in world.action_realizations
        ):
            continue
        estimator = world.resource_estimator(identifier)
        assert estimator is not None
        builder.register_estimator(estimator_id=identifier, handler=estimator)
    for operation in world.operation_realizations:
        operation_handler = world.operation_handler(operation.identifier)
        assert operation_handler is not None
        builder.register_operation_handler(
            implementation_id=operation.identifier,
            handler=operation_handler,
        )
    classifier_ids = {item.classifier_id for item in world.operation_realizations}
    classifier_ids.update(item.classifier_id for item in world.action_realizations)
    for identifier in classifier_ids:
        if "action_classifier" in omit and any(
            item.classifier_id == identifier for item in world.action_realizations
        ):
            continue
        classifier = world.result_classifier(identifier)
        assert classifier is not None
        builder.register_classifier(classifier_id=identifier, handler=classifier)
    rule_ids = {
        obligation.rule_id
        for contract in world.operation_contracts
        for obligation in contract.relationship.conditions
    }
    rule_ids.update(
        obligation.rule_id
        for contract in world.operation_contracts
        for obligation in contract.relationship.authorities
    )
    rule_ids.update(
        obligation.rule_id
        for contract in world.action_contracts
        for obligation in contract.relationship.conditions
    )
    rule_ids.update(
        obligation.rule_id
        for contract in world.action_contracts
        for obligation in contract.relationship.authorities
    )
    for identifier in rule_ids:
        evaluator = world.obligation_evaluator(identifier)
        assert evaluator is not None
        builder.register_obligation_evaluator(rule_id=identifier, handler=evaluator)
    for action in world.action_realizations:
        executor = world.action_executor(action.executor_id)
        observer = world.action_observer(action.observer_id)
        assert executor is not None and observer is not None
        builder.register_action_executor(
            adapter_id=action.executor_id,
            handler=executor,
        )
        if "action_observer" not in omit:
            builder.register_action_observer(
                adapter_id=action.observer_id,
                handler=observer,
            )
    builder.set_actor(world.acting_context)
    builder.set_system_state(world.system_state, revision=world.system_revision)
    builder.set_system_policy(world.system_policy)
    builder.set_fixture_basis(
        identifier=world.fixture_basis.identifier,
        options_json=world.fixture_basis.options_json,
    )
    return builder


@pytest.mark.parametrize(
    "construct",
    [
        lambda: RootContextBinding(
            name=_name("scope"),
            definition=_definition("wrong", DefinitionKind.VALUE),
            context_id="coverage.scope",
            provenance=_PROVENANCE,
        ),
        lambda: RootContextBinding(
            name=_name("scope"),
            definition=_definition("scope", DefinitionKind.CONTEXT),
            context_id=" ",
            provenance=_PROVENANCE,
        ),
        lambda: RootContextBinding(
            name=_name("scope"),
            definition=_definition("scope", DefinitionKind.CONTEXT),
            context_id="coverage.scope",
            provenance=(),
        ),
    ],
)
def test_root_context_binding_rejects_invalid_construction(
    construct: Callable[[], object],
) -> None:
    with pytest.raises(WorldBuildError):
        construct()


def test_realization_and_host_record_constructor_invariants() -> None:
    value = _definition("value", DefinitionKind.VALUE)
    context = _definition("context", DefinitionKind.CONTEXT)
    value_contract = RelationshipContract(
        meaning_key=value.meaning_key,
        kind=DefinitionKind.VALUE,
        receiver=None,
        inputs=(),
        result=None,
        result_context_id="coverage.value",
    )
    context_contract = RelationshipContract(
        meaning_key=context.meaning_key,
        kind=DefinitionKind.CONTEXT,
        receiver=None,
        inputs=(),
        result=None,
        result_context_id="coverage.context",
    )

    with pytest.raises(WorldBuildError, match="value contract"):
        StructuralRealization(
            identifier="coverage.structural",
            meaning_key=context.meaning_key,
            contract=context_contract,
            field=_name("field"),
            next_context_id="coverage.context",
            applicability_rule_id="coverage.applicable",
            estimator_id="coverage.estimator",
        )
    with pytest.raises(WorldBuildError, match="context contract"):
        ContextRealization(
            identifier="coverage.context",
            meaning_key=value.meaning_key,
            contract=value_contract,
            context_id="coverage.value",
            applicability_rule_id="coverage.applicable",
            estimator_id="coverage.estimator",
        )
    with pytest.raises(WorldBuildError, match="non-negative"):
        HostActionObservation(
            status=ObservationUnavailable(
                observer_id="coverage.observer",
                reason="unavailable",
            ),
            best_system_state=None,
            system_revision=-1,
        )
    with pytest.raises(WorldBuildError, match="callable"):
        world_module._HandlerBinding(identifier="coverage.handler", handler=object())
    with pytest.raises(WorldBuildError, match="non-negative"):
        replace(_canonical_world(), system_revision=-1)


def test_context_root_and_context_realization_resolve_without_values() -> None:
    world = _context_world()
    parsed = parse("scope.child(value)")
    assert isinstance(parsed, ApplicationSyntax)
    root_syntax = parsed.path
    root_name = root_syntax.segments[0]

    root = resolve_root(root_name, world)
    path = resolve_path(root_syntax, world)

    assert isinstance(root, ResolvedContext)
    assert isinstance(path, ResolvedContext)
    assert resolve_context(root_syntax, world) == path
    with pytest.raises(ResolutionError, match="not a value"):
        resolve_value(root_syntax, world)
    with pytest.raises(ResolutionError, match="not a replaceable"):
        resolve_location(root_syntax, world)


def test_builder_reports_context_conflicts_and_unknown_contexts() -> None:
    first = _definition("first", DefinitionKind.VALUE)
    second = _definition("second", DefinitionKind.VALUE)
    first_contract = RelationshipContract(
        meaning_key=first.meaning_key,
        kind=DefinitionKind.VALUE,
        receiver=None,
        inputs=(),
        result=None,
        result_context_id="coverage.first",
    )
    second_contract = replace(first_contract, meaning_key=second.meaning_key)
    conflict = WorldBuilder()
    conflict.add_definition(first).add_definition(second)
    conflict.add_context(
        ContextDraft(
            identifier="coverage.conflict",
            candidates=(
                RelationshipCandidate(
                    exposed_name=_name("same"),
                    meaning_key=first.meaning_key,
                    contract=first_contract,
                    provenance=_PROVENANCE,
                    realization_ids=("coverage.first",),
                ),
                RelationshipCandidate(
                    exposed_name=_name("same"),
                    meaning_key=second.meaning_key,
                    contract=second_contract,
                    provenance=_PROVENANCE,
                    realization_ids=("coverage.second",),
                ),
            ),
        )
    )
    with pytest.raises(WorldBuildError, match="conflicts"):
        conflict.build()

    missing = WorldBuilder().add_definition(first)
    missing.add_binding(
        name=_name("value"),
        value=IntegerValue(value=1),
        definition=first,
        context_id="coverage.missing",
        provenance=_PROVENANCE,
    )
    with pytest.raises(WorldBuildError, match="unknown context"):
        missing.build()


@pytest.mark.parametrize(
    ("omit", "message"),
    [
        ("action_estimator", "lacks estimator"),
        ("action_classifier", "lacks classifier"),
        ("action_observer", "lacks observer"),
    ],
)
def test_builder_requires_every_action_handler(omit: str, message: str) -> None:
    builder = _clone_builder(_canonical_world(), omit=frozenset({omit}))

    with pytest.raises(WorldBuildError, match=message):
        builder.build()


@pytest.mark.parametrize(
    ("omit", "message"),
    [
        ("operation_contract", "operation relationship lacks"),
        ("action_contract", "action relationship lacks"),
    ],
)
def test_builder_requires_shared_callable_contracts(omit: str, message: str) -> None:
    builder = _clone_builder(_canonical_world(), omit=frozenset({omit}))

    with pytest.raises(WorldBuildError, match=message):
        builder.build()


def test_builder_detects_unlinked_empty_and_drifting_realizations() -> None:
    world = _canonical_world()
    player = world.context("canonical.player")
    assert player is not None
    relationship = player.relationships[0]

    for changed, message in (
        (replace(relationship, realization_ids=("coverage.missing",)), "unlinked"),
        (replace(relationship, realization_ids=()), "no realizations"),
        (
            replace(
                relationship,
                contract=replace(
                    relationship.contract,
                    result_context_id="canonical.text",
                ),
            ),
            "full relationship contract",
        ),
    ):
        drafts = tuple(
            ContextDraft(
                identifier=context.identifier,
                candidates=(
                    (changed, *context.relationships[1:])
                    if context.identifier == player.identifier
                    else context.relationships
                ),
            )
            for context in world.contexts
        )
        builder = _clone_builder(world, contexts=drafts)
        with pytest.raises(WorldBuildError, match=message):
            builder.build()


def test_world_relationship_validation_detects_registry_loss_and_kind_drift() -> None:
    world = _canonical_world()
    empty_registry = replace(world, registry=DefinitionRegistry.empty())
    with pytest.raises(WorldBuildError, match="lost its definition"):
        WorldBuilder._validate_relationships(empty_registry)

    first = world.registry.definitions[0]
    drifted = replace(
        world,
        registry=DefinitionRegistry(
            definitions=tuple(
                replace(item, kind=DefinitionKind.CONTEXT) if item == first else item
                for item in world.registry.definitions
            )
        ),
    )
    with pytest.raises(WorldBuildError, match="kinds disagree"):
        WorldBuilder._validate_relationships(drifted)


def test_resolution_reports_missing_context_definition_contract_and_result_context() -> None:
    world = _canonical_world()
    application = cast(ApplicationSyntax, parse("player.inventory.contains(key)"))

    class Proxy:
        registry = world.registry
        local_state = world.local_state

        def root(self, name: Name | str) -> object | None:
            return world.root(name)

        def context(self, identifier: str) -> CoherentContext | None:
            if identifier == "canonical.collection":
                return None
            return world.context(identifier)

        def action_contract(self, meaning_key: MeaningKey) -> ActionContract | None:
            return world.action_contract(meaning_key)

    with pytest.raises(ResolutionError, match="unavailable"):
        resolve_application(application, cast(resolution_module.ResolutionWorld, Proxy()))

    inventory = world.context("canonical.player")
    assert inventory is not None
    candidate = next(
        item for item in inventory.relationships if item.exposed_name.text == "inventory"
    )
    no_result = replace(candidate, contract=replace(candidate.contract, result_context_id=None))
    context_result = finalize_context(
        ContextDraft(identifier=inventory.identifier, candidates=(no_result,)),
        world.registry,
    )
    assert isinstance(context_result, CoherentContext)
    context = context_result

    class NoResultProxy(Proxy):
        def context(self, identifier: str) -> CoherentContext | None:
            return context if identifier == "canonical.player" else world.context(identifier)

    with pytest.raises(ResolutionError, match="declare its result context"):
        resolve_application(
            application,
            cast(resolution_module.ResolutionWorld, NoResultProxy()),
        )


def test_resolution_rejects_context_inputs_nonbehavior_and_action_contract_drift() -> None:
    context_world = _context_world()
    scope_syntax = NameSyntax(name=_name("scope"), span=_span("scope"))
    with pytest.raises(ResolutionError, match="cannot be supplied"):
        resolution_module._resolve_argument(scope_syntax, context_world)

    world = _canonical_world()
    nonbehavior = cast(ApplicationSyntax, parse("player.inventory(key)"))
    with pytest.raises(ResolutionError, match="not behavior"):
        resolve_application(nonbehavior, world)

    action = cast(ApplicationSyntax, parse("messenger.send(message)"))

    class MissingActionContract:
        registry = world.registry
        local_state = world.local_state

        def root(self, name: Name | str) -> object | None:
            return world.root(name)

        def context(self, identifier: str) -> CoherentContext | None:
            return world.context(identifier)

        def action_contract(self, _meaning_key: MeaningKey) -> ActionContract | None:
            return None

    with pytest.raises(ResolutionError, match="no matching"):
        resolve_application(
            action,
            cast(resolution_module.ResolutionWorld, MissingActionContract()),
        )


def test_resolved_application_and_input_category_edges() -> None:
    world = _canonical_world()
    resolved = resolve_form(parse("record.at(key)"), world)
    assert isinstance(resolved, ResolvedExpressionForm)
    with pytest.raises(ValueError, match="traces must agree"):
        resolution_module.ResolvedApplication(
            target=resolved.application.target,
            arguments=resolved.application.arguments,
            trace=ResolutionTrace(
                anchor=UnboundLocationAnchor(root_name=_name("x"), source_span=_span())
            ),
        )

    text_definition = next(
        item
        for item in world.registry.definitions
        if item.meaning_key.value == "canonical:text-value"
    )
    named = resolved.application.arguments[0]
    accepted_by_definition = InputObligation(
        meaning_key=_key("definition-input"),
        label=_name("input"),
        accepted_kinds=frozenset(),
        accepted_definitions=frozenset({text_definition.meaning_key}),
    )
    assert resolution_module._input_reason(accepted_by_definition, named, "argument") is None
    rejected = replace(
        accepted_by_definition,
        accepted_definitions=frozenset({_key("other-definition")}),
    )
    assert "requires" in cast(str, resolution_module._input_reason(rejected, named, "argument"))

    literal = IntegerSyntax(value=3, text="3", span=_span("3"))
    resolved_literal = resolution_module._resolve_argument(literal, world)
    assert resolved_literal.literal_text == "3"


def test_nested_value_paths_require_planning_and_value_contexts_are_not_contexts() -> None:
    world = _canonical_world()
    update = parse("player.health <- player.health.subtract(1)")
    assert isinstance(update, UpdateSyntax)
    location = update.location

    with pytest.raises(ResolutionError, match="requires realization planning"):
        resolve_path(location, world)
    with pytest.raises(ResolutionError, match="not a context"):
        resolve_context(location, world)


def test_plan_location_reports_selection_failure_and_defensive_context_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _canonical_world()
    update = parse("player.health <- player.health.subtract(1)")
    assert isinstance(update, UpdateSyntax)
    location = resolve_location(update.location, world)
    disabled = replace(
        world,
        system_policy=replace(
            world.system_policy,
            disabled_realizations=frozenset({"canonical.field.health"}),
        ),
    )
    failed = plan_location(location, cast(PlanningWorld, disabled))
    assert failed.artifact is None
    assert failed.failure is not None

    context_world = _context_world()
    context_application = parse("scope.child(value)")
    assert isinstance(context_application, ApplicationSyntax)
    context = resolve_context(context_application.path, context_world)

    def fake_plan_path(
        **_kwargs: object,
    ) -> tuple[ResolvedContext, tuple[PlannedPathStep, ...], None]:
        return context, (), None

    monkeypatch.setattr(planning_module, "_plan_path", fake_plan_path)
    root = cast(ResolvedValue, location.root)
    defensive = ResolvedLocation(
        path=location.path,
        root=root,
        definition=location.definition,
        trace=location.trace,
    )
    with pytest.raises(PlanningError, match="did not materialize as a value"):
        plan_location(defensive, cast(PlanningWorld, world))


def test_resolution_record_and_root_defensive_invariants(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _canonical_world()
    resolved = resolve_form(parse("record.at(key)"), world)
    assert isinstance(resolved, ResolvedExpressionForm)
    with pytest.raises(TypeError, match="immutable tuple"):
        resolution_module.ResolvedApplication(
            target=resolved.application.target,
            arguments=cast(tuple[ResolvedInput, ...], list(resolved.application.arguments)),
            trace=resolved.application.trace,
        )

    operation_definition = _definition("root-operation", DefinitionKind.OPERATION)

    class OperationRootProxy:
        registry = world.registry
        local_state = world.local_state

        def root(self, _name: Name | str) -> object:
            return SimpleNamespace(
                name=_name_value,
                definition=operation_definition,
                context_id="canonical.text",
                provenance=_PROVENANCE,
            )

        def context(self, identifier: str) -> CoherentContext | None:
            return world.context(identifier)

        def action_contract(self, meaning_key: MeaningKey) -> ActionContract | None:
            return world.action_contract(meaning_key)

    _name_value = _name("strange")
    strange = NameSyntax(name=_name_value, span=_span("strange"))
    with pytest.raises(ResolutionError, match="value or context"):
        resolve_root(
            strange,
            cast(resolution_module.ResolutionWorld, OperationRootProxy()),
        )

    player = world.root("player")
    assert isinstance(player, RootValueBinding)

    class MissingLocalProxy(OperationRootProxy):
        local_state = LocalState()

        def root(self, _name: Name | str) -> RootValueBinding:
            return cast(RootValueBinding, player)

    with pytest.raises(ResolutionError, match="no local binding"):
        resolve_root(
            NameSyntax(name=_name("player"), span=_span("player")),
            cast(resolution_module.ResolutionWorld, MissingLocalProxy()),
        )

    value_definition = _definition("defensive-value", DefinitionKind.VALUE)
    unbound_trace = ResolutionTrace(
        anchor=UnboundLocationAnchor(root_name=_name("x"), source_span=_span())
    )

    def defensive_root(
        _syntax: NameSyntax,
        _world: object,
    ) -> ResolvedValue:
        return ResolvedValue(
            value=IntegerValue(value=1),
            definition=value_definition,
            trace=unbound_trace,
        )

    monkeypatch.setattr(resolution_module, "resolve_root", defensive_root)
    with pytest.raises(AssertionError, match="bound anchor"):
        resolution_module._root_cursor(
            NameSyntax(name=_name("x"), span=_span()),
            world,
        )


def test_resolution_relationship_lookup_and_semantic_category_failures() -> None:
    world = _canonical_world()
    unknown = cast(ApplicationSyntax, parse("player.unknown(key)"))
    with pytest.raises(ResolutionError, match="exposes no relationship"):
        resolve_application(unknown, world)

    class EmptyRegistryProxy:
        registry = DefinitionRegistry.empty()
        local_state = world.local_state

        def root(self, name: Name | str) -> object | None:
            return world.root(name)

        def context(self, identifier: str) -> CoherentContext | None:
            return world.context(identifier)

        def action_contract(self, meaning_key: MeaningKey) -> ActionContract | None:
            return world.action_contract(meaning_key)

    known = cast(ApplicationSyntax, parse("player.inventory.contains(key)"))
    with pytest.raises(ResolutionError, match="no registered meaning"):
        resolve_application(
            known,
            cast(resolution_module.ResolutionWorld, EmptyRegistryProxy()),
        )

    inventory_key = _key("unused")
    inventory_relationship = next(
        relationship
        for relationship in cast(CoherentContext, world.context("canonical.player")).relationships
        if relationship.exposed_name.text == "inventory"
    )
    inventory_key = inventory_relationship.meaning_key
    drifted_registry = DefinitionRegistry(
        definitions=tuple(
            replace(definition, kind=DefinitionKind.CONTEXT)
            if definition.meaning_key == inventory_key
            else definition
            for definition in world.registry.definitions
        )
    )

    class KindDriftProxy(EmptyRegistryProxy):
        registry = drifted_registry

    with pytest.raises(ResolutionError, match="categories disagree"):
        resolve_application(
            known,
            cast(resolution_module.ResolutionWorld, KindDriftProxy()),
        )

    behavior_midpath = cast(
        ApplicationSyntax,
        parse("player.inventory.contains.extra(key)"),
    )
    with pytest.raises(ResolutionError, match="cannot be traversed as context"):
        resolve_application(behavior_midpath, world)


def test_resolution_rejects_structural_traversal_and_application_from_context() -> None:
    world = _context_world()
    scope = cast(RootContextBinding, world.root("scope"))
    value = _definition("context-value", DefinitionKind.VALUE)
    value_contract = RelationshipContract(
        meaning_key=value.meaning_key,
        kind=DefinitionKind.VALUE,
        receiver=None,
        inputs=(),
        result=None,
        result_context_id="coverage.child",
    )
    value_context_result = finalize_context(
        ContextDraft(
            identifier="coverage.scope",
            candidates=(
                RelationshipCandidate(
                    exposed_name=_name("value"),
                    meaning_key=value.meaning_key,
                    contract=value_contract,
                    provenance=_PROVENANCE,
                ),
            ),
        ),
        world.registry.register(value),
    )
    assert isinstance(value_context_result, CoherentContext)
    value_context = value_context_result

    class ValueFromContextProxy:
        registry = world.registry.register(value)
        local_state = world.local_state

        def root(self, _name: Name | str) -> RootContextBinding:
            return scope

        def context(self, identifier: str) -> CoherentContext | None:
            if identifier == "coverage.scope":
                return value_context
            return world.context(identifier)

        def action_contract(self, _meaning_key: MeaningKey) -> ActionContract | None:
            return None

    value_application = cast(ApplicationSyntax, parse("scope.value(x)"))
    with pytest.raises(ResolutionError, match="requires a value receiver"):
        resolve_path(
            value_application.path,
            cast(resolution_module.ResolutionWorld, ValueFromContextProxy()),
        )

    operation = _definition("context-operation", DefinitionKind.OPERATION)
    operation_contract = RelationshipContract(
        meaning_key=operation.meaning_key,
        kind=DefinitionKind.OPERATION,
        receiver=InputObligation(
            meaning_key=_key("context-operation-receiver"),
            label=_name("receiver"),
            accepted_kinds=frozenset({ValueKind.OBJECT}),
        ),
        inputs=(),
        result=ResultObligation(
            meaning_key=_key("context-operation-result"),
            cases=(
                ResultCase(
                    code=_name("produced"),
                    description="a produced object",
                    kind=ResultKind.VALUE,
                    value_kind=ValueKind.OBJECT,
                ),
            ),
        ),
    )
    operation_context_result = finalize_context(
        ContextDraft(
            identifier="coverage.child",
            candidates=(
                RelationshipCandidate(
                    exposed_name=_name("apply"),
                    meaning_key=operation.meaning_key,
                    contract=operation_contract,
                    provenance=_PROVENANCE,
                ),
            ),
        ),
        world.registry.register(operation),
    )
    assert isinstance(operation_context_result, CoherentContext)
    operation_context = operation_context_result

    class OperationFromContextProxy:
        registry = world.registry.register(operation)
        local_state = world.local_state

        def root(self, name: Name | str) -> object | None:
            return world.root(name)

        def context(self, identifier: str) -> CoherentContext | None:
            if identifier == "coverage.child":
                return operation_context
            return world.context(identifier)

        def action_contract(self, _meaning_key: MeaningKey) -> ActionContract | None:
            return None

    contextual_call = cast(ApplicationSyntax, parse("scope.child.apply()"))
    with pytest.raises(ResolutionError, match="requires a value receiver"):
        resolve_application(
            contextual_call,
            cast(resolution_module.ResolutionWorld, OperationFromContextProxy()),
        )


def test_resolution_root_value_and_check_form_edges() -> None:
    world = _canonical_world()
    update = parse("player <- player.health.subtract(1)")
    assert isinstance(update, UpdateSyntax)

    root = resolve_path(update.location, world)
    assert isinstance(root, ResolvedValue)
    assert resolve_value(update.location, world) == root

    missing_arity = check_form(parse("record.at()"), world)
    wrong_kind = check_form(parse("record.at(1)"), world)
    assert not missing_arity.contract.valid
    assert "expected 1 arguments" in missing_arity.contract.reasons[0]
    assert not wrong_kind.contract.valid
    assert "argument 1 requires" in wrong_kind.contract.reasons[0]


def test_resolution_defensive_location_root_category(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _context_world()
    root = resolve_root(
        NameSyntax(name=_name("scope"), span=_span("scope")),
        world,
    )
    assert isinstance(root, ResolvedContext)
    value = _definition("defensive-location", DefinitionKind.VALUE)
    context = cast(CoherentContext, world.context("coverage.child"))
    cursor = resolution_module._Cursor(
        root=root,
        context=context,
        definition=value,
        category=DefinitionKind.VALUE,
        trace=root.trace,
    )
    monkeypatch.setattr(resolution_module, "_semantic_path", lambda *_args: cursor)
    application = cast(ApplicationSyntax, parse("scope.child(value)"))
    with pytest.raises(ResolutionError, match="begin at a value binding"):
        resolve_location(application.path, world)
