"""Immutable host records for Grimoire's V0 semantic kernel.

The classes in this module are deliberately plain records.  They preserve the
distinctions made by the language charter without borrowing Python attribute
lookup, exceptions, or mutation as Grimoire semantics.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from enum import StrEnum


class ModelInvariantError(ValueError):
    """Raised when a trusted semantic record would violate an invariant."""


class DefinitionConflictError(ModelInvariantError):
    """Raised when one meaning key is assigned incompatible definitions."""


_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


def _nonempty(value: str, field: str) -> None:
    if not value or not value.strip():
        raise ModelInvariantError(f"{field} must not be empty")


def _identifier(value: str, field: str) -> None:
    if _IDENTIFIER.fullmatch(value) is None:
        raise ModelInvariantError(f"{field} is not a V0 identifier: {value!r}")
    if value == "do":
        raise ModelInvariantError("'do' is reserved and cannot be a name")


def _tuple(value: object, field: str) -> None:
    if not isinstance(value, tuple):
        raise ModelInvariantError(f"{field} must be an immutable tuple")


def _frozenset(value: object, field: str) -> None:
    if not isinstance(value, frozenset):
        raise ModelInvariantError(f"{field} must be an immutable frozenset")


def _canonical_json(value: str, field: str) -> None:
    _nonempty(value, field)
    try:
        decoded = json.loads(value)
    except (json.JSONDecodeError, TypeError) as error:
        raise ModelInvariantError(f"{field} must be valid JSON") from error
    canonical = json.dumps(decoded, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    if canonical != value:
        raise ModelInvariantError(f"{field} must use canonical tagged JSON")


@dataclass(frozen=True, slots=True, kw_only=True)
class SourceDocument:
    source_id: str
    text: str

    def __post_init__(self) -> None:
        _nonempty(self.source_id, "source_id")


@dataclass(frozen=True, slots=True, kw_only=True, order=True)
class SourcePosition:
    offset: int
    line: int
    column: int

    def __post_init__(self) -> None:
        if self.offset < 0:
            raise ModelInvariantError("source offset must be non-negative")
        if self.line < 1 or self.column < 1:
            raise ModelInvariantError("source line and column are one-based")


@dataclass(frozen=True, slots=True, kw_only=True)
class SourceSpan:
    source_id: str
    start: SourcePosition
    end: SourcePosition

    def __post_init__(self) -> None:
        _nonempty(self.source_id, "source_id")
        if self.end.offset < self.start.offset:
            raise ModelInvariantError("source span end precedes its start")
        if self.end.line < self.start.line:
            raise ModelInvariantError("source span end line precedes its start")
        if self.end.line == self.start.line and self.end.column < self.start.column:
            raise ModelInvariantError("source span end column precedes its start")

    def contains(self, other: SourceSpan) -> bool:
        return (
            self.source_id == other.source_id
            and self.start.offset <= other.start.offset
            and other.end.offset <= self.end.offset
        )


@dataclass(frozen=True, slots=True, kw_only=True, order=True)
class Name:
    text: str

    def __post_init__(self) -> None:
        _identifier(self.text, "name")

    def __str__(self) -> str:
        return self.text


@dataclass(frozen=True, slots=True, kw_only=True)
class NameSyntax:
    name: Name
    span: SourceSpan


@dataclass(frozen=True, slots=True, kw_only=True)
class IntegerSyntax:
    value: int
    text: str
    span: SourceSpan

    def __post_init__(self) -> None:
        if isinstance(self.value, bool) or self.value < 0:
            raise ModelInvariantError("V0 integer syntax must be unsigned")
        if not self.text or not self.text.isascii() or not self.text.isdigit():
            raise ModelInvariantError("integer source text must be unsigned ASCII digits")
        if int(self.text) != self.value:
            raise ModelInvariantError("integer value must agree with its source text")


type ArgumentSyntax = NameSyntax | IntegerSyntax


@dataclass(frozen=True, slots=True, kw_only=True)
class PathSyntax:
    segments: tuple[NameSyntax, ...]
    span: SourceSpan

    def __post_init__(self) -> None:
        _tuple(self.segments, "path segments")
        if not self.segments:
            raise ModelInvariantError("a path must contain at least one segment")
        if any(not self.span.contains(segment.span) for segment in self.segments):
            raise ModelInvariantError("every path segment must lie within its span")
        if any(
            left.span.end.offset > right.span.start.offset
            for left, right in zip(self.segments, self.segments[1:], strict=False)
        ):
            raise ModelInvariantError("path segments must be source ordered")


@dataclass(frozen=True, slots=True, kw_only=True)
class ApplicationSyntax:
    path: PathSyntax
    arguments: tuple[ArgumentSyntax, ...]
    span: SourceSpan

    def __post_init__(self) -> None:
        _tuple(self.arguments, "application arguments")
        if len(self.path.segments) < 2:
            raise ModelInvariantError("an application path requires at least one dot")
        if not self.span.contains(self.path.span):
            raise ModelInvariantError("application path must lie within its span")
        if any(not self.span.contains(argument.span) for argument in self.arguments):
            raise ModelInvariantError("application arguments must lie within its span")


@dataclass(frozen=True, slots=True, kw_only=True)
class ActionSyntax:
    application: ApplicationSyntax
    span: SourceSpan

    def __post_init__(self) -> None:
        if not self.span.contains(self.application.span):
            raise ModelInvariantError("action application must lie within its span")


@dataclass(frozen=True, slots=True, kw_only=True)
class UpdateSyntax:
    location: PathSyntax
    value: ApplicationSyntax | ActionSyntax
    span: SourceSpan

    def __post_init__(self) -> None:
        if not self.span.contains(self.location.span) or not self.span.contains(self.value.span):
            raise ModelInvariantError("update parts must lie within its span")
        if self.location.span.end.offset > self.value.span.start.offset:
            raise ModelInvariantError("update location must precede its right side")


type FormSyntax = ApplicationSyntax | ActionSyntax | UpdateSyntax


class ValueKind(StrEnum):
    LOGIC = "logic"
    INTEGER = "integer"
    TEXT = "text"
    OBJECT = "object"
    COLLECTION = "collection"
    MAP = "map"


@dataclass(frozen=True, slots=True, kw_only=True)
class LogicValue:
    value: bool

    def __post_init__(self) -> None:
        if not isinstance(self.value, bool):
            raise ModelInvariantError("logic value must contain a bool")

    @property
    def kind(self) -> ValueKind:
        return ValueKind.LOGIC


@dataclass(frozen=True, slots=True, kw_only=True)
class IntegerValue:
    value: int

    def __post_init__(self) -> None:
        if isinstance(self.value, bool) or not isinstance(self.value, int):
            raise ModelInvariantError("integer value must contain an int")

    @property
    def kind(self) -> ValueKind:
        return ValueKind.INTEGER


@dataclass(frozen=True, slots=True, kw_only=True)
class TextValue:
    value: str

    @property
    def kind(self) -> ValueKind:
        return ValueKind.TEXT


@dataclass(frozen=True, slots=True, kw_only=True)
class ObjectValue:
    type_name: Name
    fields: tuple[Binding, ...] = ()

    def __post_init__(self) -> None:
        _tuple(self.fields, "object fields")
        names = tuple(field.name for field in self.fields)
        if len(names) != len(set(names)):
            raise ModelInvariantError("object field names must be unique")

    @property
    def kind(self) -> ValueKind:
        return ValueKind.OBJECT

    def field(self, name: Name | str) -> Value | None:
        wanted = name.text if isinstance(name, Name) else name
        return next(
            (binding.value for binding in self.fields if binding.name.text == wanted),
            None,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class CollectionValue:
    items: tuple[Value, ...]

    def __post_init__(self) -> None:
        _tuple(self.items, "collection items")

    @property
    def kind(self) -> ValueKind:
        return ValueKind.COLLECTION


@dataclass(frozen=True, slots=True, kw_only=True)
class MapValue:
    entries: tuple[tuple[TextValue, Value], ...]

    def __post_init__(self) -> None:
        _tuple(self.entries, "map entries")
        if any(not isinstance(entry, tuple) or len(entry) != 2 for entry in self.entries):
            raise ModelInvariantError("each map entry must be an immutable pair")
        keys = tuple(key.value for key, _ in self.entries)
        if len(keys) != len(set(keys)):
            raise ModelInvariantError("map keys must be unique")

    @property
    def kind(self) -> ValueKind:
        return ValueKind.MAP

    def at(self, key: TextValue | str) -> Value | None:
        wanted = key.value if isinstance(key, TextValue) else key
        return next((value for entry, value in self.entries if entry.value == wanted), None)


type Value = LogicValue | IntegerValue | TextValue | ObjectValue | CollectionValue | MapValue


@dataclass(frozen=True, slots=True, kw_only=True)
class Binding:
    name: Name
    value: Value


@dataclass(frozen=True, slots=True, kw_only=True)
class LocalState:
    bindings: tuple[Binding, ...] = ()
    revision: int = 0

    def __post_init__(self) -> None:
        _tuple(self.bindings, "local bindings")
        names = tuple(binding.name for binding in self.bindings)
        if len(names) != len(set(names)):
            raise ModelInvariantError("local binding names must be unique")
        if self.revision < 0:
            raise ModelInvariantError("local state revision must be non-negative")

    def get(self, name: Name | str) -> Value | None:
        wanted = name.text if isinstance(name, Name) else name
        return next(
            (binding.value for binding in self.bindings if binding.name.text == wanted),
            None,
        )

    def bind(self, name: Name, value: Value) -> LocalState:
        if self.get(name) == value:
            return self
        replacement = Binding(name=name, value=value)
        updated = tuple(
            replacement if binding.name == name else binding for binding in self.bindings
        )
        if self.get(name) is None:
            updated += (replacement,)
        return LocalState(bindings=updated, revision=self.revision + 1)


@dataclass(frozen=True, slots=True, kw_only=True, order=True)
class MeaningKey:
    value: str

    def __post_init__(self) -> None:
        _nonempty(self.value, "meaning key")
        if any(character.isspace() for character in self.value):
            raise ModelInvariantError("meaning keys cannot contain whitespace")

    def __str__(self) -> str:
        return self.value


def create_meaning_key(*, namespace: str, name: str) -> MeaningKey:
    """Create an opaque semantic identity through a Grimoire-owned constructor."""

    _nonempty(namespace, "meaning namespace")
    _nonempty(name, "meaning name")
    return MeaningKey(value=f"{namespace}:{name}")


class DefinitionKind(StrEnum):
    VALUE = "value"
    CONTEXT = "context"
    OPERATION = "operation"
    ACTION = "action"


@dataclass(frozen=True, slots=True, kw_only=True)
class SemanticDefinition:
    meaning_key: MeaningKey
    kind: DefinitionKind
    description: str
    signature: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _nonempty(self.description, "semantic definition description")
        _tuple(self.signature, "semantic definition signature")
        if any(not item or not item.strip() for item in self.signature):
            raise ModelInvariantError("semantic signature entries must not be empty")


@dataclass(frozen=True, slots=True, kw_only=True)
class DefinitionRegistry:
    definitions: tuple[SemanticDefinition, ...] = ()

    def __post_init__(self) -> None:
        _tuple(self.definitions, "semantic definitions")
        keys = tuple(definition.meaning_key for definition in self.definitions)
        if len(keys) != len(set(keys)):
            raise DefinitionConflictError("definition registry contains duplicate keys")

    @classmethod
    def empty(cls) -> DefinitionRegistry:
        return cls()

    def register(self, definition: SemanticDefinition) -> DefinitionRegistry:
        existing = self.get(definition.meaning_key)
        if existing is not None:
            if existing != definition:
                raise DefinitionConflictError(
                    f"meaning key {definition.meaning_key} has incompatible definitions"
                )
            return self
        return DefinitionRegistry(
            definitions=tuple(
                sorted(
                    (*self.definitions, definition),
                    key=lambda item: item.meaning_key.value,
                )
            )
        )

    def get(self, meaning_key: MeaningKey) -> SemanticDefinition | None:
        return next(
            (
                definition
                for definition in self.definitions
                if definition.meaning_key == meaning_key
            ),
            None,
        )


class RelationshipOrigin(StrEnum):
    STRUCTURE = "structure"
    ROLE = "role"
    COMPOSITION = "composition"
    SYSTEM = "system"


@dataclass(frozen=True, slots=True, kw_only=True, order=True)
class Provenance:
    origin: RelationshipOrigin
    contributor: str
    detail: str = ""

    def __post_init__(self) -> None:
        _nonempty(self.contributor, "provenance contributor")


@dataclass(frozen=True, slots=True, kw_only=True)
class RelationshipCandidate:
    exposed_name: Name
    meaning_key: MeaningKey
    contract: RelationshipContract
    provenance: tuple[Provenance, ...]
    realization_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _tuple(self.provenance, "relationship provenance")
        _tuple(self.realization_ids, "relationship realization ids")
        if not self.provenance:
            raise ModelInvariantError("a relationship requires provenance")
        if self.contract.meaning_key != self.meaning_key:
            raise ModelInvariantError("relationship and contract meanings must agree")
        if any(not identifier.strip() for identifier in self.realization_ids):
            raise ModelInvariantError("relationship references must not be empty")
        object.__setattr__(self, "provenance", tuple(sorted(set(self.provenance))))
        object.__setattr__(self, "realization_ids", tuple(sorted(set(self.realization_ids))))


@dataclass(frozen=True, slots=True, kw_only=True)
class ContextDraft:
    identifier: str
    candidates: tuple[RelationshipCandidate, ...] = ()

    def __post_init__(self) -> None:
        _nonempty(self.identifier, "context identifier")
        _tuple(self.candidates, "context candidates")


@dataclass(frozen=True, slots=True, kw_only=True)
class ContextConflict:
    context_id: str
    exposed_name: Name
    meaning_keys: tuple[MeaningKey, ...]
    provenance: tuple[Provenance, ...]

    def __post_init__(self) -> None:
        _nonempty(self.context_id, "context identifier")
        _tuple(self.meaning_keys, "conflicting meaning keys")
        _tuple(self.provenance, "conflicting provenance")
        if len(set(self.meaning_keys)) < 2:
            raise ModelInvariantError("a context conflict requires distinct meanings")
        object.__setattr__(self, "meaning_keys", tuple(sorted(set(self.meaning_keys))))
        object.__setattr__(self, "provenance", tuple(sorted(set(self.provenance))))


@dataclass(frozen=True, slots=True, kw_only=True, init=False)
class CoherentContext:
    identifier: str
    relationships: tuple[RelationshipCandidate, ...]

    def resolve(self, name: Name | str) -> RelationshipCandidate | None:
        wanted = name.text if isinstance(name, Name) else name
        return next(
            (
                relationship
                for relationship in self.relationships
                if relationship.exposed_name.text == wanted
            ),
            None,
        )


def _new_coherent_context(
    *, identifier: str, relationships: tuple[RelationshipCandidate, ...]
) -> CoherentContext:
    """Internal checked construction used only by context finalization."""

    _nonempty(identifier, "context identifier")
    _tuple(relationships, "coherent relationships")
    names = tuple(relationship.exposed_name for relationship in relationships)
    if len(names) != len(set(names)):
        raise ModelInvariantError("a coherent context cannot expose duplicate names")
    instance = object.__new__(CoherentContext)
    object.__setattr__(instance, "identifier", identifier)
    object.__setattr__(
        instance,
        "relationships",
        tuple(sorted(relationships, key=lambda item: item.exposed_name.text)),
    )
    return instance


@dataclass(frozen=True, slots=True, kw_only=True)
class ValueRequirement:
    """Host convenience for constructing structured input obligations."""

    label: Name
    accepted_kinds: frozenset[ValueKind]

    def __post_init__(self) -> None:
        _frozenset(self.accepted_kinds, "accepted value kinds")
        if not self.accepted_kinds:
            raise ModelInvariantError("a value requirement must accept at least one kind")


class ResultKind(StrEnum):
    """The closed families that a semantic contract may declare."""

    VALUE = "value"
    ABSENCE = "absence"
    INVALID_INPUT = "invalid_input"
    ACTION_SUCCESS = "action_success"
    OPERATIONAL_FAILURE = "operational_failure"
    PARTIAL_COMPLETION = "partial_completion"


@dataclass(frozen=True, slots=True, kw_only=True)
class ResultCase:
    code: Name
    description: str
    kind: ResultKind
    value_kind: ValueKind | None = None
    value_definition: MeaningKey | None = None

    def __post_init__(self) -> None:
        _nonempty(self.description, "result case description")
        permits_value = self.kind in {ResultKind.VALUE, ResultKind.ACTION_SUCCESS}
        if not permits_value and (self.value_kind is not None or self.value_definition is not None):
            raise ModelInvariantError("this result family cannot admit a value")
        if (
            self.kind is ResultKind.VALUE
            and self.value_kind is None
            and self.value_definition is None
        ):
            raise ModelInvariantError("a value result requires a value kind or definition")


@dataclass(frozen=True, slots=True, kw_only=True)
class InputObligation:
    meaning_key: MeaningKey
    label: Name
    accepted_kinds: frozenset[ValueKind]
    accepted_definitions: frozenset[MeaningKey] = frozenset()

    def __post_init__(self) -> None:
        _frozenset(self.accepted_kinds, "accepted input value kinds")
        _frozenset(self.accepted_definitions, "accepted input definitions")
        if not self.accepted_kinds and not self.accepted_definitions:
            raise ModelInvariantError("an input obligation must accept a kind or definition")


@dataclass(frozen=True, slots=True, kw_only=True)
class ResultObligation:
    meaning_key: MeaningKey
    cases: tuple[ResultCase, ...]

    def __post_init__(self) -> None:
        _tuple(self.cases, "result obligation cases")
        if not self.cases:
            raise ModelInvariantError("a result obligation requires at least one case")
        codes = tuple(case.code for case in self.cases)
        if len(codes) != len(set(codes)):
            raise ModelInvariantError("result obligation case codes must be unique")


@dataclass(frozen=True, slots=True, kw_only=True)
class ConditionObligation:
    meaning_key: MeaningKey
    label: Name
    rule_id: str

    def __post_init__(self) -> None:
        _nonempty(self.rule_id, "condition rule identifier")


@dataclass(frozen=True, slots=True, kw_only=True)
class AuthorityObligation:
    meaning_key: MeaningKey
    label: Name
    authority: str
    rule_id: str

    def __post_init__(self) -> None:
        _nonempty(self.authority, "authority evidence name")
        _nonempty(self.rule_id, "authority rule identifier")


@dataclass(frozen=True, slots=True, kw_only=True)
class EffectObligation:
    meaning_key: MeaningKey
    label: Name
    system: MeaningKey
    effect: MeaningKey


@dataclass(frozen=True, slots=True, kw_only=True, order=True)
class Dependency:
    name: Name
    description: str
    unit: str | None = None
    bounded: bool | None = None

    def __post_init__(self) -> None:
        _nonempty(self.description, "dependency description")
        if self.unit is not None:
            _nonempty(self.unit, "dependency unit")


@dataclass(frozen=True, slots=True, kw_only=True)
class ResourceObligation:
    meaning_key: MeaningKey
    dependency: Dependency


@dataclass(frozen=True, slots=True, kw_only=True)
class GuaranteeObligation:
    meaning_key: MeaningKey
    label: Name
    guarantee: MeaningKey


type ContractObligation = (
    InputObligation
    | ResultObligation
    | ConditionObligation
    | AuthorityObligation
    | EffectObligation
    | ResourceObligation
    | GuaranteeObligation
)


@dataclass(frozen=True, slots=True, kw_only=True)
class RelationshipContract:
    """A serializable semantic claim shared by every realization of a meaning."""

    meaning_key: MeaningKey
    kind: DefinitionKind
    receiver: InputObligation | None
    inputs: tuple[InputObligation, ...]
    result: ResultObligation | None
    conditions: tuple[ConditionObligation, ...] = ()
    authorities: tuple[AuthorityObligation, ...] = ()
    effects: tuple[EffectObligation, ...] = ()
    resources: tuple[ResourceObligation, ...] = ()
    guarantees: tuple[GuaranteeObligation, ...] = ()
    result_context_id: str | None = None

    def __post_init__(self) -> None:
        for value, label in (
            (self.inputs, "contract inputs"),
            (self.conditions, "contract conditions"),
            (self.authorities, "contract authorities"),
            (self.effects, "contract effects"),
            (self.resources, "contract resources"),
            (self.guarantees, "contract guarantees"),
        ):
            _tuple(value, label)
        if self.kind in {DefinitionKind.OPERATION, DefinitionKind.ACTION} and (
            self.receiver is None or self.result is None
        ):
            raise ModelInvariantError(
                "callable relationships require receiver and result obligations"
            )
        if self.kind is DefinitionKind.OPERATION and (self.authorities or self.effects):
            raise ModelInvariantError(
                "a pure operation cannot declare authority or effect obligations"
            )
        if self.result_context_id is not None:
            _nonempty(self.result_context_id, "result context identifier")


@dataclass(frozen=True, slots=True, kw_only=True)
class OperationContract:
    relationship: RelationshipContract

    def __post_init__(self) -> None:
        if self.relationship.kind is not DefinitionKind.OPERATION:
            raise ModelInvariantError("an operation contract requires an operation relationship")

    @property
    def meaning_key(self) -> MeaningKey:
        return self.relationship.meaning_key

    @property
    def receiver(self) -> InputObligation:
        assert self.relationship.receiver is not None
        return self.relationship.receiver

    @property
    def inputs(self) -> tuple[InputObligation, ...]:
        return self.relationship.inputs

    @property
    def results(self) -> tuple[ResultCase, ...]:
        assert self.relationship.result is not None
        return self.relationship.result.cases

    @property
    def dependencies(self) -> tuple[Dependency, ...]:
        return tuple(item.dependency for item in self.relationship.resources)


@dataclass(frozen=True, slots=True, kw_only=True)
class CostExplanation:
    implementation_id: str
    dependencies: tuple[Dependency, ...]
    summary: str

    def __post_init__(self) -> None:
        _nonempty(self.implementation_id, "implementation identifier")
        _tuple(self.dependencies, "cost dependencies")
        _nonempty(self.summary, "cost summary")


@dataclass(frozen=True, slots=True, kw_only=True)
class OperationImplementation:
    identifier: str
    operation: MeaningKey
    contract: RelationshipContract
    evaluator_id: str
    estimator_id: str
    classifier_id: str
    applicability_rule_id: str
    guarantees: frozenset[MeaningKey] = frozenset()

    def __post_init__(self) -> None:
        _nonempty(self.identifier, "implementation identifier")
        for value, label in (
            (self.evaluator_id, "operation evaluator identifier"),
            (self.estimator_id, "resource estimator identifier"),
            (self.classifier_id, "result classifier identifier"),
            (self.applicability_rule_id, "applicability rule identifier"),
        ):
            _nonempty(value, label)
        _frozenset(self.guarantees, "operation realization guarantees")
        if self.contract.meaning_key != self.operation:
            raise ModelInvariantError("operation realization and contract meanings must agree")
        if self.contract.kind is not DefinitionKind.OPERATION:
            raise ModelInvariantError("operation realization requires an operation contract")


@dataclass(frozen=True, slots=True, kw_only=True)
class ActionContract:
    relationship: RelationshipContract
    system: MeaningKey

    def __post_init__(self) -> None:
        if self.relationship.kind is not DefinitionKind.ACTION:
            raise ModelInvariantError("an action contract requires an action relationship")
        if any(effect.system != self.system for effect in self.relationship.effects):
            raise ModelInvariantError("action effects must belong to its declared system")

    @property
    def meaning_key(self) -> MeaningKey:
        return self.relationship.meaning_key

    @property
    def receiver(self) -> InputObligation:
        assert self.relationship.receiver is not None
        return self.relationship.receiver

    @property
    def inputs(self) -> tuple[InputObligation, ...]:
        return self.relationship.inputs

    @property
    def results(self) -> tuple[ResultCase, ...]:
        assert self.relationship.result is not None
        return self.relationship.result.cases

    @property
    def dependencies(self) -> tuple[Dependency, ...]:
        return tuple(item.dependency for item in self.relationship.resources)


@dataclass(frozen=True, slots=True, kw_only=True)
class ActionRealization:
    identifier: str
    action: MeaningKey
    contract: RelationshipContract
    executor_id: str
    observer_id: str
    estimator_id: str
    classifier_id: str
    applicability_rule_id: str
    guarantees: frozenset[MeaningKey] = frozenset()

    def __post_init__(self) -> None:
        _nonempty(self.identifier, "action realization identifier")
        for value, label in (
            (self.executor_id, "action executor identifier"),
            (self.observer_id, "action observer identifier"),
            (self.estimator_id, "resource estimator identifier"),
            (self.classifier_id, "result classifier identifier"),
            (self.applicability_rule_id, "applicability rule identifier"),
        ):
            _nonempty(value, label)
        _frozenset(self.guarantees, "action realization guarantees")
        if self.contract.meaning_key != self.action:
            raise ModelInvariantError("action realization and contract meanings must agree")
        if self.contract.kind is not DefinitionKind.ACTION:
            raise ModelInvariantError("action realization requires an action contract")


@dataclass(frozen=True, slots=True, kw_only=True)
class RelationshipRealization:
    """A structural or contextual way to materialize one semantic relationship."""

    identifier: str
    meaning_key: MeaningKey
    contract: RelationshipContract
    materializer_id: str
    applicability_rule_id: str
    guarantees: frozenset[MeaningKey] = frozenset()

    def __post_init__(self) -> None:
        _nonempty(self.identifier, "relationship realization identifier")
        _nonempty(self.materializer_id, "relationship materializer identifier")
        _nonempty(self.applicability_rule_id, "applicability rule identifier")
        _frozenset(self.guarantees, "relationship realization guarantees")
        if self.contract.meaning_key != self.meaning_key:
            raise ModelInvariantError("relationship realization and contract meanings must agree")
        if self.contract.kind not in {DefinitionKind.VALUE, DefinitionKind.CONTEXT}:
            raise ModelInvariantError("relationship realization must be structural or contextual")


type Realization = RelationshipRealization | OperationImplementation | ActionRealization


@dataclass(frozen=True, slots=True, kw_only=True)
class ContractCheck:
    valid: bool
    reasons: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _tuple(self.reasons, "contract check reasons")
        if self.valid and self.reasons:
            raise ModelInvariantError("a valid contract check cannot contain errors")
        if not self.valid and not self.reasons:
            raise ModelInvariantError("an invalid contract check requires a reason")


class ObligationConclusion(StrEnum):
    SATISFIED = "satisfied"
    UNSATISFIED = "unsatisfied"
    UNKNOWN = "unknown"
    NOT_APPLICABLE = "not_applicable"


@dataclass(frozen=True, slots=True, kw_only=True)
class JudgmentEvidence:
    label: str
    value: str

    def __post_init__(self) -> None:
        _nonempty(self.label, "judgment evidence label")
        _nonempty(self.value, "judgment evidence value")


@dataclass(frozen=True, slots=True, kw_only=True)
class ObligationJudgment:
    obligation: MeaningKey
    rule_id: str
    evidence: tuple[JudgmentEvidence, ...]
    conclusion: ObligationConclusion
    applicable_policy: str
    unknown_facts: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _nonempty(self.rule_id, "obligation judgment rule identifier")
        _tuple(self.evidence, "obligation judgment evidence")
        _nonempty(self.applicable_policy, "applicable policy identifier")
        _tuple(self.unknown_facts, "unknown obligation facts")
        if self.conclusion is ObligationConclusion.UNKNOWN and not self.unknown_facts:
            raise ModelInvariantError("an unknown judgment requires unknown facts")
        if self.conclusion is not ObligationConclusion.UNKNOWN and self.unknown_facts:
            raise ModelInvariantError("only an unknown judgment may contain unknown facts")


@dataclass(frozen=True, slots=True, kw_only=True)
class ResourceEstimate:
    realization_id: str
    dependency: MeaningKey
    amount: int
    unit: str
    estimator_id: str

    def __post_init__(self) -> None:
        _nonempty(self.realization_id, "resource estimate realization identifier")
        _nonempty(self.unit, "resource estimate unit")
        _nonempty(self.estimator_id, "resource estimator identifier")
        if self.amount < 0:
            raise ModelInvariantError("resource estimate amount must be non-negative")


@dataclass(frozen=True, slots=True, kw_only=True)
class ResourceObservation:
    realization_id: str
    dependency: MeaningKey
    amount: int
    unit: str
    observer_id: str

    def __post_init__(self) -> None:
        _nonempty(self.realization_id, "resource observation realization identifier")
        _nonempty(self.unit, "resource observation unit")
        _nonempty(self.observer_id, "resource observer identifier")
        if self.amount < 0:
            raise ModelInvariantError("resource observation amount must be non-negative")


@dataclass(frozen=True, slots=True, kw_only=True)
class ResourceLimit:
    dependency: MeaningKey
    amount: int
    unit: str
    policy_id: str

    def __post_init__(self) -> None:
        _nonempty(self.unit, "resource limit unit")
        _nonempty(self.policy_id, "resource limit policy identifier")
        if self.amount < 0:
            raise ModelInvariantError("resource limit amount must be non-negative")


@dataclass(frozen=True, slots=True, kw_only=True)
class ResourceJudgment:
    dependency: MeaningKey
    estimate: ResourceEstimate
    limit: ResourceLimit | None
    conclusion: ObligationConclusion
    reason: str

    def __post_init__(self) -> None:
        _nonempty(self.reason, "resource judgment reason")
        if self.estimate.dependency != self.dependency:
            raise ModelInvariantError("resource judgment and estimate dependencies must agree")
        if self.limit is not None and self.limit.dependency != self.dependency:
            raise ModelInvariantError("resource judgment and limit dependencies must agree")


@dataclass(frozen=True, slots=True, kw_only=True)
class ResourceAccountingDiscrepancy:
    dependency: MeaningKey
    estimate: ResourceEstimate | None
    observation: ResourceObservation | None
    reason: str

    def __post_init__(self) -> None:
        _nonempty(self.reason, "resource accounting discrepancy reason")
        if self.estimate is None and self.observation is None:
            raise ModelInvariantError("a resource discrepancy requires estimate or observation")
        if self.estimate is not None and self.estimate.dependency != self.dependency:
            raise ModelInvariantError("resource discrepancy estimate uses another dependency")
        if self.observation is not None and self.observation.dependency != self.dependency:
            raise ModelInvariantError("resource discrepancy observation uses another dependency")


@dataclass(frozen=True, slots=True, kw_only=True)
class RealizationEligibility:
    realization_id: str
    applicable: bool
    obligation_judgments: tuple[ObligationJudgment, ...]
    resource_judgments: tuple[ResourceJudgment, ...]
    reasons: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _nonempty(self.realization_id, "eligibility realization identifier")
        _tuple(self.obligation_judgments, "eligibility obligation judgments")
        _tuple(self.resource_judgments, "eligibility resource judgments")
        _tuple(self.reasons, "eligibility reasons")
        if self.applicable and self.reasons:
            raise ModelInvariantError("an applicable realization cannot have rejection reasons")
        if not self.applicable and not self.reasons:
            raise ModelInvariantError("an inapplicable realization requires rejection reasons")


@dataclass(frozen=True, slots=True, kw_only=True)
class RealizationRejection:
    realization_id: str
    reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        _nonempty(self.realization_id, "rejected realization identifier")
        _tuple(self.reasons, "realization rejection reasons")
        if not self.reasons or any(not reason.strip() for reason in self.reasons):
            raise ModelInvariantError("a realization rejection requires reasons")


@dataclass(frozen=True, slots=True, kw_only=True)
class RealizationSelection:
    meaning_key: MeaningKey
    selected_realization_id: str
    eligible_realization_ids: tuple[str, ...]
    rejected: tuple[RealizationRejection, ...]
    selection_rule_id: str
    applicable_policy: str
    caller_requirements: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _nonempty(self.selected_realization_id, "selected realization identifier")
        _tuple(self.eligible_realization_ids, "eligible realization identifiers")
        _tuple(self.rejected, "rejected realizations")
        _nonempty(self.selection_rule_id, "realization selection rule identifier")
        _nonempty(self.applicable_policy, "selection policy identifier")
        _tuple(self.caller_requirements, "caller planning requirements")
        eligible = tuple(sorted(set(self.eligible_realization_ids)))
        if self.selected_realization_id not in eligible:
            raise ModelInvariantError("the selected realization must be eligible")
        if eligible != self.eligible_realization_ids:
            raise ModelInvariantError("eligible realizations must be unique and sorted")
        rejected_ids = tuple(item.realization_id for item in self.rejected)
        if set(eligible) & set(rejected_ids):
            raise ModelInvariantError("an eligible realization cannot also be rejected")
        if len(rejected_ids) != len(set(rejected_ids)):
            raise ModelInvariantError("a realization may be rejected only once")
        if rejected_ids != tuple(sorted(rejected_ids)):
            raise ModelInvariantError("rejected realizations must be sorted")


@dataclass(frozen=True, slots=True, kw_only=True)
class NoApplicableRealization:
    meaning_key: MeaningKey
    rejected: tuple[RealizationRejection, ...]

    def __post_init__(self) -> None:
        _tuple(self.rejected, "rejected realizations")
        identifiers = tuple(item.realization_id for item in self.rejected)
        if identifiers != tuple(sorted(set(identifiers))):
            raise ModelInvariantError("rejected realizations must be unique and sorted")


@dataclass(frozen=True, slots=True, kw_only=True)
class UnresolvedRealizationSelection:
    meaning_key: MeaningKey
    eligible_realization_ids: tuple[str, ...]
    reason: str

    def __post_init__(self) -> None:
        _tuple(self.eligible_realization_ids, "unresolved eligible realizations")
        _nonempty(self.reason, "unresolved selection reason")
        if len(set(self.eligible_realization_ids)) < 2:
            raise ModelInvariantError(
                "unresolved selection requires multiple eligible realizations"
            )
        if self.eligible_realization_ids != tuple(sorted(set(self.eligible_realization_ids))):
            raise ModelInvariantError("unresolved eligible realizations must be unique and sorted")


type RealizationPlan = (
    RealizationSelection | NoApplicableRealization | UnresolvedRealizationSelection
)


@dataclass(frozen=True, slots=True, kw_only=True)
class RealizationPreference:
    meaning_key: MeaningKey
    ordered_realization_ids: tuple[str, ...]
    rule_id: str

    def __post_init__(self) -> None:
        _tuple(self.ordered_realization_ids, "preferred realization identifiers")
        _nonempty(self.rule_id, "realization preference rule identifier")
        if not self.ordered_realization_ids:
            raise ModelInvariantError("a realization preference cannot be empty")
        if len(self.ordered_realization_ids) != len(set(self.ordered_realization_ids)):
            raise ModelInvariantError("preferred realization identifiers must be unique")


@dataclass(frozen=True, slots=True, kw_only=True)
class SystemPolicy:
    identifier: str
    authority_rule_id: str
    resource_limits: tuple[ResourceLimit, ...] = ()
    required_guarantees: frozenset[MeaningKey] = frozenset()
    disabled_realizations: frozenset[str] = frozenset()
    preferences: tuple[RealizationPreference, ...] = ()

    def __post_init__(self) -> None:
        _nonempty(self.identifier, "system policy identifier")
        _nonempty(self.authority_rule_id, "authority interpretation rule identifier")
        _tuple(self.resource_limits, "system resource limits")
        _frozenset(self.required_guarantees, "required guarantees")
        _frozenset(self.disabled_realizations, "disabled realizations")
        _tuple(self.preferences, "realization preferences")
        dimensions = tuple(limit.dependency for limit in self.resource_limits)
        if len(dimensions) != len(set(dimensions)):
            raise ModelInvariantError("a policy may set one limit per resource dependency")
        meanings = tuple(item.meaning_key for item in self.preferences)
        if len(meanings) != len(set(meanings)):
            raise ModelInvariantError("a policy may set one preference per meaning")


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolutionAnchor:
    root_name: Name
    context_id: str
    definition: SemanticDefinition
    binding_provenance: tuple[Provenance, ...]

    def __post_init__(self) -> None:
        _nonempty(self.context_id, "resolution anchor context identifier")
        _tuple(self.binding_provenance, "binding provenance")
        if not self.binding_provenance:
            raise ModelInvariantError("a resolution anchor requires binding provenance")
        object.__setattr__(
            self,
            "binding_provenance",
            tuple(sorted(set(self.binding_provenance))),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class UnboundLocationAnchor:
    """Explicit evidence for a legal root-creation target with no prior binding."""

    root_name: Name
    source_span: SourceSpan


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolutionStep:
    context_id: str
    exposed_name: Name
    meaning_key: MeaningKey
    contract: RelationshipContract
    realization_ids: tuple[str, ...]
    provenance: tuple[Provenance, ...]

    def __post_init__(self) -> None:
        _nonempty(self.context_id, "resolution context identifier")
        _tuple(self.realization_ids, "resolution realization references")
        _tuple(self.provenance, "resolution provenance")
        if not self.provenance:
            raise ModelInvariantError("a resolution step requires provenance")
        if self.contract.meaning_key != self.meaning_key:
            raise ModelInvariantError("resolution step and contract meanings must agree")
        object.__setattr__(self, "provenance", tuple(sorted(set(self.provenance))))
        object.__setattr__(
            self,
            "realization_ids",
            tuple(sorted(set(self.realization_ids))),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolutionTrace:
    anchor: ResolutionAnchor | UnboundLocationAnchor
    steps: tuple[ResolutionStep, ...] = ()

    def __post_init__(self) -> None:
        _tuple(self.steps, "resolution steps")


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedValue:
    value: Value
    definition: SemanticDefinition
    trace: ResolutionTrace

    def __post_init__(self) -> None:
        if self.definition.kind is not DefinitionKind.VALUE:
            raise ModelInvariantError("resolved value requires a value definition")


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedLocation:
    path: tuple[Name, ...]
    root: ResolvedValue | None
    definition: SemanticDefinition | None
    trace: ResolutionTrace

    def __post_init__(self) -> None:
        _tuple(self.path, "resolved location path")
        if not self.path:
            raise ModelInvariantError("a resolved location requires a path")
        if self.definition is not None and self.definition.kind is not DefinitionKind.VALUE:
            raise ModelInvariantError("a resolved location must identify a value")
        unbound = isinstance(self.trace.anchor, UnboundLocationAnchor)
        if unbound and (
            len(self.path) != 1 or self.root is not None or self.definition is not None
        ):
            raise ModelInvariantError("unbound location evidence is valid only for root creation")
        if not unbound and self.root is None:
            raise ModelInvariantError("an unbound root location requires explicit unbound evidence")


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedOperation:
    root: ResolvedValue | ResolvedContext
    definition: SemanticDefinition
    contract: OperationContract
    realization_ids: tuple[str, ...]
    trace: ResolutionTrace

    def __post_init__(self) -> None:
        if self.definition.kind is not DefinitionKind.OPERATION:
            raise ModelInvariantError("resolved operation requires an operation definition")
        _tuple(self.realization_ids, "operation realization references")
        object.__setattr__(self, "realization_ids", tuple(sorted(set(self.realization_ids))))
        keys = {self.definition.meaning_key, self.contract.meaning_key}
        if len(keys) != 1:
            raise ModelInvariantError("resolved operation semantic identities must agree")


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedAction:
    root: ResolvedValue | ResolvedContext
    definition: SemanticDefinition
    contract: ActionContract
    realization_ids: tuple[str, ...]
    trace: ResolutionTrace

    def __post_init__(self) -> None:
        if self.definition.kind is not DefinitionKind.ACTION:
            raise ModelInvariantError("resolved action requires an action definition")
        if self.definition.meaning_key != self.contract.meaning_key:
            raise ModelInvariantError("resolved action semantic identities must agree")
        _tuple(self.realization_ids, "action realization references")
        object.__setattr__(self, "realization_ids", tuple(sorted(set(self.realization_ids))))


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedContext:
    context: CoherentContext
    definition: SemanticDefinition | None
    trace: ResolutionTrace

    def __post_init__(self) -> None:
        if self.definition is not None and self.definition.kind is not DefinitionKind.CONTEXT:
            raise ModelInvariantError("resolved context requires a context definition")


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedInput:
    """A value occurrence with named-binding or literal evidence."""

    value: Value
    named_resolution: ResolvedValue | None = None
    literal_span: SourceSpan | None = None
    literal_text: str | None = None

    def __post_init__(self) -> None:
        named = self.named_resolution is not None
        literal = self.literal_span is not None
        if named == literal:
            raise ModelInvariantError("resolved input requires exactly one origin")
        if (
            named
            and self.named_resolution is not None
            and self.named_resolution.value != self.value
        ):
            raise ModelInvariantError("named input evidence must resolve the input value")
        if literal:
            if self.literal_text is None:
                raise ModelInvariantError("literal input evidence requires source text")
        elif self.literal_text is not None:
            raise ModelInvariantError("named input evidence cannot contain literal text")


@dataclass(frozen=True, slots=True, kw_only=True)
class PlannedPathStep:
    step: ResolutionStep
    selection: RealizationSelection
    materialized: ResolvedValue | ResolvedContext

    def __post_init__(self) -> None:
        if self.step.meaning_key != self.selection.meaning_key:
            raise ModelInvariantError("planned path step and selection meanings must agree")


@dataclass(frozen=True, slots=True, kw_only=True)
class PlannedOperation:
    resolved: ResolvedOperation
    path_steps: tuple[PlannedPathStep, ...]
    receiver: ResolvedValue
    selection: RealizationSelection

    def __post_init__(self) -> None:
        _tuple(self.path_steps, "planned operation path steps")
        if len(self.path_steps) != max(len(self.resolved.trace.steps) - 1, 0):
            raise ModelInvariantError("planned operation must materialize every receiver path step")
        if self.resolved.definition.meaning_key != self.selection.meaning_key:
            raise ModelInvariantError("planned operation and selection meanings must agree")


@dataclass(frozen=True, slots=True, kw_only=True)
class PlannedAction:
    resolved: ResolvedAction
    path_steps: tuple[PlannedPathStep, ...]
    receiver: ResolvedValue
    selection: RealizationSelection

    def __post_init__(self) -> None:
        _tuple(self.path_steps, "planned action path steps")
        if len(self.path_steps) != max(len(self.resolved.trace.steps) - 1, 0):
            raise ModelInvariantError("planned action must materialize every receiver path step")
        if self.resolved.definition.meaning_key != self.selection.meaning_key:
            raise ModelInvariantError("planned action and selection meanings must agree")


@dataclass(frozen=True, slots=True, kw_only=True)
class PlannedLocation:
    resolved: ResolvedLocation
    path_steps: tuple[PlannedPathStep, ...]
    current: Value | None

    def __post_init__(self) -> None:
        _tuple(self.path_steps, "planned location path steps")
        if len(self.path_steps) != len(self.resolved.trace.steps):
            raise ModelInvariantError("planned location must materialize every path step")
        creating = isinstance(self.resolved.trace.anchor, UnboundLocationAnchor)
        if creating and self.current is not None:
            raise ModelInvariantError("an unbound planned location cannot have a current value")
        if not creating and self.current is None:
            raise ModelInvariantError("a bound planned location requires its current value")


@dataclass(frozen=True, slots=True, kw_only=True)
class OperationInvocation:
    operation: PlannedOperation
    inputs: tuple[ResolvedInput, ...]
    contract_judgments: tuple[ObligationJudgment, ...]
    resource_estimates: tuple[ResourceEstimate, ...]
    cost_evidence: CostExplanation

    def __post_init__(self) -> None:
        _tuple(self.inputs, "operation invocation inputs")
        _tuple(self.contract_judgments, "operation contract judgments")
        _tuple(self.resource_estimates, "operation resource estimates")
        if not self.contract_judgments:
            raise ModelInvariantError("an operation invocation requires contract judgments")
        if self.operation.resolved.contract.relationship.resources and not self.resource_estimates:
            raise ModelInvariantError("a resource-dependent operation requires an estimate")
        selected = self.operation.selection.selected_realization_id
        if any(estimate.realization_id != selected for estimate in self.resource_estimates):
            raise ModelInvariantError("operation estimates must describe the selected realization")
        if self.cost_evidence.implementation_id != self.operation.selection.selected_realization_id:
            raise ModelInvariantError("operation cost must describe the selected realization")


@dataclass(frozen=True, slots=True, kw_only=True)
class ValueDerivation:
    value: Value
    result_case: ResultCase
    invocation: OperationInvocation

    def __post_init__(self) -> None:
        if self.result_case.kind is not ResultKind.VALUE:
            raise ModelInvariantError("a value derivation requires a value result case")


@dataclass(frozen=True, slots=True, kw_only=True)
class ValueProduced:
    value: Value
    cost: CostExplanation | None = None
    derivation: ValueDerivation | None = None

    def __post_init__(self) -> None:
        if self.derivation is not None and self.derivation.value != self.value:
            raise ModelInvariantError("value derivation must justify the produced value")


@dataclass(frozen=True, slots=True, kw_only=True)
class Absent:
    reason: str
    cost: CostExplanation | None = None

    def __post_init__(self) -> None:
        _nonempty(self.reason, "absence reason")


@dataclass(frozen=True, slots=True, kw_only=True)
class Invalid:
    reason: str

    def __post_init__(self) -> None:
        _nonempty(self.reason, "invalidity reason")


type ExpressionResult = ValueProduced | Absent | Invalid


@dataclass(frozen=True, slots=True, kw_only=True)
class ActingContext:
    identifier: str
    authority: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        _nonempty(self.identifier, "acting context identifier")
        _frozenset(self.authority, "acting authority")
        if any(not item.strip() for item in self.authority):
            raise ModelInvariantError("authority evidence must not be empty")


@dataclass(frozen=True, slots=True, kw_only=True)
class ActionProposal:
    identifier: str
    action: PlannedAction
    arguments: tuple[ResolvedInput, ...]
    actor: ActingContext
    expected_effects: tuple[EffectObligation, ...]
    resource_estimates: tuple[ResourceEstimate, ...] = ()
    obligation_judgments: tuple[ObligationJudgment, ...] = ()

    def __post_init__(self) -> None:
        _nonempty(self.identifier, "action proposal identifier")
        _tuple(self.arguments, "action proposal arguments")
        _tuple(self.expected_effects, "action proposal expected effects")
        _tuple(self.resource_estimates, "action proposal resource estimates")
        _tuple(self.obligation_judgments, "action proposal obligation judgments")
        if not self.obligation_judgments:
            raise ModelInvariantError("an action proposal requires obligation judgments")
        if self.action.resolved.contract.relationship.resources and not self.resource_estimates:
            raise ModelInvariantError("a resource-dependent action requires an estimate")
        if self.expected_effects != self.action.resolved.contract.relationship.effects:
            raise ModelInvariantError("action proposal effects must come from its contract")
        selected = self.action.selection.selected_realization_id
        if any(estimate.realization_id != selected for estimate in self.resource_estimates):
            raise ModelInvariantError("action estimates must describe the selected realization")


@dataclass(frozen=True, slots=True, kw_only=True)
class Admitted:
    proposal_id: str
    reason: str
    judgments: tuple[ObligationJudgment | ResourceJudgment, ...] = ()

    def __post_init__(self) -> None:
        _nonempty(self.proposal_id, "proposal identifier")
        _nonempty(self.reason, "admission reason")
        _tuple(self.judgments, "admission judgments")


@dataclass(frozen=True, slots=True, kw_only=True)
class Denied:
    proposal_id: str
    reason: str
    missing_authority: frozenset[str]
    judgments: tuple[ObligationJudgment | ResourceJudgment, ...] = ()

    def __post_init__(self) -> None:
        _nonempty(self.proposal_id, "proposal identifier")
        _nonempty(self.reason, "denial reason")
        _frozenset(self.missing_authority, "missing authority")
        _tuple(self.judgments, "denial judgments")
        if not self.missing_authority:
            raise ModelInvariantError("denial requires missing authority evidence")


@dataclass(frozen=True, slots=True, kw_only=True)
class Refused:
    proposal_id: str
    reason: str
    failed_conditions: tuple[str, ...]
    judgments: tuple[ObligationJudgment | ResourceJudgment, ...] = ()

    def __post_init__(self) -> None:
        _nonempty(self.proposal_id, "proposal identifier")
        _nonempty(self.reason, "refusal reason")
        _tuple(self.failed_conditions, "failed conditions")
        _tuple(self.judgments, "refusal judgments")
        if not self.failed_conditions:
            raise ModelInvariantError("refusal requires a failed condition")


type AppraisalJudgment = Admitted | Denied | Refused


@dataclass(frozen=True, slots=True, kw_only=True)
class ActionSucceeded:
    proposal_id: str
    reported_value: Value | None = None

    def __post_init__(self) -> None:
        _nonempty(self.proposal_id, "proposal identifier")


@dataclass(frozen=True, slots=True, kw_only=True)
class OperationalFailure:
    proposal_id: str
    reason: str

    def __post_init__(self) -> None:
        _nonempty(self.proposal_id, "proposal identifier")
        _nonempty(self.reason, "operational failure reason")


@dataclass(frozen=True, slots=True, kw_only=True)
class PartialCompletion:
    proposal_id: str
    reason: str

    def __post_init__(self) -> None:
        _nonempty(self.proposal_id, "proposal identifier")
        _nonempty(self.reason, "partial completion reason")


type ExecutionOutcome = ActionSucceeded | OperationalFailure | PartialCompletion


@dataclass(frozen=True, slots=True, kw_only=True)
class OutcomeUncertain:
    proposal_id: str
    reason: str

    def __post_init__(self) -> None:
        _nonempty(self.proposal_id, "proposal identifier")
        _nonempty(self.reason, "uncertain outcome reason")


type FunctionalOutcome = ExecutionOutcome | OutcomeUncertain


@dataclass(frozen=True, slots=True, kw_only=True)
class LocalChange:
    path: tuple[Name, ...]
    before: Value | None
    after: Value

    def __post_init__(self) -> None:
        _tuple(self.path, "local change path")
        if not self.path:
            raise ModelInvariantError("a local change requires a path")
        if self.before == self.after:
            raise ModelInvariantError("a local change must describe different values")


@dataclass(frozen=True, slots=True, kw_only=True)
class SystemChange:
    system: MeaningKey
    effect: MeaningKey
    description: str
    before_revision: int
    after_revision: int

    def __post_init__(self) -> None:
        _nonempty(self.description, "system change description")
        if self.before_revision < 0 or self.after_revision < 0:
            raise ModelInvariantError("system revisions must be non-negative")
        if self.before_revision == self.after_revision:
            raise ModelInvariantError("a system change requires different revisions")


class SerializationStatus(StrEnum):
    SERIALIZED = "serialized"
    STABLE_TEXT = "stable_text"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True, kw_only=True)
class ReportedOccurrence:
    host_type: str
    stable_representation: str | None
    serialization_status: SerializationStatus
    realization_id: str
    proposal_id: str

    def __post_init__(self) -> None:
        _nonempty(self.host_type, "reported host type")
        _nonempty(self.realization_id, "reported realization identifier")
        _nonempty(self.proposal_id, "reported proposal identifier")
        if self.serialization_status is SerializationStatus.UNAVAILABLE:
            if self.stable_representation is not None:
                raise ModelInvariantError("unavailable serialization cannot contain representation")
        elif self.stable_representation is None:
            raise ModelInvariantError("available serialization requires a stable representation")


@dataclass(frozen=True, slots=True, kw_only=True)
class ExecutionRecord:
    proposal_id: str
    realization_id: str
    reported_outcome: ExecutionOutcome | None
    reported_occurrence: ReportedOccurrence | None

    def __post_init__(self) -> None:
        _nonempty(self.proposal_id, "execution proposal identifier")
        _nonempty(self.realization_id, "execution realization identifier")
        if (
            self.reported_outcome is not None
            and self.reported_outcome.proposal_id != self.proposal_id
        ):
            raise ModelInvariantError(
                "execution record and outcome proposal identifiers must agree"
            )
        if self.reported_occurrence is not None:
            if self.reported_occurrence.proposal_id != self.proposal_id:
                raise ModelInvariantError(
                    "execution and occurrence proposal identifiers must agree"
                )
            if self.reported_occurrence.realization_id != self.realization_id:
                raise ModelInvariantError(
                    "execution and occurrence realization identifiers must agree"
                )


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationEstablished:
    system_changes: tuple[SystemChange, ...]
    resource_observations: tuple[ResourceObservation, ...]
    observer_id: str

    def __post_init__(self) -> None:
        _tuple(self.system_changes, "established System changes")
        _tuple(self.resource_observations, "established resource observations")
        _nonempty(self.observer_id, "observer identifier")


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationPartial:
    system_changes: tuple[SystemChange, ...]
    resource_observations: tuple[ResourceObservation, ...]
    observer_id: str
    unknown_facts: tuple[str, ...]

    def __post_init__(self) -> None:
        _tuple(self.system_changes, "partial System changes")
        _tuple(self.resource_observations, "partial resource observations")
        _nonempty(self.observer_id, "observer identifier")
        _tuple(self.unknown_facts, "partial observation unknown facts")
        if not self.unknown_facts:
            raise ModelInvariantError("partial observation requires unknown facts")


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationUnavailable:
    observer_id: str
    reason: str

    def __post_init__(self) -> None:
        _nonempty(self.observer_id, "observer identifier")
        _nonempty(self.reason, "unavailable observation reason")


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationContradictory:
    system_changes: tuple[SystemChange, ...]
    resource_observations: tuple[ResourceObservation, ...]
    observer_id: str
    contradictions: tuple[str, ...]

    def __post_init__(self) -> None:
        _tuple(self.system_changes, "contradictory System changes")
        _tuple(self.resource_observations, "contradictory resource observations")
        _nonempty(self.observer_id, "observer identifier")
        _tuple(self.contradictions, "observation contradictions")
        if not self.contradictions:
            raise ModelInvariantError("contradictory observation requires contradictions")


type ObservationStatus = (
    ObservationEstablished | ObservationPartial | ObservationUnavailable | ObservationContradictory
)


class ConformanceCategory(StrEnum):
    RESULT_FAMILY = "result_family"
    VALUE_KIND = "value_kind"
    VALUE_DEFINITION = "value_definition"
    PROPOSAL_IDENTITY = "proposal_identity"
    EFFECT = "effect"
    RESOURCE_DIMENSION = "resource_dimension"
    RESOURCE_ACCOUNTING = "resource_accounting"


@dataclass(frozen=True, slots=True, kw_only=True)
class RealizationConformanceViolation:
    realization_id: str
    category: ConformanceCategory
    reason: str
    evidence: tuple[JudgmentEvidence, ...]
    proposal_id: str | None = None

    def __post_init__(self) -> None:
        _nonempty(self.realization_id, "nonconforming realization identifier")
        _nonempty(self.reason, "realization conformance violation reason")
        _tuple(self.evidence, "realization conformance evidence")
        if self.proposal_id is not None:
            _nonempty(self.proposal_id, "conformance proposal identifier")


class RealizationTrustStatus(StrEnum):
    AVAILABLE = "available"
    DISABLED_PENDING_RECONCILIATION = "disabled_pending_reconciliation"


@dataclass(frozen=True, slots=True, kw_only=True)
class WorldTrustCondition:
    affected_system: MeaningKey
    realization_id: str
    basis: str
    unresolved: bool = True

    def __post_init__(self) -> None:
        _nonempty(self.realization_id, "trust condition realization identifier")
        _nonempty(self.basis, "trust condition basis")


@dataclass(frozen=True, slots=True, kw_only=True)
class WorldTrustChange:
    affected_system: MeaningKey
    realization_id: str
    previous_status: RealizationTrustStatus
    current_status: RealizationTrustStatus
    basis: str

    def __post_init__(self) -> None:
        _nonempty(self.realization_id, "trust change realization identifier")
        _nonempty(self.basis, "trust change basis")
        if self.previous_status is self.current_status:
            raise ModelInvariantError("a trust change requires different statuses")


@dataclass(frozen=True, slots=True, kw_only=True)
class PreparedReplacement:
    target: PlannedLocation
    expected_value_kind: ValueKind | None
    expected_value_definition: MeaningKey | None
    accepted_result_obligation: MeaningKey
    replacement_rule_id: str
    local_revision_basis: int
    binding_definition: SemanticDefinition | None = None
    binding_context_id: str | None = None
    binding_provenance: tuple[Provenance, ...] = ()

    def __post_init__(self) -> None:
        _nonempty(self.replacement_rule_id, "replacement rule identifier")
        _tuple(self.binding_provenance, "prepared binding provenance")
        object.__setattr__(
            self,
            "binding_provenance",
            tuple(sorted(set(self.binding_provenance))),
        )
        if self.local_revision_basis < 0:
            raise ModelInvariantError("replacement revision basis must be non-negative")
        if self.expected_value_kind is None and self.expected_value_definition is None:
            raise ModelInvariantError("prepared replacement requires an expected value")
        creating = isinstance(self.target.resolved.trace.anchor, UnboundLocationAnchor)
        metadata = (
            self.binding_definition is not None,
            self.binding_context_id is not None,
            bool(self.binding_provenance),
        )
        if creating and not all(metadata):
            raise ModelInvariantError("root creation requires definition, context, and provenance")
        if not creating and any(metadata):
            raise ModelInvariantError("existing replacement cannot install root binding metadata")
        if self.binding_definition is not None:
            if self.binding_definition.kind is not DefinitionKind.VALUE:
                raise ModelInvariantError("a created root binding requires a value definition")
            if (
                self.expected_value_definition is not None
                and self.binding_definition.meaning_key != self.expected_value_definition
            ):
                raise ModelInvariantError("created binding and expected value meanings must agree")
        if self.binding_context_id is not None:
            _nonempty(self.binding_context_id, "prepared binding context identifier")


@dataclass(frozen=True, slots=True, kw_only=True)
class CommitmentCommitted:
    change: LocalChange
    before_revision: int
    after_revision: int

    def __post_init__(self) -> None:
        if self.before_revision < 0 or self.after_revision != self.before_revision + 1:
            raise ModelInvariantError("committed replacement advances the local revision once")


@dataclass(frozen=True, slots=True, kw_only=True)
class CommitmentAlreadySatisfied:
    path: tuple[Name, ...]
    revision: int

    def __post_init__(self) -> None:
        _tuple(self.path, "already-satisfied commitment path")
        if not self.path or self.revision < 0:
            raise ModelInvariantError("already-satisfied commitment requires path and revision")


@dataclass(frozen=True, slots=True, kw_only=True)
class CommitmentNotApplicable:
    reason: str

    def __post_init__(self) -> None:
        _nonempty(self.reason, "inapplicable commitment reason")


@dataclass(frozen=True, slots=True, kw_only=True)
class CommitmentWithheld:
    reason: str
    violations: tuple[RealizationConformanceViolation, ...] = ()

    def __post_init__(self) -> None:
        _nonempty(self.reason, "withheld commitment reason")
        _tuple(self.violations, "withheld commitment violations")


@dataclass(frozen=True, slots=True, kw_only=True)
class CommitmentInvalidated:
    prepared: PreparedReplacement
    current_revision: int
    reason: str
    reported_value: Value | None = None

    def __post_init__(self) -> None:
        _nonempty(self.reason, "invalidated commitment reason")
        if self.current_revision < 0:
            raise ModelInvariantError("invalidated commitment revision must be non-negative")


type CommitmentDisposition = (
    CommitmentCommitted
    | CommitmentAlreadySatisfied
    | CommitmentNotApplicable
    | CommitmentWithheld
    | CommitmentInvalidated
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ActionReport:
    proposal: ActionProposal
    appraisal: AppraisalJudgment
    execution: ExecutionRecord | None
    observation: ObservationStatus | None
    functional_outcome: FunctionalOutcome | None
    conformance_judgments: tuple[ObligationJudgment | RealizationConformanceViolation, ...]
    resource_judgments: tuple[ResourceJudgment | ResourceAccountingDiscrepancy, ...]
    commitment: CommitmentDisposition
    trust_conditions: tuple[WorldTrustCondition, ...] = ()
    trust_changes: tuple[WorldTrustChange, ...] = ()

    def __post_init__(self) -> None:
        _tuple(self.conformance_judgments, "action conformance judgments")
        _tuple(self.resource_judgments, "action resource judgments")
        _tuple(self.trust_conditions, "world trust conditions")
        _tuple(self.trust_changes, "world trust changes")
        proposal_id = self.proposal.identifier
        if self.appraisal.proposal_id != proposal_id:
            raise ModelInvariantError("action report artifacts must use one proposal identifier")
        admitted = isinstance(self.appraisal, Admitted)
        accounted = (
            self.execution is not None,
            self.observation is not None,
            self.functional_outcome is not None,
        )
        if (admitted and not all(accounted)) or (not admitted and any(accounted)):
            raise ModelInvariantError("only admitted actions carry complete performance accounting")
        if not admitted and not isinstance(self.commitment, CommitmentNotApplicable):
            raise ModelInvariantError("unperformed actions cannot carry a local commitment")
        if admitted and not self.conformance_judgments:
            raise ModelInvariantError("performed actions require result conformance evidence")
        if self.execution is not None and self.execution.proposal_id != proposal_id:
            raise ModelInvariantError("action report artifacts must use one proposal identifier")
        if (
            self.functional_outcome is not None
            and self.functional_outcome.proposal_id != proposal_id
        ):
            raise ModelInvariantError("functional outcome must use the action proposal identifier")


@dataclass(frozen=True, slots=True, kw_only=True)
class ReplacementBasis:
    derivation: ValueDerivation | None = None
    action_report: ActionReport | None = None

    def __post_init__(self) -> None:
        if (self.derivation is None) == (self.action_report is None):
            raise ModelInvariantError("replacement basis requires exactly one justification")


@dataclass(frozen=True, slots=True, kw_only=True)
class PreparationFingerprintData:
    source_id: str
    source_text: str
    fixture_id: str
    fixture_options_json: str
    local_revision: int
    system_revisions: tuple[tuple[str, int], ...]
    resolved_meanings: tuple[str, ...]
    target_basis_json: str
    selected_realization_ids: tuple[str, ...]
    caller_requirements: tuple[str, ...]
    obligations_json: str
    judgments_json: str
    resource_estimates_json: str
    resource_policy_json: str
    expected_effects: tuple[str, ...]
    result_cases_json: str
    replacement_rule_id: str | None

    def __post_init__(self) -> None:
        for text_value, label in (
            (self.source_id, "fingerprint source identifier"),
            (self.fixture_id, "fingerprint fixture identifier"),
        ):
            _nonempty(text_value, label)
        for json_value, label in (
            (self.fixture_options_json, "canonical fixture options"),
            (self.target_basis_json, "canonical target basis"),
            (self.obligations_json, "canonical obligations"),
            (self.judgments_json, "canonical judgments"),
            (self.resource_estimates_json, "canonical resource estimates"),
            (self.resource_policy_json, "canonical resource policy"),
            (self.result_cases_json, "canonical result cases"),
        ):
            _canonical_json(json_value, label)
        if self.local_revision < 0:
            raise ModelInvariantError("fingerprint local revision must be non-negative")
        for tuple_value, label in (
            (self.system_revisions, "fingerprint System revisions"),
            (self.resolved_meanings, "fingerprint resolved meanings"),
            (self.selected_realization_ids, "fingerprint selected realizations"),
            (self.caller_requirements, "fingerprint caller requirements"),
            (self.expected_effects, "fingerprint expected effects"),
        ):
            _tuple(tuple_value, label)
        if tuple(sorted(self.system_revisions)) != self.system_revisions:
            raise ModelInvariantError("fingerprint System revisions must be sorted")
        for values, label in (
            (self.resolved_meanings, "fingerprint resolved meanings"),
            (self.selected_realization_ids, "fingerprint selected realizations"),
            (self.caller_requirements, "fingerprint caller requirements"),
            (self.expected_effects, "fingerprint expected effects"),
        ):
            if tuple(sorted(values)) != values:
                raise ModelInvariantError(f"{label} must be sorted")


@dataclass(frozen=True, slots=True, kw_only=True)
class PreparationFingerprint:
    algorithm: str
    digest: str
    data: PreparationFingerprintData

    def __post_init__(self) -> None:
        _nonempty(self.algorithm, "fingerprint algorithm")
        _nonempty(self.digest, "fingerprint digest")


@dataclass(frozen=True, slots=True, kw_only=True)
class StageRequiresPerformance:
    requested_stage: StageKind
    explanation: str

    def __post_init__(self) -> None:
        _nonempty(self.explanation, "performance-stage explanation")


class StageKind(StrEnum):
    SOURCE = "source"
    PARSED = "parsed"
    RESOLVED = "resolved"
    CHECKED = "checked"
    REALIZATION_PLANNED = "realization_planned"
    LOCATION_VALIDATED = "location_validated"
    REPLACEMENT_PREPARED = "replacement_prepared"
    RESOURCE_ESTIMATED = "resource_estimated"
    VALUE_EVALUATED = "value_evaluated"
    ACTION_PROPOSED = "action_proposed"
    APPRAISED = "appraised"
    ACTION_EXECUTED = "action_executed"
    SYSTEM_OBSERVED = "system_observed"
    CONFORMANCE_CHECKED = "conformance_checked"
    LOCAL_COMMITMENT_DECIDED = "local_commitment_decided"
    WORLD_TRUST_UPDATED = "world_trust_updated"
    LOCAL_REPLACED = "local_replaced"
    REPORTED = "reported"


@dataclass(frozen=True, slots=True, kw_only=True)
class PipelineArtifact:
    stage: StageKind
    record_type: str
    summary: str
    records: tuple[object, ...] = ()

    def __post_init__(self) -> None:
        _nonempty(self.record_type, "pipeline artifact record type")
        _nonempty(self.summary, "pipeline artifact summary")
        _tuple(self.records, "pipeline artifact records")


@dataclass(frozen=True, slots=True, kw_only=True)
class PipelineReport:
    source: SourceDocument
    artifacts: tuple[PipelineArtifact, ...]
    preparation_fingerprint: PreparationFingerprint | None = None
    world_after: object = field(
        default=None,
        repr=False,
        compare=False,
        metadata={"serialize": False},
    )

    def __post_init__(self) -> None:
        _tuple(self.artifacts, "pipeline artifacts")
        stages = tuple(artifact.stage for artifact in self.artifacts)
        if len(stages) != len(set(stages)):
            raise ModelInvariantError("a pipeline report has at most one artifact per stage")
        if self.artifacts and self.artifacts[0].stage is not StageKind.SOURCE:
            raise ModelInvariantError("a pipeline report must begin with the source stage")

    @property
    def completed_stages(self) -> tuple[StageKind, ...]:
        return tuple(artifact.stage for artifact in self.artifacts)

    @property
    def records(self) -> tuple[object, ...]:
        return tuple(record for artifact in self.artifacts for record in artifact.records)

    @property
    def expression_result(self) -> ExpressionResult | None:
        return next(
            (
                record
                for record in reversed(self.records)
                if isinstance(record, (ValueProduced, Absent, Invalid))
            ),
            None,
        )

    @property
    def judgment(self) -> AppraisalJudgment | None:
        direct = next(
            (
                record
                for record in reversed(self.records)
                if isinstance(record, (Admitted, Denied, Refused))
            ),
            None,
        )
        report = self.action_report
        return direct or (report.appraisal if report is not None else None)

    @property
    def functional_outcome(self) -> FunctionalOutcome | None:
        report = self.action_report
        if report is not None:
            return report.functional_outcome
        execution = next(
            (record for record in reversed(self.records) if isinstance(record, ExecutionRecord)),
            None,
        )
        return execution.reported_outcome if execution is not None else None

    @property
    def execution_outcome(self) -> ExecutionOutcome | None:
        outcome = self.functional_outcome
        return (
            outcome
            if isinstance(outcome, (ActionSucceeded, OperationalFailure, PartialCompletion))
            else None
        )

    @property
    def action_report(self) -> ActionReport | None:
        return next(
            (record for record in reversed(self.records) if isinstance(record, ActionReport)),
            None,
        )

    @property
    def local_changes(self) -> tuple[LocalChange, ...]:
        direct = tuple(record for record in self.records if isinstance(record, LocalChange))
        nested = tuple(
            record.commitment.change
            for record in self.records
            if isinstance(record, ActionReport)
            and isinstance(record.commitment, CommitmentCommitted)
        )
        return tuple(dict.fromkeys((*direct, *nested)))

    @property
    def system_changes(self) -> tuple[SystemChange, ...]:
        direct = tuple(record for record in self.records if isinstance(record, SystemChange))
        observed: list[SystemChange] = []
        for record in self.records:
            observation: ObservationStatus | None = None
            if isinstance(record, ActionReport):
                observation = record.observation
            elif isinstance(
                record,
                (ObservationEstablished, ObservationPartial, ObservationContradictory),
            ):
                observation = record
            if isinstance(
                observation,
                (ObservationEstablished, ObservationPartial, ObservationContradictory),
            ):
                observed.extend(observation.system_changes)
        return tuple(dict.fromkeys((*direct, *observed)))

    @property
    def trust_changes(self) -> tuple[WorldTrustChange, ...]:
        direct = tuple(record for record in self.records if isinstance(record, WorldTrustChange))
        nested = tuple(
            change
            for record in self.records
            if isinstance(record, ActionReport)
            for change in record.trust_changes
        )
        return tuple(dict.fromkeys((*direct, *nested)))

    @property
    def conformance_judgments(
        self,
    ) -> tuple[ObligationJudgment | RealizationConformanceViolation, ...]:
        direct = tuple(
            record
            for artifact in self.artifacts
            if artifact.stage is StageKind.CONFORMANCE_CHECKED
            for record in artifact.records
            if isinstance(record, (ObligationJudgment, RealizationConformanceViolation))
        )
        nested = tuple(
            judgment
            for record in self.records
            if isinstance(record, ActionReport)
            for judgment in record.conformance_judgments
        )
        return tuple(dict.fromkeys((*direct, *nested)))

    @property
    def resource_estimates(self) -> tuple[ResourceEstimate, ...]:
        direct = tuple(record for record in self.records if isinstance(record, ResourceEstimate))
        nested: list[ResourceEstimate] = []
        for record in self.records:
            if isinstance(record, (OperationInvocation, ActionProposal)):
                nested.extend(record.resource_estimates)
        return tuple(dict.fromkeys((*direct, *nested)))

    @property
    def resource_observations(self) -> tuple[ResourceObservation, ...]:
        direct = tuple(record for record in self.records if isinstance(record, ResourceObservation))
        nested: list[ResourceObservation] = []
        for record in self.records:
            observation: ObservationStatus | None = None
            if isinstance(record, ActionReport):
                observation = record.observation
            elif isinstance(
                record,
                (ObservationEstablished, ObservationPartial, ObservationContradictory),
            ):
                observation = record
            if isinstance(
                observation,
                (ObservationEstablished, ObservationPartial, ObservationContradictory),
            ):
                nested.extend(observation.resource_observations)
        return tuple(dict.fromkeys((*direct, *nested)))

    @property
    def resource_judgments(self) -> tuple[ResourceJudgment, ...]:
        direct = tuple(record for record in self.records if isinstance(record, ResourceJudgment))
        nested = tuple(
            judgment
            for record in self.records
            if isinstance(record, ActionReport)
            for judgment in record.resource_judgments
            if isinstance(judgment, ResourceJudgment)
        )
        return tuple(dict.fromkeys((*direct, *nested)))

    @property
    def resource_discrepancies(self) -> tuple[ResourceAccountingDiscrepancy, ...]:
        direct = tuple(
            record for record in self.records if isinstance(record, ResourceAccountingDiscrepancy)
        )
        nested = tuple(
            judgment
            for record in self.records
            if isinstance(record, ActionReport)
            for judgment in record.resource_judgments
            if isinstance(judgment, ResourceAccountingDiscrepancy)
        )
        return tuple(dict.fromkeys((*direct, *nested)))

    @property
    def resource_accounting(
        self,
    ) -> tuple[ResourceJudgment | ResourceAccountingDiscrepancy, ...]:
        return (*self.resource_judgments, *self.resource_discrepancies)

    @property
    def cost_dependencies(self) -> tuple[Dependency, ...]:
        dependencies: list[Dependency] = []
        for record in self.records:
            if isinstance(record, (ValueProduced, Absent)) and record.cost is not None:
                dependencies.extend(record.cost.dependencies)
            elif isinstance(record, OperationInvocation):
                dependencies.extend(record.cost_evidence.dependencies)
            elif isinstance(record, ActionProposal):
                dependencies.extend(record.action.resolved.contract.dependencies)
        return tuple(dict.fromkeys(dependencies))


__all__ = [
    "Absent",
    "ActingContext",
    "ActionContract",
    "ActionProposal",
    "ActionRealization",
    "ActionReport",
    "ActionSucceeded",
    "ActionSyntax",
    "Admitted",
    "ApplicationSyntax",
    "AppraisalJudgment",
    "ArgumentSyntax",
    "AuthorityObligation",
    "Binding",
    "CoherentContext",
    "CollectionValue",
    "CommitmentAlreadySatisfied",
    "CommitmentCommitted",
    "CommitmentDisposition",
    "CommitmentInvalidated",
    "CommitmentNotApplicable",
    "CommitmentWithheld",
    "ConditionObligation",
    "ConformanceCategory",
    "ContextConflict",
    "ContextDraft",
    "ContractCheck",
    "ContractObligation",
    "CostExplanation",
    "DefinitionConflictError",
    "DefinitionKind",
    "DefinitionRegistry",
    "Denied",
    "Dependency",
    "EffectObligation",
    "ExecutionOutcome",
    "ExecutionRecord",
    "ExpressionResult",
    "FormSyntax",
    "FunctionalOutcome",
    "GuaranteeObligation",
    "InputObligation",
    "IntegerSyntax",
    "IntegerValue",
    "Invalid",
    "JudgmentEvidence",
    "LocalChange",
    "LocalState",
    "LogicValue",
    "MapValue",
    "MeaningKey",
    "ModelInvariantError",
    "Name",
    "NameSyntax",
    "NoApplicableRealization",
    "ObjectValue",
    "ObligationConclusion",
    "ObligationJudgment",
    "ObservationContradictory",
    "ObservationEstablished",
    "ObservationPartial",
    "ObservationStatus",
    "ObservationUnavailable",
    "OperationContract",
    "OperationImplementation",
    "OperationInvocation",
    "OperationalFailure",
    "OutcomeUncertain",
    "PartialCompletion",
    "PathSyntax",
    "PipelineArtifact",
    "PipelineReport",
    "PlannedAction",
    "PlannedLocation",
    "PlannedOperation",
    "PlannedPathStep",
    "PreparationFingerprint",
    "PreparationFingerprintData",
    "PreparedReplacement",
    "Provenance",
    "Realization",
    "RealizationConformanceViolation",
    "RealizationEligibility",
    "RealizationPlan",
    "RealizationPreference",
    "RealizationRejection",
    "RealizationSelection",
    "RealizationTrustStatus",
    "RelationshipCandidate",
    "RelationshipContract",
    "RelationshipOrigin",
    "RelationshipRealization",
    "ReplacementBasis",
    "ReportedOccurrence",
    "ResolutionAnchor",
    "ResolutionStep",
    "ResolutionTrace",
    "ResolvedAction",
    "ResolvedContext",
    "ResolvedInput",
    "ResolvedLocation",
    "ResolvedOperation",
    "ResolvedValue",
    "ResourceAccountingDiscrepancy",
    "ResourceEstimate",
    "ResourceJudgment",
    "ResourceLimit",
    "ResourceObligation",
    "ResourceObservation",
    "ResultCase",
    "ResultKind",
    "ResultObligation",
    "SemanticDefinition",
    "SerializationStatus",
    "SourceDocument",
    "SourcePosition",
    "SourceSpan",
    "StageKind",
    "StageRequiresPerformance",
    "SystemChange",
    "SystemPolicy",
    "TextValue",
    "UnboundLocationAnchor",
    "UnresolvedRealizationSelection",
    "UpdateSyntax",
    "Value",
    "ValueDerivation",
    "ValueKind",
    "ValueProduced",
    "ValueRequirement",
    "WorldTrustChange",
    "WorldTrustCondition",
    "create_meaning_key",
]
