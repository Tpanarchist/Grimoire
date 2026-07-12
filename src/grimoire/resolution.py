"""Typed, provenance-preserving left-fold resolution and contract checking."""

from __future__ import annotations

from dataclasses import dataclass
from typing import cast

from grimoire.model import (
    ActionContract,
    ActionSyntax,
    ApplicationSyntax,
    CoherentContext,
    ContractCheck,
    DefinitionKind,
    FormSyntax,
    IntegerSyntax,
    IntegerValue,
    Name,
    NameSyntax,
    ObjectValue,
    OperationContract,
    PathSyntax,
    Provenance,
    ResolutionStep,
    ResolutionTrace,
    ResolvedAction,
    ResolvedContext,
    ResolvedLocation,
    ResolvedOperation,
    ResolvedValue,
    SemanticDefinition,
    SourceSpan,
    Value,
    ValueRequirement,
)
from grimoire.world import (
    ActionTarget,
    ContextTarget,
    OperationTarget,
    RootContextBinding,
    RuntimeWorld,
    StructuralTarget,
)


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
    """An application whose receiver, relationship, and inputs are explicit."""

    target: ResolvedOperation | ResolvedAction
    arguments: tuple[Value, ...]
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
class _ValueCursor:
    value: Value
    definition: SemanticDefinition
    context: CoherentContext
    trace: ResolutionTrace


@dataclass(frozen=True, slots=True, kw_only=True)
class _ContextCursor:
    context: CoherentContext
    definition: SemanticDefinition | None
    trace: ResolutionTrace


type _Cursor = _ValueCursor | _ContextCursor


def _context(world: RuntimeWorld, identifier: str, span: SourceSpan) -> CoherentContext:
    result = world.context(identifier)
    if result is None:
        raise ResolutionError(
            span=span,
            reason=f"semantic context {identifier!r} is unavailable",
        )
    return result


def _root_cursor(root_syntax: NameSyntax, world: RuntimeWorld) -> _ValueCursor | _ContextCursor:
    root = world.root(root_syntax.name)
    if root is None:
        raise ResolutionError(
            span=root_syntax.span,
            reason=f"unknown root name {root_syntax.name.text!r}",
        )
    context = _context(world, root.context_id, root_syntax.span)
    trace = ResolutionTrace()
    if isinstance(root, RootContextBinding):
        return _ContextCursor(
            context=context,
            definition=root.definition,
            trace=trace,
        )

    value = world.local_state.get(root.name)
    if value is None:
        raise ResolutionError(
            span=root_syntax.span,
            reason=f"root value {root.name.text!r} has no local binding",
        )
    return _ValueCursor(
        value=value,
        definition=root.definition,
        context=context,
        trace=trace,
    )


def _step_trace(
    cursor: _Cursor,
    relationship_name: Name,
    meaning: SemanticDefinition,
    provenance: tuple[Provenance, ...],
) -> ResolutionTrace:
    return ResolutionTrace(
        steps=(
            *cursor.trace.steps,
            ResolutionStep(
                context_id=cursor.context.identifier,
                exposed_name=relationship_name,
                meaning_key=meaning.meaning_key,
                provenance=provenance,
            ),
        )
    )


def _relationship(
    cursor: _Cursor,
    segment: NameSyntax,
    world: RuntimeWorld,
) -> tuple[SemanticDefinition, tuple[str, ...], tuple[str, ...], ResolutionTrace]:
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
    trace = _step_trace(
        cursor,
        relationship.exposed_name,
        definition,
        relationship.provenance,
    )
    return definition, relationship.target_ids, relationship.contract_ids, trace


def _structural_target(
    *,
    target_ids: tuple[str, ...],
    definition: SemanticDefinition,
    world: RuntimeWorld,
    span: SourceSpan,
) -> StructuralTarget:
    candidates = tuple(
        candidate
        for identifier in target_ids
        for candidate in (world.structural_target(identifier),)
        if candidate is not None and candidate.definition.meaning_key == definition.meaning_key
    )
    if not candidates:
        raise ResolutionError(span=span, reason="value relationship has no linked target")
    return candidates[0]


def _context_target(
    *,
    target_ids: tuple[str, ...],
    definition: SemanticDefinition,
    world: RuntimeWorld,
    span: SourceSpan,
) -> ContextTarget:
    candidates = tuple(
        candidate
        for identifier in target_ids
        for candidate in (world.context_target(identifier),)
        if candidate is not None and candidate.definition.meaning_key == definition.meaning_key
    )
    if not candidates:
        raise ResolutionError(span=span, reason="context relationship has no linked target")
    return candidates[0]


def _fold_value_or_context(
    cursor: _Cursor,
    segment: NameSyntax,
    world: RuntimeWorld,
) -> _Cursor:
    definition, target_ids, _contract_ids, trace = _relationship(cursor, segment, world)
    if definition.kind is DefinitionKind.VALUE:
        if not isinstance(cursor, _ValueCursor) or not isinstance(cursor.value, ObjectValue):
            raise ResolutionError(
                span=segment.span,
                reason="a structural relationship requires an object receiver",
            )
        structural_target = _structural_target(
            target_ids=target_ids,
            definition=definition,
            world=world,
            span=segment.span,
        )
        value = cursor.value.field(structural_target.field)
        if value is None:
            raise ResolutionError(
                span=segment.span,
                reason=(f"declared structural field {structural_target.field.text!r} is absent"),
            )
        return _ValueCursor(
            value=value,
            definition=definition,
            context=_context(world, structural_target.next_context_id, segment.span),
            trace=trace,
        )
    if definition.kind is DefinitionKind.CONTEXT:
        context_target = _context_target(
            target_ids=target_ids,
            definition=definition,
            world=world,
            span=segment.span,
        )
        return _ContextCursor(
            context=_context(world, context_target.context_id, segment.span),
            definition=definition,
            trace=trace,
        )
    raise ResolutionError(
        span=segment.span,
        reason=(
            f"{definition.kind.value} relationship {segment.name.text!r} "
            "cannot be traversed as a value or context"
        ),
    )


def resolve_path(syntax: PathSyntax, world: RuntimeWorld) -> ResolvedValue | ResolvedContext:
    """Resolve a path as an explicit left fold over coherent contexts."""

    cursor: _Cursor = _root_cursor(syntax.segments[0], world)
    for segment in syntax.segments[1:]:
        cursor = _fold_value_or_context(cursor, segment, world)
    if isinstance(cursor, _ValueCursor):
        return ResolvedValue(
            value=cursor.value,
            definition=cursor.definition,
            trace=cursor.trace,
        )
    return ResolvedContext(
        context=cursor.context,
        definition=cursor.definition,
        trace=cursor.trace,
    )


def resolve_value(syntax: PathSyntax, world: RuntimeWorld) -> ResolvedValue:
    result = resolve_path(syntax, world)
    if isinstance(result, ResolvedContext):
        raise ResolutionError(span=syntax.span, reason="path resolves to a context, not a value")
    return result


def resolve_context(syntax: PathSyntax, world: RuntimeWorld) -> ResolvedContext:
    result = resolve_path(syntax, world)
    if isinstance(result, ResolvedValue):
        raise ResolutionError(span=syntax.span, reason="path resolves to a value, not a context")
    return result


def resolve_location(syntax: PathSyntax, world: RuntimeWorld) -> ResolvedLocation:
    """Resolve a root creation or an existing immutable structural location."""

    names = tuple(segment.name for segment in syntax.segments)
    if len(syntax.segments) == 1:
        root = world.root(names[0])
        if root is None:
            return ResolvedLocation(
                path=names,
                current=world.local_state.get(names[0]),
                definition=None,
                trace=ResolutionTrace(),
            )
        if isinstance(root, RootContextBinding):
            raise ResolutionError(
                span=syntax.span,
                reason="a semantic context is not a replaceable location",
            )
        current = world.local_state.get(root.name)
        if current is None:
            raise ResolutionError(
                span=syntax.span,
                reason="an established root location has no current value",
            )
        return ResolvedLocation(
            path=names,
            current=current,
            definition=root.definition,
            trace=ResolutionTrace(),
        )

    cursor: _Cursor = _root_cursor(syntax.segments[0], world)
    for segment in syntax.segments[1:]:
        cursor = _fold_value_or_context(cursor, segment, world)
        if isinstance(cursor, _ContextCursor):
            raise ResolutionError(
                span=segment.span,
                reason="a context is not a replaceable structural location",
            )
    cursor = cast("_ValueCursor", cursor)
    return ResolvedLocation(
        path=names,
        current=cursor.value,
        definition=cursor.definition,
        trace=cursor.trace,
    )


def _operation_target(
    *,
    target_ids: tuple[str, ...],
    contract_ids: tuple[str, ...],
    definition: SemanticDefinition,
    world: RuntimeWorld,
    span: SourceSpan,
) -> OperationTarget:
    candidates = tuple(
        candidate
        for identifier in target_ids
        for candidate in (world.operation_target(identifier),)
        if candidate is not None
        and candidate.definition.meaning_key == definition.meaning_key
        and candidate.contract_id in contract_ids
    )
    if not candidates:
        raise ResolutionError(span=span, reason="operation has no linked implementation")
    return candidates[0]


def _action_target(
    *,
    target_ids: tuple[str, ...],
    contract_ids: tuple[str, ...],
    definition: SemanticDefinition,
    world: RuntimeWorld,
    span: SourceSpan,
) -> ActionTarget:
    candidates = tuple(
        candidate
        for identifier in target_ids
        for candidate in (world.action_target(identifier),)
        if candidate is not None
        and candidate.definition.meaning_key == definition.meaning_key
        and candidate.contract_id in contract_ids
    )
    if not candidates:
        raise ResolutionError(span=span, reason="action has no linked adapter")
    return candidates[0]


def _terminal_application_target(
    cursor: _Cursor,
    terminal: NameSyntax,
    world: RuntimeWorld,
) -> ResolvedOperation | ResolvedAction:
    definition, target_ids, contract_ids, trace = _relationship(cursor, terminal, world)
    if not isinstance(cursor, _ValueCursor):
        raise ResolutionError(
            span=terminal.span,
            reason="an application requires a value receiver",
        )
    if definition.kind is DefinitionKind.OPERATION:
        operation_target = _operation_target(
            target_ids=target_ids,
            contract_ids=contract_ids,
            definition=definition,
            world=world,
            span=terminal.span,
        )
        return ResolvedOperation(
            receiver=cursor.value,
            definition=definition,
            contract=operation_target.contract,
            implementation=operation_target.implementation,
            trace=trace,
        )
    if definition.kind is DefinitionKind.ACTION:
        action_target = _action_target(
            target_ids=target_ids,
            contract_ids=contract_ids,
            definition=definition,
            world=world,
            span=terminal.span,
        )
        return ResolvedAction(
            receiver=cursor.value,
            definition=definition,
            contract=action_target.contract,
            trace=trace,
        )
    raise ResolutionError(
        span=terminal.span,
        reason=(
            f"application terminal {terminal.name.text!r} resolves as "
            f"{definition.kind.value}, not behavior"
        ),
    )


def _resolve_argument(syntax: NameSyntax | IntegerSyntax, world: RuntimeWorld) -> Value:
    if isinstance(syntax, IntegerSyntax):
        return IntegerValue(value=syntax.value)
    root = world.root(syntax.name)
    if root is None:
        raise ResolutionError(
            span=syntax.span,
            reason=f"unknown argument name {syntax.name.text!r}",
        )
    if isinstance(root, RootContextBinding):
        raise ResolutionError(
            span=syntax.span,
            reason="a context cannot be supplied as a value argument",
        )
    value = world.local_state.get(root.name)
    if value is None:
        raise ResolutionError(
            span=syntax.span,
            reason=f"argument {syntax.name.text!r} has no local value",
        )
    return value


def resolve_application(syntax: ApplicationSyntax, world: RuntimeWorld) -> ResolvedApplication:
    """Resolve an application without yet deciding whether ``do`` was used."""

    cursor: _Cursor = _root_cursor(syntax.path.segments[0], world)
    for segment in syntax.path.segments[1:-1]:
        cursor = _fold_value_or_context(cursor, segment, world)
    target = _terminal_application_target(cursor, syntax.path.segments[-1], world)
    arguments = tuple(_resolve_argument(argument, world) for argument in syntax.arguments)
    return ResolvedApplication(
        target=target,
        arguments=arguments,
        trace=target.trace,
    )


def resolve_form(syntax: FormSyntax, world: RuntimeWorld) -> ResolvedForm:
    """Resolve all typed artifacts, validating update targets before right sides."""

    if isinstance(syntax, ApplicationSyntax):
        return ResolvedExpressionForm(
            application=resolve_application(syntax, world),
        )
    if isinstance(syntax, ActionSyntax):
        return ResolvedActionForm(
            application=resolve_application(syntax.application, world),
        )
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


def _requirement_reason(requirement: ValueRequirement, value: Value, position: str) -> str | None:
    if value.kind in requirement.accepted_kinds:
        return None
    accepted = ", ".join(sorted(kind.value for kind in requirement.accepted_kinds))
    return f"{position} requires {accepted}; received {value.kind.value}"


def _contract_reasons(
    contract: OperationContract | ActionContract,
    receiver: Value,
    arguments: tuple[Value, ...],
) -> tuple[str, ...]:
    reasons: list[str] = []
    receiver_reason = _requirement_reason(contract.receiver, receiver, "receiver")
    if receiver_reason is not None:
        reasons.append(receiver_reason)
    if len(arguments) != len(contract.inputs):
        reasons.append(f"expected {len(contract.inputs)} arguments; received {len(arguments)}")
    for index, (requirement, value) in enumerate(
        zip(contract.inputs, arguments, strict=False), start=1
    ):
        reason = _requirement_reason(requirement, value, f"argument {index}")
        if reason is not None:
            reasons.append(reason)
    return tuple(reasons)


def check_application(application: ResolvedApplication, *, action_requested: bool) -> ContractCheck:
    """Check call mode, receiver, arity, and input kinds without executing."""

    target = application.target
    reasons: list[str] = []
    if isinstance(target, ResolvedAction) and not action_requested:
        reasons.append("an action relationship requires 'do'")
    elif isinstance(target, ResolvedOperation) and action_requested:
        reasons.append("a pure operation cannot be invoked with 'do'")
    reasons.extend(_contract_reasons(target.contract, target.receiver, application.arguments))
    if reasons:
        return ContractCheck(valid=False, reasons=tuple(reasons))
    return ContractCheck(valid=True)


def check_resolved_form(resolved: ResolvedForm) -> ContractCheck:
    if isinstance(resolved, ResolvedExpressionForm):
        return check_application(resolved.application, action_requested=False)
    if isinstance(resolved, ResolvedActionForm):
        return check_application(resolved.application, action_requested=True)
    return check_application(
        resolved.application,
        action_requested=resolved.action_requested,
    )


def check_form(syntax: FormSyntax, world: RuntimeWorld) -> CheckedForm:
    resolved = resolve_form(syntax, world)
    return CheckedForm(resolved=resolved, contract=check_resolved_form(resolved))


__all__ = [
    "CheckedForm",
    "ResolutionError",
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
    "resolve_value",
]
