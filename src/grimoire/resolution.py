"""Semantic-only typed resolution with complete source and provenance evidence."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, cast

from grimoire.model import (
    ActionContract,
    ActionSyntax,
    ApplicationSyntax,
    CoherentContext,
    ContractCheck,
    DefinitionKind,
    DefinitionRegistry,
    FormSyntax,
    InputObligation,
    IntegerSyntax,
    IntegerValue,
    LocalState,
    MeaningKey,
    Name,
    NameSyntax,
    OperationContract,
    PathSyntax,
    Provenance,
    RelationshipCandidate,
    ResolutionAnchor,
    ResolutionStep,
    ResolutionTrace,
    ResolvedAction,
    ResolvedContext,
    ResolvedInput,
    ResolvedLocation,
    ResolvedOperation,
    ResolvedValue,
    SemanticDefinition,
    SourceSpan,
    UnboundLocationAnchor,
)


class _RootBinding(Protocol):
    name: Name
    definition: SemanticDefinition
    context_id: str
    provenance: tuple[Provenance, ...]


class ResolutionWorld(Protocol):
    """Read-only world surface required by semantic resolution."""

    @property
    def registry(self) -> DefinitionRegistry: ...

    @property
    def local_state(self) -> LocalState: ...

    def root(self, name: Name | str) -> object | None: ...

    def context(self, identifier: str) -> CoherentContext | None: ...

    def action_contract(self, meaning_key: MeaningKey) -> ActionContract | None: ...


class ResolutionError(ValueError):
    """A source-located failure to establish one typed meaning."""

    __slots__ = ("reason", "span")

    reason: str
    span: SourceSpan

    def __init__(self, *, span: SourceSpan, reason: str) -> None:
        self.span = span
        self.reason = reason
        super().__init__(f"{span.source_id}:{span.start.line}:{span.start.column}: {reason}")


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedApplication:
    """An application whose meaning and input origins are explicit but unplanned."""

    target: ResolvedOperation | ResolvedAction
    arguments: tuple[ResolvedInput, ...]
    trace: ResolutionTrace

    def __post_init__(self) -> None:
        if not isinstance(self.arguments, tuple):
            raise TypeError("resolved arguments must be an immutable tuple")
        if self.trace != self.target.trace:
            raise ValueError("application and target resolution traces must agree")


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedExpressionForm:
    application: ResolvedApplication


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedActionForm:
    application: ResolvedApplication


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedUpdateForm:
    location: ResolvedLocation
    application: ResolvedApplication
    action_requested: bool


type ResolvedForm = ResolvedExpressionForm | ResolvedActionForm | ResolvedUpdateForm


@dataclass(frozen=True, slots=True, kw_only=True)
class CheckedForm:
    resolved: ResolvedForm
    contract: ContractCheck


@dataclass(frozen=True, slots=True, kw_only=True)
class _Cursor:
    root: ResolvedValue | ResolvedContext
    context: CoherentContext
    definition: SemanticDefinition
    category: DefinitionKind
    trace: ResolutionTrace


def _context(world: ResolutionWorld, identifier: str, span: SourceSpan) -> CoherentContext:
    result = world.context(identifier)
    if result is None:
        raise ResolutionError(span=span, reason=f"semantic context {identifier!r} is unavailable")
    return result


def _root_binding(syntax: NameSyntax, world: ResolutionWorld) -> _RootBinding:
    candidate = world.root(syntax.name)
    if candidate is None:
        raise ResolutionError(
            span=syntax.span,
            reason=f"unknown root name {syntax.name.text!r}",
        )
    return cast(_RootBinding, candidate)


def resolve_root(
    syntax: NameSyntax,
    world: ResolutionWorld,
) -> ResolvedValue | ResolvedContext:
    """Resolve one root binding and preserve its binding provenance as an anchor."""

    binding = _root_binding(syntax, world)
    context = _context(world, binding.context_id, syntax.span)
    anchor = ResolutionAnchor(
        root_name=binding.name,
        context_id=binding.context_id,
        definition=binding.definition,
        binding_provenance=binding.provenance,
    )
    trace = ResolutionTrace(anchor=anchor)
    if binding.definition.kind is DefinitionKind.CONTEXT:
        return ResolvedContext(
            context=context,
            definition=binding.definition,
            trace=trace,
        )
    if binding.definition.kind is not DefinitionKind.VALUE:
        raise ResolutionError(span=syntax.span, reason="a root must expose a value or context")
    value = world.local_state.get(binding.name)
    if value is None:
        raise ResolutionError(
            span=syntax.span,
            reason=f"root value {binding.name.text!r} has no local binding",
        )
    return ResolvedValue(value=value, definition=binding.definition, trace=trace)


def _root_cursor(syntax: NameSyntax, world: ResolutionWorld) -> _Cursor:
    root = resolve_root(syntax, world)
    if isinstance(root, ResolvedValue):
        anchor = root.trace.anchor
        if not isinstance(anchor, ResolutionAnchor):
            raise AssertionError("a resolved root value must have a bound anchor")
        return _Cursor(
            root=root,
            context=_context(world, anchor.context_id, syntax.span),
            definition=root.definition,
            category=DefinitionKind.VALUE,
            trace=root.trace,
        )
    return _Cursor(
        root=root,
        context=root.context,
        definition=cast(SemanticDefinition, root.definition),
        category=DefinitionKind.CONTEXT,
        trace=root.trace,
    )


def _relationship(
    cursor: _Cursor,
    segment: NameSyntax,
    world: ResolutionWorld,
) -> tuple[SemanticDefinition, RelationshipCandidate, ResolutionTrace]:
    relationship = cursor.context.resolve(segment.name)
    if relationship is None:
        raise ResolutionError(
            span=segment.span,
            reason=(
                f"context {cursor.context.identifier!r} exposes no relationship "
                f"named {segment.name.text!r}"
            ),
        )
    definition = world.registry.get(relationship.meaning_key)
    if definition is None:
        raise ResolutionError(
            span=segment.span,
            reason=f"relationship {segment.name.text!r} has no registered meaning",
        )
    if relationship.contract.kind is not definition.kind:
        raise ResolutionError(
            span=segment.span,
            reason="relationship contract and registered meaning categories disagree",
        )
    step = ResolutionStep(
        context_id=cursor.context.identifier,
        exposed_name=relationship.exposed_name,
        meaning_key=relationship.meaning_key,
        contract=relationship.contract,
        realization_ids=relationship.realization_ids,
        provenance=relationship.provenance,
    )
    return (
        definition,
        relationship,
        ResolutionTrace(anchor=cursor.trace.anchor, steps=(*cursor.trace.steps, step)),
    )


def _advance_semantic(
    cursor: _Cursor,
    segment: NameSyntax,
    world: ResolutionWorld,
) -> _Cursor:
    definition, relationship, trace = _relationship(cursor, segment, world)
    if definition.kind not in {DefinitionKind.VALUE, DefinitionKind.CONTEXT}:
        raise ResolutionError(
            span=segment.span,
            reason=(
                f"{definition.kind.value} relationship {segment.name.text!r} "
                "cannot be traversed as context"
            ),
        )
    if definition.kind is DefinitionKind.VALUE and cursor.category is not DefinitionKind.VALUE:
        raise ResolutionError(
            span=segment.span,
            reason="a structural relationship requires a value receiver",
        )
    next_context_id = relationship.contract.result_context_id
    if next_context_id is None:
        raise ResolutionError(
            span=segment.span,
            reason="a traversable relationship must declare its result context",
        )
    return _Cursor(
        root=cursor.root,
        context=_context(world, next_context_id, segment.span),
        definition=definition,
        category=definition.kind,
        trace=trace,
    )


def _semantic_path(syntax: PathSyntax, world: ResolutionWorld) -> _Cursor:
    cursor = _root_cursor(syntax.segments[0], world)
    for segment in syntax.segments[1:]:
        cursor = _advance_semantic(cursor, segment, world)
    return cursor


def resolve_path(
    syntax: PathSyntax,
    world: ResolutionWorld,
) -> ResolvedValue | ResolvedContext:
    """Resolve a root or context path; nested values require explicit planning."""

    cursor = _semantic_path(syntax, world)
    if not cursor.trace.steps:
        return cursor.root
    if cursor.category is DefinitionKind.CONTEXT:
        return ResolvedContext(
            context=cursor.context,
            definition=cursor.definition,
            trace=cursor.trace,
        )
    raise ResolutionError(
        span=syntax.span,
        reason="a nested value path requires realization planning before materialization",
    )


def resolve_value(syntax: PathSyntax, world: ResolutionWorld) -> ResolvedValue:
    """Resolve an already-material root value without selecting a realization."""

    result = resolve_path(syntax, world)
    if isinstance(result, ResolvedContext):
        raise ResolutionError(span=syntax.span, reason="path resolves to a context, not a value")
    return result


def resolve_context(syntax: PathSyntax, world: ResolutionWorld) -> ResolvedContext:
    """Resolve a context path without materializing any realization."""

    cursor = _semantic_path(syntax, world)
    if cursor.category is not DefinitionKind.CONTEXT:
        raise ResolutionError(span=syntax.span, reason="path resolves to a value, not a context")
    return ResolvedContext(
        context=cursor.context,
        definition=cursor.definition,
        trace=cursor.trace,
    )


def resolve_location(syntax: PathSyntax, world: ResolutionWorld) -> ResolvedLocation:
    """Resolve a location semantically; materialization belongs to planning."""

    names = tuple(segment.name for segment in syntax.segments)
    if len(syntax.segments) == 1 and world.root(names[0]) is None:
        return ResolvedLocation(
            path=names,
            root=None,
            definition=None,
            trace=ResolutionTrace(
                anchor=UnboundLocationAnchor(
                    root_name=names[0],
                    source_span=syntax.segments[0].span,
                )
            ),
        )
    cursor = _semantic_path(syntax, world)
    if cursor.category is DefinitionKind.CONTEXT:
        raise ResolutionError(
            span=syntax.span,
            reason="a context is not a replaceable structural location",
        )
    if not isinstance(cursor.root, ResolvedValue):
        raise ResolutionError(
            span=syntax.span,
            reason="a replaceable location must begin at a value binding",
        )
    return ResolvedLocation(
        path=names,
        root=cursor.root,
        definition=cursor.definition,
        trace=cursor.trace,
    )


def _terminal_target(
    cursor: _Cursor,
    terminal: NameSyntax,
    world: ResolutionWorld,
) -> ResolvedOperation | ResolvedAction:
    definition, relationship, trace = _relationship(cursor, terminal, world)
    if cursor.category is not DefinitionKind.VALUE:
        raise ResolutionError(span=terminal.span, reason="an application requires a value receiver")
    if definition.kind is DefinitionKind.OPERATION:
        return ResolvedOperation(
            root=cursor.root,
            definition=definition,
            contract=OperationContract(relationship=relationship.contract),
            realization_ids=relationship.realization_ids,
            trace=trace,
        )
    if definition.kind is DefinitionKind.ACTION:
        contract = world.action_contract(definition.meaning_key)
        if contract is None or contract.relationship != relationship.contract:
            raise ResolutionError(
                span=terminal.span,
                reason="action meaning has no matching shared action contract",
            )
        return ResolvedAction(
            root=cursor.root,
            definition=definition,
            contract=contract,
            realization_ids=relationship.realization_ids,
            trace=trace,
        )
    raise ResolutionError(
        span=terminal.span,
        reason=(
            f"application terminal {terminal.name.text!r} resolves as "
            f"{definition.kind.value}, not behavior"
        ),
    )


def _resolve_argument(
    syntax: NameSyntax | IntegerSyntax,
    world: ResolutionWorld,
) -> ResolvedInput:
    if isinstance(syntax, IntegerSyntax):
        return ResolvedInput(
            value=IntegerValue(value=syntax.value),
            literal_span=syntax.span,
            literal_text=syntax.text,
        )
    named = resolve_root(syntax, world)
    if isinstance(named, ResolvedContext):
        raise ResolutionError(span=syntax.span, reason="a context cannot be supplied as an input")
    return ResolvedInput(value=named.value, named_resolution=named)


def resolve_application(
    syntax: ApplicationSyntax,
    world: ResolutionWorld,
) -> ResolvedApplication:
    """Resolve meaning and evidence without choosing or invoking a realization."""

    cursor = _root_cursor(syntax.path.segments[0], world)
    for segment in syntax.path.segments[1:-1]:
        cursor = _advance_semantic(cursor, segment, world)
    target = _terminal_target(cursor, syntax.path.segments[-1], world)
    arguments = tuple(_resolve_argument(argument, world) for argument in syntax.arguments)
    return ResolvedApplication(target=target, arguments=arguments, trace=target.trace)


def resolve_form(syntax: FormSyntax, world: ResolutionWorld) -> ResolvedForm:
    """Resolve typed artifacts, resolving an update target before its right side."""

    if isinstance(syntax, ApplicationSyntax):
        return ResolvedExpressionForm(application=resolve_application(syntax, world))
    if isinstance(syntax, ActionSyntax):
        return ResolvedActionForm(application=resolve_application(syntax.application, world))
    location = resolve_location(syntax.location, world)
    if isinstance(syntax.value, ActionSyntax):
        return ResolvedUpdateForm(
            location=location,
            application=resolve_application(syntax.value.application, world),
            action_requested=True,
        )
    return ResolvedUpdateForm(
        location=location,
        application=resolve_application(syntax.value, world),
        action_requested=False,
    )


def _input_reason(
    requirement: InputObligation,
    value: ResolvedInput,
    position: str,
) -> str | None:
    named_definition = (
        None if value.named_resolution is None else value.named_resolution.definition.meaning_key
    )
    if value.value.kind in requirement.accepted_kinds:
        return None
    if named_definition is not None and named_definition in requirement.accepted_definitions:
        return None
    accepted = [kind.value for kind in requirement.accepted_kinds]
    accepted.extend(key.value for key in requirement.accepted_definitions)
    return f"{position} requires {', '.join(sorted(accepted))}; received {value.value.kind.value}"


def _argument_reasons(
    contract: OperationContract | ActionContract,
    arguments: tuple[ResolvedInput, ...],
) -> tuple[str, ...]:
    reasons: list[str] = []
    if len(arguments) != len(contract.inputs):
        reasons.append(f"expected {len(contract.inputs)} arguments; received {len(arguments)}")
    for index, (requirement, value) in enumerate(
        zip(contract.inputs, arguments, strict=False),
        start=1,
    ):
        reason = _input_reason(requirement, value, f"argument {index}")
        if reason is not None:
            reasons.append(reason)
    return tuple(reasons)


def check_application(application: ResolvedApplication, *, action_requested: bool) -> ContractCheck:
    """Check invocation mode, arity, and input evidence without planning or execution."""

    target = application.target
    reasons: list[str] = []
    if isinstance(target, ResolvedAction) and not action_requested:
        reasons.append("an action relationship requires 'do'")
    elif isinstance(target, ResolvedOperation) and action_requested:
        reasons.append("a pure operation cannot be invoked with 'do'")
    reasons.extend(_argument_reasons(target.contract, application.arguments))
    return ContractCheck(valid=not reasons, reasons=tuple(reasons))


def check_resolved_form(resolved: ResolvedForm) -> ContractCheck:
    if isinstance(resolved, ResolvedExpressionForm):
        return check_application(resolved.application, action_requested=False)
    if isinstance(resolved, ResolvedActionForm):
        return check_application(resolved.application, action_requested=True)
    return check_application(resolved.application, action_requested=resolved.action_requested)


def check_form(syntax: FormSyntax, world: ResolutionWorld) -> CheckedForm:
    resolved = resolve_form(syntax, world)
    return CheckedForm(resolved=resolved, contract=check_resolved_form(resolved))


__all__ = [
    "CheckedForm",
    "ResolutionError",
    "ResolutionWorld",
    "ResolvedActionForm",
    "ResolvedApplication",
    "ResolvedExpressionForm",
    "ResolvedForm",
    "ResolvedUpdateForm",
    "check_application",
    "check_form",
    "check_resolved_form",
    "resolve_application",
    "resolve_context",
    "resolve_form",
    "resolve_location",
    "resolve_path",
    "resolve_root",
    "resolve_value",
]
