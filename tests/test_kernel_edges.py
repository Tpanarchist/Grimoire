"""Defensive linking tests for the corrected realization-aware world."""

from __future__ import annotations

from dataclasses import replace
from typing import cast

import pytest

from grimoire.boundary import FixtureRequest
from grimoire.fixtures import fixture_registry
from grimoire.model import (
    ActingContext,
    ContextDraft,
    DefinitionKind,
    MeaningKey,
    Name,
    ObservationUnavailable,
    Provenance,
    RelationshipOrigin,
    SemanticDefinition,
    SystemPolicy,
    create_meaning_key,
)
from grimoire.world import (
    ActionExecutor,
    ActionObserver,
    ApplicabilityHandler,
    ContextRealization,
    FixtureBasis,
    HostActionExecution,
    HostActionObservation,
    ObligationEvaluator,
    OperationHandler,
    ResourceEstimator,
    ResultClassifier,
    RootContextBinding,
    RootValueBinding,
    RuntimeWorld,
    WorldBuilder,
    WorldBuildError,
)


def _canonical() -> RuntimeWorld:
    return fixture_registry().load(
        FixtureRequest(fixture="canonical_messenger", fixture_options={})
    )


def _clone_builder(world: RuntimeWorld, *, omit_handler: str | None = None) -> WorldBuilder:
    builder = WorldBuilder()
    for definition in world.registry.definitions:
        builder.add_definition(definition)
    for context in world.contexts:
        builder.add_context(
            ContextDraft(identifier=context.identifier, candidates=context.relationships)
        )
    for operation_contract in world.operation_contracts:
        builder.add_operation_contract(operation_contract)
    for action_contract in world.action_contracts:
        builder.add_action_contract(action_contract)
    for structural in world.structural_realizations:
        builder.add_structural_realization(structural)
    for contextual in world.context_realizations:
        builder.add_context_realization(contextual)
    for operation in world.operation_realizations:
        builder.add_operation_realization(operation)
    for action in world.action_realizations:
        builder.add_action_realization(action)
    for binding in world.applicability_handlers:
        if binding.identifier != omit_handler:
            builder.register_applicability(
                rule_id=binding.identifier,
                handler=cast(ApplicabilityHandler, binding.handler),
            )
    for binding in world.resource_estimators:
        if binding.identifier != omit_handler:
            builder.register_estimator(
                estimator_id=binding.identifier,
                handler=cast(ResourceEstimator, binding.handler),
            )
    for binding in world.operation_handlers:
        if binding.identifier != omit_handler:
            builder.register_operation_handler(
                implementation_id=binding.identifier,
                handler=cast(OperationHandler, binding.handler),
            )
    for binding in world.result_classifiers:
        if binding.identifier != omit_handler:
            builder.register_classifier(
                classifier_id=binding.identifier,
                handler=cast(ResultClassifier, binding.handler),
            )
    for binding in world.obligation_evaluators:
        if binding.identifier != omit_handler:
            builder.register_obligation_evaluator(
                rule_id=binding.identifier,
                handler=cast(ObligationEvaluator, binding.handler),
            )
    for binding in world.action_executors:
        if binding.identifier != omit_handler:
            builder.register_action_executor(
                adapter_id=binding.identifier,
                handler=cast(ActionExecutor, binding.handler),
            )
    for binding in world.action_observers:
        if binding.identifier != omit_handler:
            builder.register_action_observer(
                adapter_id=binding.identifier,
                handler=cast(ActionObserver, binding.handler),
            )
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
    return (
        builder.set_actor(world.acting_context)
        .set_system_state(world.system_state, revision=world.system_revision)
        .set_system_policy(world.system_policy)
        .set_fixture_basis(
            identifier=world.fixture_basis.identifier,
            options_json=world.fixture_basis.options_json,
        )
    )


def test_world_can_be_rebuilt_through_the_same_public_constructors() -> None:
    world = _canonical()
    rebuilt = _clone_builder(world).build()
    assert rebuilt.registry == world.registry
    assert rebuilt.local_state.revision == world.local_state.revision
    assert {item.name: item.value for item in rebuilt.local_state.bindings} == {
        item.name: item.value for item in world.local_state.bindings
    }
    assert rebuilt.contexts == world.contexts
    assert rebuilt.fixture_basis == world.fixture_basis
    assert rebuilt.operation_handler("canonical.collection.contains.linear") is not None
    assert rebuilt.action_executor("canonical.messenger.memory.v1") is not None


def test_world_lookup_and_immutable_transition_surfaces_are_explicit() -> None:
    world = _canonical()
    operation = world.operation_realizations[0]
    action = world.action_realizations[0]
    assert world.realization(operation.identifier) is operation
    assert world.realization(action.identifier) is action
    assert world.realization("missing") is None
    assert world.operation_contract(operation.operation) is not None
    assert world.action_contract(action.action) is not None
    assert world.operation_contract(MeaningKey(value="absent:operation")) is None
    assert world.action_contract(MeaningKey(value="absent:action")) is None
    assert world.context("missing") is None
    assert world.root("not_present") is None
    assert world.applicability_handler("missing") is None
    assert world.resource_estimator("missing") is None
    assert world.estimator("missing") is None
    assert world.operation_handler("missing") is None
    assert world.result_classifier("missing") is None
    assert world.obligation_evaluator("missing") is None
    assert world.action_executor("missing") is None
    assert world.action_observer("missing") is None

    changed = world.with_observed_system(state={"known": True}, revision=4)
    assert changed.system_state == {"known": True}
    assert changed.system_revision == 4
    assert world.system_revision == 0
    assert world.with_local_state(world.local_state) == world


def test_disabling_is_a_visible_trust_change_and_cannot_be_silent_twice() -> None:
    world = _canonical()
    action = world.action_realizations[0]
    contract = world.action_contract(action.action)
    assert contract is not None
    disabled, change = world.disable_realization(
        realization_id=action.identifier,
        system=contract.system,
        basis="observer could not establish reality",
    )
    assert action.identifier in disabled.system_policy.disabled_realizations
    assert disabled.trust_conditions[-1].basis == change.basis
    with pytest.raises(WorldBuildError, match="already disabled"):
        disabled.disable_realization(
            realization_id=action.identifier,
            system=contract.system,
            basis="again",
        )


def test_root_metadata_requires_provenance_and_is_installed_once() -> None:
    world = _canonical()
    definition = world.registry.get(create_meaning_key(namespace="canonical", name="text-value"))
    assert definition is not None
    origin = (
        Provenance(
            origin=RelationshipOrigin.COMPOSITION,
            contributor="tests/new-root",
        ),
    )
    created = world.with_created_root(
        name=Name(text="new_root"),
        definition=definition,
        context_id="canonical.text",
        provenance=origin,
    )
    assert created.root("new_root") is not None
    with pytest.raises(WorldBuildError, match="already has semantic metadata"):
        created.with_created_root(
            name=Name(text="new_root"),
            definition=definition,
            context_id="canonical.text",
            provenance=origin,
        )
    with pytest.raises(WorldBuildError, match="requires provenance"):
        RootValueBinding(
            name=Name(text="bad"),
            definition=definition,
            context_id="canonical.text",
            provenance=(),
        )


def test_fixture_and_host_observation_records_reject_invalid_host_shapes() -> None:
    with pytest.raises(WorldBuildError, match="fixture identifier"):
        FixtureBasis(identifier="", options_json="{}")
    with pytest.raises(WorldBuildError, match="canonical fixture options"):
        FixtureBasis(identifier="fixture", options_json="")
    with pytest.raises(WorldBuildError, match="action adapter"):
        HostActionExecution(adapter_id="", boundary_output=None, resulting_state_hint=None)
    with pytest.raises(WorldBuildError, match="non-negative"):
        HostActionObservation(
            status=ObservationUnavailable(observer_id="observer", reason="unknown"),
            best_system_state=None,
            system_revision=-1,
        )


def test_structural_and_context_realizations_enforce_shared_contract() -> None:
    world = _canonical()
    structural = world.structural_realizations[0]
    with pytest.raises(WorldBuildError, match="meanings must agree"):
        replace(structural, meaning_key=MeaningKey(value="different:meaning"))
    with pytest.raises(WorldBuildError, match="result context"):
        replace(structural, next_context_id="elsewhere")
    with pytest.raises(WorldBuildError, match="estimator"):
        replace(structural, estimator_id="")

    context_contract = replace(
        structural.contract,
        kind=DefinitionKind.CONTEXT,
    )
    contextual = ContextRealization(
        identifier="context.realization",
        meaning_key=context_contract.meaning_key,
        contract=context_contract,
        context_id=context_contract.result_context_id or "canonical.text",
        applicability_rule_id="rule",
        estimator_id="estimate",
    )
    with pytest.raises(WorldBuildError, match="meanings must agree"):
        replace(contextual, meaning_key=MeaningKey(value="other:context"))
    with pytest.raises(WorldBuildError, match="result context"):
        replace(contextual, context_id="elsewhere")


def test_builder_rejects_duplicate_and_unlinked_contributions() -> None:
    world = _canonical()
    builder = _clone_builder(world)
    root = cast(RootValueBinding, world.roots[0])
    value = world.local_state.get(root.name)
    assert value is not None
    with pytest.raises(WorldBuildError, match="duplicate root"):
        builder.add_binding(
            name=root.name,
            value=value,
            definition=root.definition,
            context_id=root.context_id,
            provenance=root.provenance,
        )
    with pytest.raises(WorldBuildError, match="duplicate context"):
        builder.add_context(ContextDraft(identifier=world.contexts[0].identifier))
    with pytest.raises(WorldBuildError, match="duplicate realization"):
        builder.add_structural_realization(world.structural_realizations[0])
    with pytest.raises(WorldBuildError, match="duplicate operation contract"):
        builder.add_operation_contract(world.operation_contracts[0])
    with pytest.raises(WorldBuildError, match="duplicate action contract"):
        builder.add_action_contract(world.action_contracts[0])
    binding = world.operation_handlers[0]
    with pytest.raises(WorldBuildError, match="duplicate handler"):
        builder.register_operation_handler(
            implementation_id=binding.identifier,
            handler=cast(OperationHandler, binding.handler),
        )
    with pytest.raises(WorldBuildError, match="non-negative"):
        builder.set_system_state(None, revision=-1)


@pytest.mark.parametrize(
    "missing, message",
    [
        ("canonical.applicable", "applicability"),
        ("canonical.estimate.contains", "estimator"),
        ("canonical.classify.contains", "classifier"),
        ("canonical.collection.contains.linear", "implementation-ID handler"),
        ("canonical.messenger.memory.v1", "executor"),
        ("canonical.rule.authority", "obligation rule"),
    ],
)
def test_builder_requires_every_named_rule_and_selected_dispatch_boundary(
    missing: str, message: str
) -> None:
    with pytest.raises(WorldBuildError, match=message):
        _clone_builder(_canonical(), omit_handler=missing).build()


def test_builder_rejects_missing_context_and_contract_drift() -> None:
    world = _canonical()
    builder = WorldBuilder()
    definition = world.registry.definitions[0]
    builder.add_definition(definition)
    with pytest.raises(WorldBuildError, match="must be registered"):
        builder.add_binding(
            name=Name(text="value"),
            value=world.local_state.bindings[0].value,
            definition=world.registry.definitions[1],
            context_id="missing",
            provenance=world.roots[0].provenance,
        )

    malformed = _clone_builder(world)
    malformed._context_drafts[0] = ContextDraft(
        identifier=world.contexts[0].identifier,
        candidates=(
            replace(
                world.contexts[0].relationships[0],
                realization_ids=("not.registered",),
            ),
        ),
    )
    with pytest.raises(WorldBuildError, match="unlinked realization"):
        malformed.build()


def test_root_context_kind_and_default_policy_invariants() -> None:
    value_definition = SemanticDefinition(
        meaning_key=create_meaning_key(namespace="test", name="value"),
        kind=DefinitionKind.VALUE,
        description="a value",
    )
    context_definition = SemanticDefinition(
        meaning_key=create_meaning_key(namespace="test", name="context"),
        kind=DefinitionKind.CONTEXT,
        description="a context",
    )
    origin = (Provenance(origin=RelationshipOrigin.COMPOSITION, contributor="tests"),)
    with pytest.raises(WorldBuildError, match="context definition"):
        RootContextBinding(
            name=Name(text="root"),
            definition=value_definition,
            context_id="context",
            provenance=origin,
        )
    with pytest.raises(WorldBuildError, match="value definition"):
        RootValueBinding(
            name=Name(text="root"),
            definition=context_definition,
            context_id="context",
            provenance=origin,
        )
    assert (
        SystemPolicy(
            identifier="policy",
            authority_rule_id="authority",
        ).disabled_realizations
        == frozenset()
    )
    assert ActingContext(identifier="actor").authority == frozenset()
