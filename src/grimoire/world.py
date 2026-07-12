"""Fixture-independent construction of immutable executable worlds.

Contexts expose meaning and candidate realization identifiers.  This module
links those references and host handlers, but deliberately does not select a
realization.  Selection belongs to :mod:`grimoire.planning` and runtime
dispatch always follows that recorded decision.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import cast

from grimoire.context import finalize_context
from grimoire.model import (
    ActingContext,
    ActionContract,
    ActionProposal,
    ActionRealization,
    CoherentContext,
    ContextConflict,
    ContextDraft,
    DefinitionKind,
    DefinitionRegistry,
    JudgmentEvidence,
    LocalState,
    MeaningKey,
    ModelInvariantError,
    Name,
    ObligationJudgment,
    ObservationStatus,
    OperationContract,
    OperationImplementation,
    Provenance,
    RealizationTrustStatus,
    RelationshipContract,
    ResolvedContext,
    ResolvedInput,
    ResolvedValue,
    ResourceEstimate,
    SemanticDefinition,
    SystemPolicy,
    Value,
    WorldTrustChange,
    WorldTrustCondition,
)


class WorldBuildError(ModelInvariantError):
    """Raised when an executable world cannot be linked coherently."""


def _nonempty(value: str, label: str) -> None:
    if not value or not value.strip():
        raise WorldBuildError(f"{label} cannot be empty")


@dataclass(frozen=True, slots=True, kw_only=True)
class FixtureBasis:
    """Canonical identity needed for reproducible preparation fingerprints."""

    identifier: str
    options_json: str

    def __post_init__(self) -> None:
        _nonempty(self.identifier, "fixture identifier")
        _nonempty(self.options_json, "canonical fixture options")


@dataclass(frozen=True, slots=True, kw_only=True)
class RootValueBinding:
    """Semantic and provenance metadata for one local root value."""

    name: Name
    definition: SemanticDefinition
    context_id: str
    provenance: tuple[Provenance, ...]

    def __post_init__(self) -> None:
        if self.definition.kind is not DefinitionKind.VALUE:
            raise WorldBuildError("a root value requires a value definition")
        _nonempty(self.context_id, "root value context identifier")
        if not self.provenance:
            raise WorldBuildError("a root value requires provenance")


@dataclass(frozen=True, slots=True, kw_only=True)
class RootContextBinding:
    """A named semantic context available at the root of resolution."""

    name: Name
    definition: SemanticDefinition
    context_id: str
    provenance: tuple[Provenance, ...]

    def __post_init__(self) -> None:
        if self.definition.kind is not DefinitionKind.CONTEXT:
            raise WorldBuildError("a root context requires a context definition")
        _nonempty(self.context_id, "root context identifier")
        if not self.provenance:
            raise WorldBuildError("a root context requires provenance")


@dataclass(frozen=True, slots=True, kw_only=True)
class StructuralRealization:
    """One eligible host realization of a structural relationship."""

    identifier: str
    meaning_key: MeaningKey
    contract: RelationshipContract
    field: Name
    next_context_id: str
    applicability_rule_id: str
    estimator_id: str
    guarantees: frozenset[MeaningKey] = frozenset()

    def __post_init__(self) -> None:
        _nonempty(self.identifier, "structural realization identifier")
        _nonempty(self.next_context_id, "structural result context identifier")
        _nonempty(self.applicability_rule_id, "structural applicability rule")
        _nonempty(self.estimator_id, "structural estimator identifier")
        if self.contract.kind is not DefinitionKind.VALUE:
            raise WorldBuildError("a structural realization requires a value contract")
        if self.contract.meaning_key != self.meaning_key:
            raise WorldBuildError("structural realization and contract meanings must agree")
        if self.contract.result_context_id != self.next_context_id:
            raise WorldBuildError("structural realization must agree on result context")


@dataclass(frozen=True, slots=True, kw_only=True)
class ContextRealization:
    """One eligible host realization of a context relationship."""

    identifier: str
    meaning_key: MeaningKey
    contract: RelationshipContract
    context_id: str
    applicability_rule_id: str
    estimator_id: str
    guarantees: frozenset[MeaningKey] = frozenset()

    def __post_init__(self) -> None:
        _nonempty(self.identifier, "context realization identifier")
        _nonempty(self.context_id, "context realization result identifier")
        _nonempty(self.applicability_rule_id, "context applicability rule")
        _nonempty(self.estimator_id, "context estimator identifier")
        if self.contract.kind is not DefinitionKind.CONTEXT:
            raise WorldBuildError("a context realization requires a context contract")
        if self.contract.meaning_key != self.meaning_key:
            raise WorldBuildError("context realization and contract meanings must agree")
        if self.contract.result_context_id != self.context_id:
            raise WorldBuildError("context realization must agree on result context")


type Realization = (
    StructuralRealization | ContextRealization | OperationImplementation | ActionRealization
)
type PlanningReceiver = ResolvedValue | ResolvedContext
type ApplicabilityHandler = Callable[
    [
        Realization,
        PlanningReceiver,
        tuple[ResolvedInput, ...],
        object,
        tuple[str, ...],
    ],
    tuple[ObligationJudgment, ...],
]
type ResourceEstimator = Callable[
    [Realization, PlanningReceiver, tuple[ResolvedInput, ...], object],
    tuple[ResourceEstimate, ...],
]
type OperationHandler = Callable[[Value, tuple[Value, ...]], object]
type ResultClassifier = Callable[[object, str, str | None], object]
type ObligationEvaluator = Callable[[object, ActionProposal, RuntimeWorld], ObligationJudgment]


@dataclass(frozen=True, slots=True, kw_only=True)
class HostActionExecution:
    """Ephemeral host result passed directly to the mandatory observer tail."""

    adapter_id: str
    boundary_output: object = field(repr=False, metadata={"serialize": False})
    resulting_state_hint: object = field(repr=False, metadata={"serialize": False})
    evidence: tuple[JudgmentEvidence, ...] = ()

    def __post_init__(self) -> None:
        _nonempty(self.adapter_id, "action adapter identifier")


@dataclass(frozen=True, slots=True, kw_only=True)
class HostActionObservation:
    """Observer-established account and the best immutable System state known."""

    status: ObservationStatus
    best_system_state: object = field(repr=False, metadata={"serialize": False})
    system_revision: int

    def __post_init__(self) -> None:
        if self.system_revision < 0:
            raise WorldBuildError("observed System revision must be non-negative")


type ActionExecutor = Callable[[ActionProposal, object], HostActionExecution]
type ActionObserver = Callable[[ActionProposal, object, HostActionExecution], HostActionObservation]


@dataclass(frozen=True, slots=True, kw_only=True)
class _HandlerBinding:
    identifier: str
    handler: object = field(repr=False, compare=False, metadata={"serialize": False})

    def __post_init__(self) -> None:
        _nonempty(self.identifier, "handler identifier")
        if not callable(self.handler):
            raise WorldBuildError("registered handlers must be callable")


@dataclass(frozen=True, slots=True, kw_only=True)
class RuntimeWorld:
    """A linked immutable environment; no tuple order selects a realization."""

    registry: DefinitionRegistry
    local_state: LocalState
    roots: tuple[RootValueBinding | RootContextBinding, ...]
    contexts: tuple[CoherentContext, ...]
    structural_realizations: tuple[StructuralRealization, ...]
    context_realizations: tuple[ContextRealization, ...]
    operation_contracts: tuple[OperationContract, ...]
    action_contracts: tuple[ActionContract, ...]
    operation_realizations: tuple[OperationImplementation, ...]
    action_realizations: tuple[ActionRealization, ...]
    applicability_handlers: tuple[_HandlerBinding, ...]
    resource_estimators: tuple[_HandlerBinding, ...]
    operation_handlers: tuple[_HandlerBinding, ...]
    result_classifiers: tuple[_HandlerBinding, ...]
    obligation_evaluators: tuple[_HandlerBinding, ...]
    action_executors: tuple[_HandlerBinding, ...]
    action_observers: tuple[_HandlerBinding, ...]
    acting_context: ActingContext
    system_state: object = field(repr=False, metadata={"serialize": False})
    system_revision: int
    system_policy: SystemPolicy
    trust_conditions: tuple[WorldTrustCondition, ...]
    fixture_basis: FixtureBasis

    def __post_init__(self) -> None:
        if self.system_revision < 0:
            raise WorldBuildError("System revision must be non-negative")

    def context(self, identifier: str) -> CoherentContext | None:
        return next((item for item in self.contexts if item.identifier == identifier), None)

    def root(self, name: Name | str) -> RootValueBinding | RootContextBinding | None:
        wanted = name.text if isinstance(name, Name) else name
        return next((item for item in self.roots if item.name.text == wanted), None)

    def structural_realization(self, identifier: str) -> StructuralRealization | None:
        return _identified(
            self.structural_realizations,
            identifier,
            key=lambda item: item.identifier,
        )

    def context_realization(self, identifier: str) -> ContextRealization | None:
        return _identified(
            self.context_realizations,
            identifier,
            key=lambda item: item.identifier,
        )

    def operation_realization(self, identifier: str) -> OperationImplementation | None:
        return _identified(
            self.operation_realizations,
            identifier,
            key=lambda item: item.identifier,
        )

    def action_realization(self, identifier: str) -> ActionRealization | None:
        return _identified(
            self.action_realizations,
            identifier,
            key=lambda item: item.identifier,
        )

    def realization(self, identifier: str) -> Realization | None:
        return (
            self.structural_realization(identifier)
            or self.context_realization(identifier)
            or self.operation_realization(identifier)
            or self.action_realization(identifier)
        )

    def operation_contract(self, meaning: MeaningKey) -> OperationContract | None:
        return next(
            (item for item in self.operation_contracts if item.meaning_key == meaning), None
        )

    def action_contract(self, meaning: MeaningKey) -> ActionContract | None:
        return next((item for item in self.action_contracts if item.meaning_key == meaning), None)

    def applicability_handler(self, identifier: str) -> ApplicabilityHandler | None:
        return _handler(self.applicability_handlers, identifier)

    def resource_estimator(self, identifier: str) -> ResourceEstimator | None:
        return _handler(self.resource_estimators, identifier)

    def estimator(self, identifier: str) -> ResourceEstimator | None:
        """Planning spelling for the same registered pure estimator."""

        return self.resource_estimator(identifier)

    def operation_handler(self, realization_id: str) -> OperationHandler | None:
        return _handler(self.operation_handlers, realization_id)

    def result_classifier(self, identifier: str) -> ResultClassifier | None:
        return _handler(self.result_classifiers, identifier)

    def obligation_evaluator(self, identifier: str) -> ObligationEvaluator | None:
        return _handler(self.obligation_evaluators, identifier)

    def action_executor(self, adapter_id: str) -> ActionExecutor | None:
        return _handler(self.action_executors, adapter_id)

    def action_observer(self, adapter_id: str) -> ActionObserver | None:
        return _handler(self.action_observers, adapter_id)

    def with_local_state(self, state: LocalState) -> RuntimeWorld:
        return replace(self, local_state=state)

    def with_observed_system(self, *, state: object, revision: int) -> RuntimeWorld:
        return replace(self, system_state=state, system_revision=revision)

    def with_created_root(
        self,
        *,
        name: Name,
        definition: SemanticDefinition,
        context_id: str,
        provenance: tuple[Provenance, ...],
    ) -> RuntimeWorld:
        if self.root(name) is not None:
            raise WorldBuildError(f"root {name} already has semantic metadata")
        root = RootValueBinding(
            name=name,
            definition=definition,
            context_id=context_id,
            provenance=provenance,
        )
        return replace(
            self, roots=tuple(sorted((*self.roots, root), key=lambda item: item.name.text))
        )

    def disable_realization(
        self, *, realization_id: str, system: MeaningKey, basis: str
    ) -> tuple[RuntimeWorld, WorldTrustChange]:
        if realization_id in self.system_policy.disabled_realizations:
            raise WorldBuildError(f"realization {realization_id} is already disabled")
        change = WorldTrustChange(
            affected_system=system,
            realization_id=realization_id,
            previous_status=RealizationTrustStatus.AVAILABLE,
            current_status=RealizationTrustStatus.DISABLED_PENDING_RECONCILIATION,
            basis=basis,
        )
        condition = WorldTrustCondition(
            affected_system=system,
            realization_id=realization_id,
            basis=basis,
        )
        policy = replace(
            self.system_policy,
            disabled_realizations=frozenset(
                (*self.system_policy.disabled_realizations, realization_id)
            ),
        )
        updated = replace(
            self,
            system_policy=policy,
            trust_conditions=(*self.trust_conditions, condition),
        )
        return updated, change


def _identified[T](items: tuple[T, ...], identifier: str, *, key: Callable[[T], str]) -> T | None:
    return next((item for item in items if key(item) == identifier), None)


def _handler[T](bindings: tuple[_HandlerBinding, ...], identifier: str) -> T | None:
    binding = next((item for item in bindings if item.identifier == identifier), None)
    return None if binding is None else cast(T, binding.handler)


class WorldBuilder:
    """Checked construction surface shared by every removable fixture."""

    def __init__(self) -> None:
        self._registry = DefinitionRegistry.empty()
        self._local_state = LocalState()
        self._roots: list[RootValueBinding | RootContextBinding] = []
        self._context_drafts: list[ContextDraft] = []
        self._structural_realizations: list[StructuralRealization] = []
        self._context_realizations: list[ContextRealization] = []
        self._operation_contracts: list[OperationContract] = []
        self._action_contracts: list[ActionContract] = []
        self._operation_realizations: list[OperationImplementation] = []
        self._action_realizations: list[ActionRealization] = []
        self._applicability_handlers: list[_HandlerBinding] = []
        self._resource_estimators: list[_HandlerBinding] = []
        self._operation_handlers: list[_HandlerBinding] = []
        self._result_classifiers: list[_HandlerBinding] = []
        self._obligation_evaluators: list[_HandlerBinding] = []
        self._action_executors: list[_HandlerBinding] = []
        self._action_observers: list[_HandlerBinding] = []
        self._acting_context = ActingContext(identifier="anonymous")
        self._system_state: object = None
        self._system_revision = 0
        self._system_policy = SystemPolicy(
            identifier="grimoire.default.policy",
            authority_rule_id="grimoire.default.authority",
        )
        self._fixture_basis = FixtureBasis(identifier="anonymous", options_json="{}")

    def add_definition(self, definition: SemanticDefinition) -> WorldBuilder:
        self._registry = self._registry.register(definition)
        return self

    def add_context(self, draft: ContextDraft) -> WorldBuilder:
        if any(item.identifier == draft.identifier for item in self._context_drafts):
            raise WorldBuildError(f"duplicate context identifier: {draft.identifier}")
        self._context_drafts.append(draft)
        return self

    def add_binding(
        self,
        *,
        name: Name,
        value: Value,
        definition: SemanticDefinition,
        context_id: str,
        provenance: tuple[Provenance, ...],
    ) -> WorldBuilder:
        self._ensure_root_name_available(name)
        self._ensure_registered(definition)
        self._roots.append(
            RootValueBinding(
                name=name,
                definition=definition,
                context_id=context_id,
                provenance=provenance,
            )
        )
        self._local_state = self._local_state.bind(name, value)
        return self

    def add_root_context(
        self,
        *,
        name: Name,
        definition: SemanticDefinition,
        context_id: str,
        provenance: tuple[Provenance, ...],
    ) -> WorldBuilder:
        self._ensure_root_name_available(name)
        self._ensure_registered(definition)
        self._roots.append(
            RootContextBinding(
                name=name,
                definition=definition,
                context_id=context_id,
                provenance=provenance,
            )
        )
        return self

    def add_structural_realization(self, realization: StructuralRealization) -> WorldBuilder:
        self._ensure_realization_id_available(realization.identifier)
        self._structural_realizations.append(realization)
        return self

    def add_context_realization(self, realization: ContextRealization) -> WorldBuilder:
        self._ensure_realization_id_available(realization.identifier)
        self._context_realizations.append(realization)
        return self

    def add_operation_contract(self, contract: OperationContract) -> WorldBuilder:
        if any(item.meaning_key == contract.meaning_key for item in self._operation_contracts):
            raise WorldBuildError(f"duplicate operation contract for {contract.meaning_key}")
        self._operation_contracts.append(contract)
        return self

    def add_action_contract(self, contract: ActionContract) -> WorldBuilder:
        if any(item.meaning_key == contract.meaning_key for item in self._action_contracts):
            raise WorldBuildError(f"duplicate action contract for {contract.meaning_key}")
        self._action_contracts.append(contract)
        return self

    def add_operation_realization(self, realization: OperationImplementation) -> WorldBuilder:
        self._ensure_realization_id_available(realization.identifier)
        self._operation_realizations.append(realization)
        return self

    def add_action_realization(self, realization: ActionRealization) -> WorldBuilder:
        self._ensure_realization_id_available(realization.identifier)
        self._action_realizations.append(realization)
        return self

    def register_applicability(
        self, *, rule_id: str, handler: ApplicabilityHandler
    ) -> WorldBuilder:
        self._register(self._applicability_handlers, rule_id, handler)
        return self

    def register_estimator(self, *, estimator_id: str, handler: ResourceEstimator) -> WorldBuilder:
        self._register(self._resource_estimators, estimator_id, handler)
        return self

    def register_operation_handler(
        self, *, implementation_id: str, handler: OperationHandler
    ) -> WorldBuilder:
        self._register(self._operation_handlers, implementation_id, handler)
        return self

    def register_classifier(self, *, classifier_id: str, handler: ResultClassifier) -> WorldBuilder:
        self._register(self._result_classifiers, classifier_id, handler)
        return self

    def register_obligation_evaluator(
        self, *, rule_id: str, handler: ObligationEvaluator
    ) -> WorldBuilder:
        self._register(self._obligation_evaluators, rule_id, handler)
        return self

    def register_action_executor(self, *, adapter_id: str, handler: ActionExecutor) -> WorldBuilder:
        self._register(self._action_executors, adapter_id, handler)
        return self

    def register_action_observer(self, *, adapter_id: str, handler: ActionObserver) -> WorldBuilder:
        self._register(self._action_observers, adapter_id, handler)
        return self

    def register_action_adapter(
        self,
        *,
        adapter_id: str,
        execute: ActionExecutor,
        observe: ActionObserver,
    ) -> WorldBuilder:
        return self.register_action_executor(
            adapter_id=adapter_id, handler=execute
        ).register_action_observer(adapter_id=adapter_id, handler=observe)

    def set_actor(self, actor: ActingContext) -> WorldBuilder:
        self._acting_context = actor
        return self

    def set_system_state(self, state: object, *, revision: int = 0) -> WorldBuilder:
        if revision < 0:
            raise WorldBuildError("System revision must be non-negative")
        self._system_state = state
        self._system_revision = revision
        return self

    def set_system_policy(self, policy: SystemPolicy) -> WorldBuilder:
        self._system_policy = policy
        return self

    def set_fixture_basis(self, *, identifier: str, options_json: str) -> WorldBuilder:
        self._fixture_basis = FixtureBasis(identifier=identifier, options_json=options_json)
        return self

    def build(self) -> RuntimeWorld:
        contexts = tuple(self._finalize_contexts())
        context_ids = {context.identifier for context in contexts}
        for root in self._roots:
            self._require_context(root.context_id, context_ids)
        for structural in self._structural_realizations:
            self._require_context(structural.next_context_id, context_ids)
        for contextual in self._context_realizations:
            self._require_context(contextual.context_id, context_ids)

        world = RuntimeWorld(
            registry=self._registry,
            local_state=self._local_state,
            roots=tuple(sorted(self._roots, key=lambda item: item.name.text)),
            contexts=tuple(sorted(contexts, key=lambda item: item.identifier)),
            structural_realizations=_sorted(
                self._structural_realizations, key=lambda item: item.identifier
            ),
            context_realizations=_sorted(
                self._context_realizations, key=lambda item: item.identifier
            ),
            operation_contracts=tuple(
                sorted(self._operation_contracts, key=lambda item: item.meaning_key.value)
            ),
            action_contracts=tuple(
                sorted(self._action_contracts, key=lambda item: item.meaning_key.value)
            ),
            operation_realizations=_sorted(
                self._operation_realizations, key=lambda item: item.identifier
            ),
            action_realizations=_sorted(
                self._action_realizations, key=lambda item: item.identifier
            ),
            applicability_handlers=_sorted(
                self._applicability_handlers, key=lambda item: item.identifier
            ),
            resource_estimators=_sorted(
                self._resource_estimators, key=lambda item: item.identifier
            ),
            operation_handlers=_sorted(self._operation_handlers, key=lambda item: item.identifier),
            result_classifiers=_sorted(self._result_classifiers, key=lambda item: item.identifier),
            obligation_evaluators=_sorted(
                self._obligation_evaluators, key=lambda item: item.identifier
            ),
            action_executors=_sorted(self._action_executors, key=lambda item: item.identifier),
            action_observers=_sorted(self._action_observers, key=lambda item: item.identifier),
            acting_context=self._acting_context,
            system_state=self._system_state,
            system_revision=self._system_revision,
            system_policy=self._system_policy,
            trust_conditions=(),
            fixture_basis=self._fixture_basis,
        )
        self._validate_relationships(world)
        self._validate_handlers(world)
        return world

    def _ensure_registered(self, definition: SemanticDefinition) -> None:
        if self._registry.get(definition.meaning_key) != definition:
            raise WorldBuildError(f"definition {definition.meaning_key} must be registered first")

    def _ensure_root_name_available(self, name: Name) -> None:
        if any(item.name == name for item in self._roots):
            raise WorldBuildError(f"duplicate root name: {name}")

    def _ensure_realization_id_available(self, identifier: str) -> None:
        if any(item.identifier == identifier for item in self._all_realizations()):
            raise WorldBuildError(f"duplicate realization identifier: {identifier}")

    def _all_realizations(self) -> tuple[Realization, ...]:
        return (
            *self._structural_realizations,
            *self._context_realizations,
            *self._operation_realizations,
            *self._action_realizations,
        )

    @staticmethod
    def _register(bindings: list[_HandlerBinding], identifier: str, handler: object) -> None:
        if any(item.identifier == identifier for item in bindings):
            raise WorldBuildError(f"duplicate handler identifier: {identifier}")
        bindings.append(_HandlerBinding(identifier=identifier, handler=handler))

    def _finalize_contexts(self) -> list[CoherentContext]:
        finalized: list[CoherentContext] = []
        for draft in self._context_drafts:
            result = finalize_context(draft, self._registry)
            if isinstance(result, ContextConflict):
                raise WorldBuildError(
                    f"context {result.context_id} conflicts at {result.exposed_name}"
                )
            finalized.append(result)
        return finalized

    @staticmethod
    def _require_context(identifier: str, available: set[str]) -> None:
        if identifier not in available:
            raise WorldBuildError(f"unknown context identifier: {identifier}")

    @staticmethod
    def _validate_relationships(world: RuntimeWorld) -> None:
        for context in world.contexts:
            for relationship in context.relationships:
                definition = world.registry.get(relationship.meaning_key)
                if definition is None:
                    raise WorldBuildError("coherent relationship lost its definition")
                if definition.kind is not relationship.contract.kind:
                    raise WorldBuildError("relationship definition and contract kinds disagree")
                realizations = tuple(
                    realization
                    for identifier in relationship.realization_ids
                    for realization in (world.realization(identifier),)
                    if realization is not None
                )
                if len(realizations) != len(relationship.realization_ids):
                    raise WorldBuildError(
                        f"relationship {relationship.exposed_name} has an unlinked realization"
                    )
                if not realizations:
                    raise WorldBuildError(
                        f"relationship {relationship.exposed_name} has no realizations"
                    )
                for realization in realizations:
                    meaning, realization_contract = _realization_semantics(realization)
                    if (
                        meaning != relationship.meaning_key
                        or realization_contract != relationship.contract
                    ):
                        raise WorldBuildError(
                            "realizations sharing a meaning must agree on the full relationship contract"
                        )
                if definition.kind is DefinitionKind.OPERATION:
                    operation_contract = world.operation_contract(definition.meaning_key)
                    if (
                        operation_contract is None
                        or operation_contract.relationship != relationship.contract
                    ):
                        raise WorldBuildError("operation relationship lacks its shared contract")
                elif definition.kind is DefinitionKind.ACTION:
                    action_contract = world.action_contract(definition.meaning_key)
                    if (
                        action_contract is None
                        or action_contract.relationship != relationship.contract
                    ):
                        raise WorldBuildError("action relationship lacks its shared contract")

    @staticmethod
    def _validate_handlers(world: RuntimeWorld) -> None:
        realizations: tuple[Realization, ...] = (
            *world.structural_realizations,
            *world.context_realizations,
            *world.operation_realizations,
            *world.action_realizations,
        )
        for realization in realizations:
            if world.applicability_handler(realization.applicability_rule_id) is None:
                raise WorldBuildError(
                    f"realization {realization.identifier} lacks applicability handler"
                )
        for realization in world.operation_realizations:
            if world.resource_estimator(realization.estimator_id) is None:
                raise WorldBuildError(f"operation {realization.identifier} lacks estimator")
            if world.result_classifier(realization.classifier_id) is None:
                raise WorldBuildError(f"operation {realization.identifier} lacks classifier")
            if world.operation_handler(realization.identifier) is None:
                raise WorldBuildError(
                    f"operation {realization.identifier} lacks implementation-ID handler"
                )
        for realization in world.action_realizations:
            if world.resource_estimator(realization.estimator_id) is None:
                raise WorldBuildError(f"action {realization.identifier} lacks estimator")
            if world.result_classifier(realization.classifier_id) is None:
                raise WorldBuildError(f"action {realization.identifier} lacks classifier")
            if world.action_executor(realization.executor_id) is None:
                raise WorldBuildError(f"action {realization.identifier} lacks executor")
            if world.action_observer(realization.observer_id) is None:
                raise WorldBuildError(f"action {realization.identifier} lacks observer")
        operation_condition_rules = {
            obligation.rule_id
            for contract in world.operation_contracts
            for obligation in contract.relationship.conditions
        }
        operation_authority_rules = {
            obligation.rule_id
            for contract in world.operation_contracts
            for obligation in contract.relationship.authorities
        }
        action_condition_rules = {
            obligation.rule_id
            for contract in world.action_contracts
            for obligation in contract.relationship.conditions
        }
        action_authority_rules = {
            obligation.rule_id
            for contract in world.action_contracts
            for obligation in contract.relationship.authorities
        }
        rules = (
            operation_condition_rules
            | operation_authority_rules
            | action_condition_rules
            | action_authority_rules
        )
        for rule_id in rules:
            if world.obligation_evaluator(rule_id) is None:
                raise WorldBuildError(f"contract obligation rule {rule_id} lacks evaluator")


def _sorted[T](items: list[T], *, key: Callable[[T], str]) -> tuple[T, ...]:
    return tuple(sorted(items, key=key))


def _realization_semantics(
    realization: Realization,
) -> tuple[MeaningKey, RelationshipContract]:
    if isinstance(realization, (StructuralRealization, ContextRealization)):
        return realization.meaning_key, realization.contract
    if isinstance(realization, OperationImplementation):
        return realization.operation, realization.contract
    return realization.action, realization.contract


__all__ = [
    "ActionExecutor",
    "ActionObserver",
    "ApplicabilityHandler",
    "ContextRealization",
    "FixtureBasis",
    "HostActionExecution",
    "HostActionObservation",
    "ObligationEvaluator",
    "OperationHandler",
    "Realization",
    "ResourceEstimator",
    "ResultClassifier",
    "RootContextBinding",
    "RootValueBinding",
    "RuntimeWorld",
    "StructuralRealization",
    "WorldBuildError",
    "WorldBuilder",
]
