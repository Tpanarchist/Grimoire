"""Fixture-independent construction of immutable executable worlds.

The world links semantic contexts to explicit target descriptors.  Resolution
never consults Python attributes or mappings: every dotted step must name a
relationship contributed to a finalized context.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace

from grimoire.context import finalize_context
from grimoire.model import (
    ActingContext,
    ActionContract,
    ActionProposal,
    AppraisalJudgment,
    CoherentContext,
    ContextConflict,
    ContextDraft,
    DefinitionKind,
    DefinitionRegistry,
    ExecutionOutcome,
    ExpressionResult,
    LocalState,
    MeaningKey,
    ModelInvariantError,
    Name,
    OperationContract,
    OperationImplementation,
    ResolvedAction,
    SemanticDefinition,
    SystemChange,
    Value,
)


class WorldBuildError(ModelInvariantError):
    """Raised when an executable world cannot be linked coherently."""


@dataclass(frozen=True, slots=True, kw_only=True)
class RootValueBinding:
    """Semantic metadata for one local root value."""

    name: Name
    definition: SemanticDefinition
    context_id: str

    def __post_init__(self) -> None:
        if self.definition.kind is not DefinitionKind.VALUE:
            raise WorldBuildError("a root value requires a value definition")
        if not self.context_id.strip():
            raise WorldBuildError("a root value context identifier cannot be empty")


@dataclass(frozen=True, slots=True, kw_only=True)
class RootContextBinding:
    """A named semantic context available at the root of resolution."""

    name: Name
    definition: SemanticDefinition
    context_id: str

    def __post_init__(self) -> None:
        if self.definition.kind is not DefinitionKind.CONTEXT:
            raise WorldBuildError("a root context requires a context definition")
        if not self.context_id.strip():
            raise WorldBuildError("a root context identifier cannot be empty")


@dataclass(frozen=True, slots=True, kw_only=True)
class StructuralTarget:
    """A declared immutable field reached through a relationship."""

    identifier: str
    field: Name
    definition: SemanticDefinition
    next_context_id: str

    def __post_init__(self) -> None:
        if not self.identifier.strip():
            raise WorldBuildError("a structural target identifier cannot be empty")
        if self.definition.kind is not DefinitionKind.VALUE:
            raise WorldBuildError("a structural target requires a value definition")
        if not self.next_context_id.strip():
            raise WorldBuildError("a structural target context identifier cannot be empty")


@dataclass(frozen=True, slots=True, kw_only=True)
class ContextTarget:
    """A relationship that narrows reasoning to another context."""

    identifier: str
    definition: SemanticDefinition
    context_id: str

    def __post_init__(self) -> None:
        if not self.identifier.strip() or not self.context_id.strip():
            raise WorldBuildError("context target identifiers cannot be empty")
        if self.definition.kind is not DefinitionKind.CONTEXT:
            raise WorldBuildError("a context target requires a context definition")


@dataclass(frozen=True, slots=True, kw_only=True)
class OperationTarget:
    """The contract and implementation selected by a pure relationship."""

    identifier: str
    contract_id: str
    definition: SemanticDefinition
    contract: OperationContract
    implementation: OperationImplementation

    def __post_init__(self) -> None:
        if not self.identifier.strip() or not self.contract_id.strip():
            raise WorldBuildError("operation target identifiers cannot be empty")
        if self.definition.kind is not DefinitionKind.OPERATION:
            raise WorldBuildError("an operation target requires an operation definition")
        meanings = {
            self.definition.meaning_key,
            self.contract.meaning_key,
            self.implementation.operation,
        }
        if len(meanings) != 1:
            raise WorldBuildError("operation target meanings must agree")


@dataclass(frozen=True, slots=True, kw_only=True)
class ActionTarget:
    """The contract selected by an effectful relationship."""

    identifier: str
    contract_id: str
    definition: SemanticDefinition
    contract: ActionContract

    def __post_init__(self) -> None:
        if not self.identifier.strip() or not self.contract_id.strip():
            raise WorldBuildError("action target identifiers cannot be empty")
        if self.definition.kind is not DefinitionKind.ACTION:
            raise WorldBuildError("an action target requires an action definition")
        if self.definition.meaning_key != self.contract.meaning_key:
            raise WorldBuildError("action target meanings must agree")


type RelationshipTarget = StructuralTarget | ContextTarget | OperationTarget | ActionTarget
type OperationHandler = Callable[
    [Value, tuple[Value, ...], OperationImplementation], ExpressionResult
]
type AppraisalHandler = Callable[[ActionProposal, object], AppraisalJudgment]


@dataclass(frozen=True, slots=True, kw_only=True)
class ActionExecution:
    """Host adapter response, preserving outcome and observation separately."""

    outcome: ExecutionOutcome
    system_state: object
    change: SystemChange | None = None


type ExecutionHandler = Callable[[ActionProposal, object], ActionExecution]


@dataclass(frozen=True, slots=True, kw_only=True)
class OperationHandlerBinding:
    meaning_key: MeaningKey
    handler: OperationHandler


@dataclass(frozen=True, slots=True, kw_only=True)
class ActionHandlerBinding:
    meaning_key: MeaningKey
    appraise: AppraisalHandler
    execute: ExecutionHandler


@dataclass(frozen=True, slots=True, kw_only=True)
class RuntimeWorld:
    """A fully linked, immutable semantic environment."""

    registry: DefinitionRegistry
    local_state: LocalState
    roots: tuple[RootValueBinding | RootContextBinding, ...]
    contexts: tuple[CoherentContext, ...]
    structural_targets: tuple[StructuralTarget, ...]
    context_targets: tuple[ContextTarget, ...]
    operation_targets: tuple[OperationTarget, ...]
    action_targets: tuple[ActionTarget, ...]
    operation_handlers: tuple[OperationHandlerBinding, ...] = field(metadata={"serialize": False})
    action_handlers: tuple[ActionHandlerBinding, ...] = field(metadata={"serialize": False})
    acting_context: ActingContext
    system_state: object = None

    def context(self, identifier: str) -> CoherentContext | None:
        return next((item for item in self.contexts if item.identifier == identifier), None)

    def root(self, name: Name | str) -> RootValueBinding | RootContextBinding | None:
        wanted = name.text if isinstance(name, Name) else name
        return next((item for item in self.roots if item.name.text == wanted), None)

    def structural_target(self, identifier: str) -> StructuralTarget | None:
        return next(
            (item for item in self.structural_targets if item.identifier == identifier),
            None,
        )

    def context_target(self, identifier: str) -> ContextTarget | None:
        return next(
            (item for item in self.context_targets if item.identifier == identifier),
            None,
        )

    def operation_target(self, identifier: str) -> OperationTarget | None:
        return next(
            (item for item in self.operation_targets if item.identifier == identifier),
            None,
        )

    def action_target(self, identifier: str) -> ActionTarget | None:
        return next(
            (item for item in self.action_targets if item.identifier == identifier),
            None,
        )

    def operation_handler(self, meaning_key: MeaningKey) -> OperationHandler | None:
        binding = next(
            (item for item in self.operation_handlers if item.meaning_key == meaning_key),
            None,
        )
        return None if binding is None else binding.handler

    def action_handler(self, meaning_key: MeaningKey) -> ActionHandlerBinding | None:
        return next(
            (item for item in self.action_handlers if item.meaning_key == meaning_key),
            None,
        )

    def with_local_state(self, state: LocalState) -> RuntimeWorld:
        return replace(self, local_state=state)

    def with_system_state(self, state: object) -> RuntimeWorld:
        return replace(self, system_state=state)


class WorldBuilder:
    """Checked construction surface shared by every fixture."""

    __slots__ = (
        "_acting_context",
        "_action_handlers",
        "_action_targets",
        "_context_drafts",
        "_context_targets",
        "_local_state",
        "_operation_handlers",
        "_operation_targets",
        "_registry",
        "_roots",
        "_structural_targets",
        "_system_state",
    )

    def __init__(self) -> None:
        self._registry = DefinitionRegistry.empty()
        self._local_state = LocalState()
        self._roots: list[RootValueBinding | RootContextBinding] = []
        self._context_drafts: list[ContextDraft] = []
        self._structural_targets: list[StructuralTarget] = []
        self._context_targets: list[ContextTarget] = []
        self._operation_targets: list[OperationTarget] = []
        self._action_targets: list[ActionTarget] = []
        self._operation_handlers: list[OperationHandlerBinding] = []
        self._action_handlers: list[ActionHandlerBinding] = []
        self._acting_context = ActingContext(identifier="anonymous")
        self._system_state: object = None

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
    ) -> WorldBuilder:
        self._ensure_root_name_available(name)
        self._ensure_registered(definition)
        self._roots.append(
            RootValueBinding(name=name, definition=definition, context_id=context_id)
        )
        self._local_state = self._local_state.bind(name, value)
        return self

    def add_root_context(
        self,
        *,
        name: Name,
        definition: SemanticDefinition,
        context_id: str,
    ) -> WorldBuilder:
        self._ensure_root_name_available(name)
        self._ensure_registered(definition)
        self._roots.append(
            RootContextBinding(name=name, definition=definition, context_id=context_id)
        )
        return self

    def add_structural_target(self, target: StructuralTarget) -> WorldBuilder:
        self._ensure_target_id_available(target.identifier)
        self._ensure_registered(target.definition)
        self._structural_targets.append(target)
        return self

    def add_context_target(self, target: ContextTarget) -> WorldBuilder:
        self._ensure_target_id_available(target.identifier)
        self._ensure_registered(target.definition)
        self._context_targets.append(target)
        return self

    def add_operation_target(self, target: OperationTarget) -> WorldBuilder:
        self._ensure_target_id_available(target.identifier)
        self._ensure_registered(target.definition)
        self._operation_targets.append(target)
        return self

    def add_action_target(self, target: ActionTarget) -> WorldBuilder:
        self._ensure_target_id_available(target.identifier)
        self._ensure_registered(target.definition)
        self._action_targets.append(target)
        return self

    def register_operation_handler(
        self, *, meaning_key: MeaningKey, handler: OperationHandler
    ) -> WorldBuilder:
        if any(item.meaning_key == meaning_key for item in self._operation_handlers):
            raise WorldBuildError(f"duplicate operation handler for {meaning_key}")
        self._operation_handlers.append(
            OperationHandlerBinding(meaning_key=meaning_key, handler=handler)
        )
        return self

    def register_action_handler(
        self,
        *,
        meaning_key: MeaningKey,
        appraise: AppraisalHandler,
        execute: ExecutionHandler,
    ) -> WorldBuilder:
        if any(item.meaning_key == meaning_key for item in self._action_handlers):
            raise WorldBuildError(f"duplicate action handler for {meaning_key}")
        self._action_handlers.append(
            ActionHandlerBinding(
                meaning_key=meaning_key,
                appraise=appraise,
                execute=execute,
            )
        )
        return self

    def set_actor(self, actor: ActingContext) -> WorldBuilder:
        self._acting_context = actor
        return self

    def set_system_state(self, state: object) -> WorldBuilder:
        self._system_state = state
        return self

    def build(self) -> RuntimeWorld:
        contexts = tuple(self._finalize_contexts())
        context_ids = {context.identifier for context in contexts}
        for root in self._roots:
            self._require_context(root.context_id, context_ids)
        for structural_target in self._structural_targets:
            self._require_context(structural_target.next_context_id, context_ids)
        for context_target in self._context_targets:
            self._require_context(context_target.context_id, context_ids)

        world = RuntimeWorld(
            registry=self._registry,
            local_state=self._local_state,
            roots=tuple(sorted(self._roots, key=lambda item: item.name.text)),
            contexts=tuple(sorted(contexts, key=lambda item: item.identifier)),
            structural_targets=tuple(
                sorted(self._structural_targets, key=lambda item: item.identifier)
            ),
            context_targets=tuple(sorted(self._context_targets, key=lambda item: item.identifier)),
            operation_targets=tuple(
                sorted(self._operation_targets, key=lambda item: item.identifier)
            ),
            action_targets=tuple(sorted(self._action_targets, key=lambda item: item.identifier)),
            operation_handlers=tuple(
                sorted(
                    self._operation_handlers,
                    key=lambda item: item.meaning_key.value,
                )
            ),
            action_handlers=tuple(
                sorted(self._action_handlers, key=lambda item: item.meaning_key.value)
            ),
            acting_context=self._acting_context,
            system_state=self._system_state,
        )
        self._validate_relationship_targets(world)
        return world

    def _ensure_registered(self, definition: SemanticDefinition) -> None:
        registered = self._registry.get(definition.meaning_key)
        if registered != definition:
            raise WorldBuildError(f"definition {definition.meaning_key} must be registered first")

    def _ensure_root_name_available(self, name: Name) -> None:
        if any(item.name == name for item in self._roots):
            raise WorldBuildError(f"duplicate root name: {name}")

    def _ensure_target_id_available(self, identifier: str) -> None:
        all_ids = (
            *(item.identifier for item in self._structural_targets),
            *(item.identifier for item in self._context_targets),
            *(item.identifier for item in self._operation_targets),
            *(item.identifier for item in self._action_targets),
        )
        if identifier in all_ids:
            raise WorldBuildError(f"duplicate relationship target: {identifier}")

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
    def _validate_relationship_targets(world: RuntimeWorld) -> None:
        for context in world.contexts:
            for relationship in context.relationships:
                definition = world.registry.get(relationship.meaning_key)
                if definition is None:
                    raise WorldBuildError("coherent relationship lost its definition")
                targets: tuple[RelationshipTarget, ...]
                if definition.kind is DefinitionKind.VALUE:
                    structural_targets = tuple(
                        candidate
                        for identifier in relationship.target_ids
                        for candidate in (world.structural_target(identifier),)
                        if candidate is not None
                    )
                    targets = structural_targets
                elif definition.kind is DefinitionKind.CONTEXT:
                    context_targets = tuple(
                        candidate
                        for identifier in relationship.target_ids
                        for candidate in (world.context_target(identifier),)
                        if candidate is not None
                    )
                    targets = context_targets
                elif definition.kind is DefinitionKind.OPERATION:
                    operation_targets = tuple(
                        candidate
                        for identifier in relationship.target_ids
                        for candidate in (world.operation_target(identifier),)
                        if candidate is not None
                        and candidate.contract_id in relationship.contract_ids
                    )
                    targets = operation_targets
                else:
                    action_targets = tuple(
                        candidate
                        for identifier in relationship.target_ids
                        for candidate in (world.action_target(identifier),)
                        if candidate is not None
                        and candidate.contract_id in relationship.contract_ids
                    )
                    targets = action_targets
                if not targets:
                    raise WorldBuildError(
                        f"relationship {relationship.exposed_name} has no compatible target"
                    )
                if len(targets) != len(relationship.target_ids):
                    raise WorldBuildError(
                        f"relationship {relationship.exposed_name} has an unlinked target"
                    )
                if any(
                    target.definition.meaning_key != relationship.meaning_key for target in targets
                ):
                    raise WorldBuildError("relationship target meaning does not agree")
                if definition.kind in {DefinitionKind.VALUE, DefinitionKind.CONTEXT}:
                    if relationship.contract_ids:
                        raise WorldBuildError(
                            "non-behavior relationship cannot reference a contract"
                        )
                    continue
                linked_contracts = {
                    target.contract_id
                    for target in targets
                    if isinstance(target, (OperationTarget, ActionTarget))
                }
                if linked_contracts != set(relationship.contract_ids):
                    raise WorldBuildError(
                        f"relationship {relationship.exposed_name} has an unlinked contract"
                    )
                if definition.kind is DefinitionKind.OPERATION:
                    if world.operation_handler(definition.meaning_key) is None:
                        raise WorldBuildError(f"operation {definition.meaning_key} lacks a handler")
                elif world.action_handler(definition.meaning_key) is None:
                    raise WorldBuildError(f"action {definition.meaning_key} lacks a handler")


def resolved_action_handler(world: RuntimeWorld, action: ResolvedAction) -> ActionHandlerBinding:
    """Return the checked adapter for an already-resolved action."""

    handler = world.action_handler(action.definition.meaning_key)
    if handler is None:
        raise WorldBuildError("resolved action has no registered handler")
    return handler


__all__ = [
    "ActionExecution",
    "ActionHandlerBinding",
    "ActionTarget",
    "AppraisalHandler",
    "ContextTarget",
    "ExecutionHandler",
    "OperationHandler",
    "OperationHandlerBinding",
    "OperationTarget",
    "RootContextBinding",
    "RootValueBinding",
    "RuntimeWorld",
    "StructuralTarget",
    "WorldBuildError",
    "WorldBuilder",
    "resolved_action_handler",
]
