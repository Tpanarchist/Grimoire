"""Immutable host records for Grimoire's V0 semantic kernel.

The classes in this module are deliberately plain records.  They preserve the
distinctions made by the language charter without borrowing Python attribute
lookup, exceptions, or mutation as Grimoire semantics.
"""

from __future__ import annotations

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
    span: SourceSpan

    def __post_init__(self) -> None:
        if isinstance(self.value, bool) or self.value < 0:
            raise ModelInvariantError("V0 integer syntax must be unsigned")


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
    RECEIPT = "receipt"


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


@dataclass(frozen=True, slots=True, kw_only=True)
class ReceiptValue:
    identifier: str

    def __post_init__(self) -> None:
        _nonempty(self.identifier, "receipt identifier")

    @property
    def kind(self) -> ValueKind:
        return ValueKind.RECEIPT


type Value = (
    LogicValue | IntegerValue | TextValue | ObjectValue | CollectionValue | MapValue | ReceiptValue
)


@dataclass(frozen=True, slots=True, kw_only=True)
class Binding:
    name: Name
    value: Value


@dataclass(frozen=True, slots=True, kw_only=True)
class LocalState:
    bindings: tuple[Binding, ...] = ()

    def __post_init__(self) -> None:
        _tuple(self.bindings, "local bindings")
        names = tuple(binding.name for binding in self.bindings)
        if len(names) != len(set(names)):
            raise ModelInvariantError("local binding names must be unique")

    def get(self, name: Name | str) -> Value | None:
        wanted = name.text if isinstance(name, Name) else name
        return next(
            (binding.value for binding in self.bindings if binding.name.text == wanted),
            None,
        )

    def bind(self, name: Name, value: Value) -> LocalState:
        replacement = Binding(name=name, value=value)
        updated = tuple(
            replacement if binding.name == name else binding for binding in self.bindings
        )
        if self.get(name) is None:
            updated += (replacement,)
        return LocalState(bindings=updated)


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
    provenance: tuple[Provenance, ...]
    target_ids: tuple[str, ...] = ()
    contract_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _tuple(self.provenance, "relationship provenance")
        _tuple(self.target_ids, "relationship target ids")
        _tuple(self.contract_ids, "relationship contract ids")
        if not self.provenance:
            raise ModelInvariantError("a relationship requires provenance")
        if any(not identifier.strip() for identifier in (*self.target_ids, *self.contract_ids)):
            raise ModelInvariantError("relationship references must not be empty")
        object.__setattr__(self, "provenance", tuple(sorted(set(self.provenance))))
        object.__setattr__(self, "target_ids", tuple(sorted(set(self.target_ids))))
        object.__setattr__(self, "contract_ids", tuple(sorted(set(self.contract_ids))))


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
    label: Name
    accepted_kinds: frozenset[ValueKind]

    def __post_init__(self) -> None:
        _frozenset(self.accepted_kinds, "accepted value kinds")
        if not self.accepted_kinds:
            raise ModelInvariantError("a value requirement must accept at least one kind")


@dataclass(frozen=True, slots=True, kw_only=True)
class ResultCase:
    code: Name
    description: str
    value_kind: ValueKind | None = None

    def __post_init__(self) -> None:
        _nonempty(self.description, "result case description")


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
class OperationContract:
    meaning_key: MeaningKey
    receiver: ValueRequirement
    inputs: tuple[ValueRequirement, ...]
    results: tuple[ResultCase, ...]
    dependencies: tuple[Dependency, ...] = ()

    def __post_init__(self) -> None:
        _tuple(self.inputs, "operation inputs")
        _tuple(self.results, "operation results")
        _tuple(self.dependencies, "operation dependencies")
        if not self.results:
            raise ModelInvariantError("an operation contract requires a result space")
        codes = tuple(result.code for result in self.results)
        if len(codes) != len(set(codes)):
            raise ModelInvariantError("operation result codes must be unique")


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
    cost: CostExplanation

    def __post_init__(self) -> None:
        _nonempty(self.identifier, "implementation identifier")
        if self.identifier != self.cost.implementation_id:
            raise ModelInvariantError("implementation and cost explanation identifiers must agree")


@dataclass(frozen=True, slots=True, kw_only=True)
class ActionContract:
    meaning_key: MeaningKey
    system: Name
    receiver: ValueRequirement
    inputs: tuple[ValueRequirement, ...]
    results: tuple[ResultCase, ...]
    required_authority: frozenset[str] = frozenset()
    conditions: tuple[str, ...] = ()
    expected_effects: tuple[str, ...] = ()
    dependencies: tuple[Dependency, ...] = ()

    def __post_init__(self) -> None:
        _tuple(self.inputs, "action inputs")
        _tuple(self.results, "action results")
        _frozenset(self.required_authority, "required authority")
        _tuple(self.conditions, "action conditions")
        _tuple(self.expected_effects, "expected effects")
        _tuple(self.dependencies, "action dependencies")
        if not self.results:
            raise ModelInvariantError("an action contract requires a result space")
        if any(not item.strip() for item in self.required_authority):
            raise ModelInvariantError("authority evidence names must not be empty")
        if any(not item.strip() for item in (*self.conditions, *self.expected_effects)):
            raise ModelInvariantError("action conditions and effects must not be empty")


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


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolutionStep:
    context_id: str
    exposed_name: Name
    meaning_key: MeaningKey
    provenance: tuple[Provenance, ...]

    def __post_init__(self) -> None:
        _nonempty(self.context_id, "resolution context identifier")
        _tuple(self.provenance, "resolution provenance")
        if not self.provenance:
            raise ModelInvariantError("a resolution step requires provenance")


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolutionTrace:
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
    current: Value | None
    definition: SemanticDefinition | None
    trace: ResolutionTrace

    def __post_init__(self) -> None:
        _tuple(self.path, "resolved location path")
        if not self.path:
            raise ModelInvariantError("a resolved location requires a path")
        if self.definition is not None and self.definition.kind is not DefinitionKind.VALUE:
            raise ModelInvariantError("a resolved location must identify a value")


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedOperation:
    receiver: Value
    definition: SemanticDefinition
    contract: OperationContract
    implementation: OperationImplementation
    trace: ResolutionTrace

    def __post_init__(self) -> None:
        if self.definition.kind is not DefinitionKind.OPERATION:
            raise ModelInvariantError("resolved operation requires an operation definition")
        keys = {
            self.definition.meaning_key,
            self.contract.meaning_key,
            self.implementation.operation,
        }
        if len(keys) != 1:
            raise ModelInvariantError("resolved operation semantic identities must agree")


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedAction:
    receiver: Value
    definition: SemanticDefinition
    contract: ActionContract
    trace: ResolutionTrace

    def __post_init__(self) -> None:
        if self.definition.kind is not DefinitionKind.ACTION:
            raise ModelInvariantError("resolved action requires an action definition")
        if self.definition.meaning_key != self.contract.meaning_key:
            raise ModelInvariantError("resolved action semantic identities must agree")


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedContext:
    context: CoherentContext
    definition: SemanticDefinition | None
    trace: ResolutionTrace

    def __post_init__(self) -> None:
        if self.definition is not None and self.definition.kind is not DefinitionKind.CONTEXT:
            raise ModelInvariantError("resolved context requires a context definition")


@dataclass(frozen=True, slots=True, kw_only=True)
class ValueProduced:
    value: Value
    cost: CostExplanation | None = None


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
    action: ResolvedAction
    arguments: tuple[Value, ...]
    actor: ActingContext
    expected_effects: tuple[str, ...]

    def __post_init__(self) -> None:
        _nonempty(self.identifier, "action proposal identifier")
        _tuple(self.arguments, "action proposal arguments")
        _tuple(self.expected_effects, "action proposal expected effects")


@dataclass(frozen=True, slots=True, kw_only=True)
class Admitted:
    proposal_id: str
    reason: str

    def __post_init__(self) -> None:
        _nonempty(self.proposal_id, "proposal identifier")
        _nonempty(self.reason, "admission reason")


@dataclass(frozen=True, slots=True, kw_only=True)
class Denied:
    proposal_id: str
    reason: str
    missing_authority: frozenset[str]

    def __post_init__(self) -> None:
        _nonempty(self.proposal_id, "proposal identifier")
        _nonempty(self.reason, "denial reason")
        _frozenset(self.missing_authority, "missing authority")
        if not self.missing_authority:
            raise ModelInvariantError("denial requires missing authority evidence")


@dataclass(frozen=True, slots=True, kw_only=True)
class Refused:
    proposal_id: str
    reason: str
    failed_conditions: tuple[str, ...]

    def __post_init__(self) -> None:
        _nonempty(self.proposal_id, "proposal identifier")
        _nonempty(self.reason, "refusal reason")
        _tuple(self.failed_conditions, "failed conditions")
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
    system: Name
    description: str
    before_revision: int
    after_revision: int

    def __post_init__(self) -> None:
        _nonempty(self.description, "system change description")
        if self.before_revision < 0 or self.after_revision < 0:
            raise ModelInvariantError("system revisions must be non-negative")
        if self.before_revision == self.after_revision:
            raise ModelInvariantError("a system change requires different revisions")


class MessengerMode(StrEnum):
    SUCCESS = "success"
    DENIED = "denied"
    REFUSED = "refused"
    FAILED = "failed"
    PARTIAL = "partial"


@dataclass(frozen=True, slots=True, kw_only=True)
class Delivery:
    identifier: str
    payload: TextValue
    complete: bool

    def __post_init__(self) -> None:
        _nonempty(self.identifier, "delivery identifier")
        if not isinstance(self.complete, bool):
            raise ModelInvariantError("delivery completeness must be logical")


@dataclass(frozen=True, slots=True, kw_only=True)
class MessengerState:
    deliveries: tuple[Delivery, ...] = ()
    next_receipt: int = 1

    def __post_init__(self) -> None:
        _tuple(self.deliveries, "deliveries")
        if self.next_receipt < 1:
            raise ModelInvariantError("next receipt number must be positive")
        identifiers = tuple(delivery.identifier for delivery in self.deliveries)
        if len(identifiers) != len(set(identifiers)):
            raise ModelInvariantError("delivery identifiers must be unique")


class StageKind(StrEnum):
    SOURCE = "source"
    PARSED = "parsed"
    RESOLVED = "resolved"
    CHECKED = "checked"
    LOCATION_VALIDATED = "location_validated"
    VALUE_EVALUATED = "value_evaluated"
    ACTION_PROPOSED = "action_proposed"
    APPRAISED = "appraised"
    ACTION_EXECUTED = "action_executed"
    SYSTEM_OBSERVED = "system_observed"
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
        return next(
            (
                record
                for record in reversed(self.records)
                if isinstance(record, (Admitted, Denied, Refused))
            ),
            None,
        )

    @property
    def execution_outcome(self) -> ExecutionOutcome | None:
        return next(
            (
                record
                for record in reversed(self.records)
                if isinstance(
                    record,
                    (ActionSucceeded, OperationalFailure, PartialCompletion),
                )
            ),
            None,
        )

    @property
    def outcome(self) -> ExpressionResult | AppraisalJudgment | ExecutionOutcome | None:
        return self.execution_outcome or self.judgment or self.expression_result

    @property
    def local_changes(self) -> tuple[LocalChange, ...]:
        return tuple(record for record in self.records if isinstance(record, LocalChange))

    @property
    def system_changes(self) -> tuple[SystemChange, ...]:
        return tuple(record for record in self.records if isinstance(record, SystemChange))

    @property
    def cost_dependencies(self) -> tuple[Dependency, ...]:
        dependencies: list[Dependency] = []
        for record in self.records:
            if isinstance(record, (ValueProduced, Absent)) and record.cost is not None:
                dependencies.extend(record.cost.dependencies)
            elif isinstance(record, ActionProposal):
                dependencies.extend(record.action.contract.dependencies)
        return tuple(dict.fromkeys(dependencies))


__all__ = [
    "Absent",
    "ActingContext",
    "ActionContract",
    "ActionProposal",
    "ActionSucceeded",
    "ActionSyntax",
    "Admitted",
    "ApplicationSyntax",
    "AppraisalJudgment",
    "ArgumentSyntax",
    "Binding",
    "CoherentContext",
    "CollectionValue",
    "ContextConflict",
    "ContextDraft",
    "ContractCheck",
    "CostExplanation",
    "DefinitionConflictError",
    "DefinitionKind",
    "DefinitionRegistry",
    "Delivery",
    "Denied",
    "Dependency",
    "ExecutionOutcome",
    "ExpressionResult",
    "FormSyntax",
    "IntegerSyntax",
    "IntegerValue",
    "Invalid",
    "LocalChange",
    "LocalState",
    "LogicValue",
    "MapValue",
    "MeaningKey",
    "MessengerMode",
    "MessengerState",
    "ModelInvariantError",
    "Name",
    "NameSyntax",
    "ObjectValue",
    "OperationContract",
    "OperationImplementation",
    "OperationalFailure",
    "PartialCompletion",
    "PathSyntax",
    "PipelineArtifact",
    "PipelineReport",
    "Provenance",
    "ReceiptValue",
    "Refused",
    "RelationshipCandidate",
    "RelationshipOrigin",
    "ResolutionStep",
    "ResolutionTrace",
    "ResolvedAction",
    "ResolvedContext",
    "ResolvedLocation",
    "ResolvedOperation",
    "ResolvedValue",
    "ResultCase",
    "SemanticDefinition",
    "SourceDocument",
    "SourcePosition",
    "SourceSpan",
    "StageKind",
    "SystemChange",
    "TextValue",
    "UpdateSyntax",
    "Value",
    "ValueKind",
    "ValueProduced",
    "ValueRequirement",
    "create_meaning_key",
]
