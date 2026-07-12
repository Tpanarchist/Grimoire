from __future__ import annotations

from dataclasses import dataclass, replace
from typing import cast

import pytest

from grimoire.context import finalize_context
from grimoire.model import (
    ActionContract,
    ApplicationSyntax,
    Binding,
    CoherentContext,
    CollectionValue,
    ContextDraft,
    DefinitionKind,
    DefinitionRegistry,
    InputObligation,
    IntegerValue,
    LocalState,
    MeaningKey,
    Name,
    ObjectValue,
    Provenance,
    RelationshipCandidate,
    RelationshipContract,
    RelationshipOrigin,
    ResolutionAnchor,
    ResolutionTrace,
    ResolvedAction,
    ResolvedContext,
    ResolvedInput,
    ResolvedOperation,
    ResolvedValue,
    ResultCase,
    ResultKind,
    ResultObligation,
    SemanticDefinition,
    SourceSpan,
    TextValue,
    UnboundLocationAnchor,
    UpdateSyntax,
    ValueKind,
    create_meaning_key,
)
from grimoire.resolution import (
    ResolutionError,
    ResolvedActionForm,
    ResolvedApplication,
    ResolvedExpressionForm,
    ResolvedUpdateForm,
    check_application,
    check_form,
    resolve_application,
    resolve_context,
    resolve_form,
    resolve_location,
    resolve_root,
)
from grimoire.syntax import parse


def _key(name: str) -> MeaningKey:
    return create_meaning_key(namespace="resolution-test", name=name)


def _definition(name: str, kind: DefinitionKind) -> SemanticDefinition:
    return SemanticDefinition(
        meaning_key=_key(name),
        kind=kind,
        description=f"test meaning for {name}",
    )


def _provenance(detail: str) -> tuple[Provenance, ...]:
    return (
        Provenance(
            origin=RelationshipOrigin.STRUCTURE,
            contributor="resolution-test",
            detail=detail,
        ),
    )


def _input(name: str, *kinds: ValueKind) -> InputObligation:
    return InputObligation(
        meaning_key=_key(f"{name}-input"),
        label=Name(text=name),
        accepted_kinds=frozenset(kinds),
    )


def _result(name: str, kind: ValueKind) -> ResultObligation:
    return ResultObligation(
        meaning_key=_key(f"{name}-result"),
        cases=(
            ResultCase(
                code=Name(text="produced"),
                description="a produced value",
                kind=ResultKind.VALUE,
                value_kind=kind,
            ),
        ),
    )


def _relationship_contract(
    definition: SemanticDefinition,
    *,
    receiver: InputObligation | None,
    inputs: tuple[InputObligation, ...] = (),
    result: ResultObligation | None = None,
    result_context: str | None = None,
) -> RelationshipContract:
    return RelationshipContract(
        meaning_key=definition.meaning_key,
        kind=definition.kind,
        receiver=receiver,
        inputs=inputs,
        result=result,
        result_context_id=result_context,
    )


@dataclass(frozen=True, slots=True)
class RootBinding:
    name: Name
    definition: SemanticDefinition
    context_id: str
    provenance: tuple[Provenance, ...]


@dataclass(slots=True)
class SemanticWorld:
    registry: DefinitionRegistry
    local_state: LocalState
    roots: tuple[RootBinding, ...]
    contexts: tuple[CoherentContext, ...]
    action_contracts: tuple[ActionContract, ...]

    def root(self, name: Name | str) -> object | None:
        wanted = name.text if isinstance(name, Name) else name
        return next((item for item in self.roots if item.name.text == wanted), None)

    def context(self, identifier: str) -> CoherentContext | None:
        return next((item for item in self.contexts if item.identifier == identifier), None)

    def action_contract(self, meaning_key: MeaningKey) -> ActionContract | None:
        return next(
            (item for item in self.action_contracts if item.meaning_key == meaning_key),
            None,
        )


def _candidate(
    exposed: str,
    definition: SemanticDefinition,
    contract: RelationshipContract,
    *realizations: str,
) -> RelationshipCandidate:
    return RelationshipCandidate(
        exposed_name=Name(text=exposed),
        meaning_key=definition.meaning_key,
        contract=contract,
        provenance=_provenance(exposed),
        realization_ids=realizations,
    )


def _world() -> SemanticWorld:
    unit = _definition("unit", DefinitionKind.VALUE)
    slot = _definition("slot", DefinitionKind.VALUE)
    probe = _definition("probe", DefinitionKind.VALUE)
    device = _definition("device", DefinitionKind.VALUE)
    payload = _definition("payload", DefinitionKind.VALUE)
    includes = _definition("includes", DefinitionKind.OPERATION)
    emit = _definition("emit", DefinitionKind.ACTION)
    domain = _definition("domain", DefinitionKind.CONTEXT)
    section = _definition("section", DefinitionKind.CONTEXT)
    system = _key("system")

    slot_contract = _relationship_contract(
        slot,
        receiver=_input("object", ValueKind.OBJECT),
        result_context="collection-context",
    )
    includes_relationship = _relationship_contract(
        includes,
        receiver=_input("collection", ValueKind.COLLECTION),
        inputs=(_input("candidate", ValueKind.TEXT),),
        result=_result("logic", ValueKind.LOGIC),
    )
    emit_relationship = _relationship_contract(
        emit,
        receiver=_input("device", ValueKind.OBJECT),
        inputs=(_input("payload", ValueKind.TEXT),),
        result=_result("text", ValueKind.TEXT),
    )
    section_contract = _relationship_contract(
        section,
        receiver=None,
        result_context="section-context",
    )
    action_contract = ActionContract(relationship=emit_relationship, system=system)

    definitions = (unit, slot, probe, device, payload, includes, emit, domain, section)
    registry = DefinitionRegistry.empty()
    for definition in definitions:
        registry = registry.register(definition)

    drafts = (
        ContextDraft(
            identifier="unit-context",
            candidates=(_candidate("slot", slot, slot_contract, "slot-b", "slot-a"),),
        ),
        ContextDraft(
            identifier="collection-context",
            candidates=(
                _candidate(
                    "includes",
                    includes,
                    includes_relationship,
                    "includes-z",
                    "includes-a",
                ),
            ),
        ),
        ContextDraft(
            identifier="device-context",
            candidates=(_candidate("emit", emit, emit_relationship, "emit-v1"),),
        ),
        ContextDraft(identifier="text-context"),
        ContextDraft(
            identifier="domain-context",
            candidates=(_candidate("section", section, section_contract, "section-v1"),),
        ),
        ContextDraft(identifier="section-context"),
    )
    contexts: list[CoherentContext] = []
    for draft in drafts:
        finalized = finalize_context(draft, registry)
        assert isinstance(finalized, CoherentContext)
        contexts.append(finalized)

    roots = (
        RootBinding(Name(text="unit"), unit, "unit-context", _provenance("unit binding")),
        RootBinding(Name(text="probe"), probe, "text-context", _provenance("probe binding")),
        RootBinding(Name(text="device"), device, "device-context", _provenance("device binding")),
        RootBinding(Name(text="payload"), payload, "text-context", _provenance("payload binding")),
        RootBinding(Name(text="domain"), domain, "domain-context", _provenance("domain import")),
    )
    state = LocalState(
        bindings=(
            Binding(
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
            ),
            Binding(name=Name(text="probe"), value=TextValue(value="glyph")),
            Binding(
                name=Name(text="device"),
                value=ObjectValue(type_name=Name(text="Device")),
            ),
            Binding(name=Name(text="payload"), value=TextValue(value="hello")),
        )
    )
    return SemanticWorld(
        registry=registry,
        local_state=state,
        roots=roots,
        contexts=tuple(contexts),
        action_contracts=(action_contract,),
    )


def test_resolution_returns_shared_meaning_contract_refs_and_complete_provenance() -> None:
    syntax = parse("unit.slot.includes(probe)")
    assert isinstance(syntax, ApplicationSyntax)

    resolved = resolve_application(syntax, _world())

    assert isinstance(resolved.target, ResolvedOperation)
    assert not hasattr(resolved.target, "implementation")
    assert resolved.target.realization_ids == ("includes-a", "includes-z")
    assert isinstance(resolved.trace.anchor, ResolutionAnchor)
    assert resolved.trace.anchor.root_name == Name(text="unit")
    assert resolved.trace.anchor.binding_provenance == _provenance("unit binding")
    assert tuple(step.exposed_name.text for step in resolved.trace.steps) == (
        "slot",
        "includes",
    )
    assert resolved.trace.steps[0].realization_ids == ("slot-a", "slot-b")
    assert resolved.trace.steps[1].contract == resolved.target.contract.relationship
    assert all(step.provenance for step in resolved.trace.steps)


def test_named_and_literal_inputs_preserve_distinct_occurrence_evidence() -> None:
    named_syntax = parse("unit.slot.includes(probe)")
    literal_syntax = parse("unit.slot.includes(007)")
    assert isinstance(named_syntax, ApplicationSyntax)
    assert isinstance(literal_syntax, ApplicationSyntax)

    named = resolve_application(named_syntax, _world()).arguments[0]
    literal = resolve_application(literal_syntax, _world()).arguments[0]

    assert named.value == TextValue(value="glyph")
    assert named.named_resolution is not None
    named_anchor = named.named_resolution.trace.anchor
    assert isinstance(named_anchor, ResolutionAnchor)
    assert named_anchor.binding_provenance == _provenance("probe binding")
    assert named.literal_span is None
    assert literal.value == IntegerValue(value=7)
    assert literal.literal_text == "007"
    assert literal.literal_span == literal_syntax.arguments[0].span
    assert literal.named_resolution is None


def test_action_resolution_uses_shared_contract_without_selecting_adapter() -> None:
    resolved = resolve_form(parse("do device.emit(payload)"), _world())
    assert isinstance(resolved, ResolvedActionForm)
    assert isinstance(resolved.application.target, ResolvedAction)
    assert resolved.application.target.realization_ids == ("emit-v1",)
    assert (
        resolved.application.target.contract.relationship
        == resolved.application.trace.steps[-1].contract
    )


def test_mode_and_input_checking_fail_before_planning() -> None:
    plain_action = check_form(parse("device.emit(payload)"), _world())
    forced_operation = check_form(parse("do unit.slot.includes(probe)"), _world())
    wrong_input = check_form(parse("unit.slot.includes(7)"), _world())

    assert plain_action.contract.reasons == ("an action relationship requires 'do'",)
    assert forced_operation.contract.reasons == ("a pure operation cannot be invoked with 'do'",)
    assert wrong_input.contract.reasons == ("argument 1 requires text; received integer",)


def test_semantic_locations_do_not_materialize_before_planning() -> None:
    nested_syntax = parse("unit.slot <- unit.slot.includes(probe)")
    root_syntax = parse("created <- unit.slot.includes(probe)")
    assert isinstance(nested_syntax, UpdateSyntax)
    assert isinstance(root_syntax, UpdateSyntax)

    nested = resolve_location(nested_syntax.location, _world())
    root = resolve_location(root_syntax.location, _world())

    assert nested.root is not None
    assert nested.definition is not None
    assert nested.definition.meaning_key == _key("slot")
    assert tuple(step.exposed_name.text for step in nested.trace.steps) == ("slot",)
    assert root.root is None
    assert root.definition is None
    assert isinstance(root.trace.anchor, UnboundLocationAnchor)
    assert root.trace.anchor.source_span == root_syntax.location.segments[0].span


def test_context_resolution_is_semantic_and_typed() -> None:
    syntax = parse("domain.section.unavailable()")
    assert isinstance(syntax, ApplicationSyntax)
    path = type(syntax.path)(
        segments=syntax.path.segments[:2],
        span=SourceSpan(
            source_id=syntax.path.span.source_id,
            start=syntax.path.segments[0].span.start,
            end=syntax.path.segments[1].span.end,
        ),
    )
    resolved = resolve_context(path, _world())
    assert isinstance(resolved, ResolvedContext)
    assert resolved.context.identifier == "section-context"
    assert resolved.trace.steps[0].realization_ids == ("section-v1",)


def test_root_resolution_retains_binding_anchor() -> None:
    syntax = parse("unit.slot.includes(probe)")
    assert isinstance(syntax, ApplicationSyntax)
    root = resolve_root(syntax.path.segments[0], _world())
    assert isinstance(root, ResolvedValue)
    assert root.definition.meaning_key == _key("unit")
    assert isinstance(root.trace.anchor, ResolutionAnchor)


def test_unknown_and_invalid_categories_fail_during_typed_resolution() -> None:
    with pytest.raises(ResolutionError, match="unknown root"):
        resolve_application(parse("unknown.slot.call()"), _world())  # type: ignore[arg-type]
    with pytest.raises(ResolutionError, match="exposes no relationship"):
        resolve_application(parse("unit.unknown(probe)"), _world())  # type: ignore[arg-type]
    with pytest.raises(ResolutionError, match="context is not a replaceable"):
        syntax = parse("domain.section <- unit.slot.includes(probe)")
        assert isinstance(syntax, UpdateSyntax)
        resolve_location(syntax.location, _world())


def test_resolved_form_families_remain_statically_distinct() -> None:
    expression = resolve_form(parse("unit.slot.includes(probe)"), _world())
    action = resolve_form(parse("do device.emit(payload)"), _world())
    assert isinstance(expression, ResolvedExpressionForm)
    assert isinstance(action, ResolvedActionForm)


def test_resolved_application_rejects_mutable_arguments_and_mismatched_trace() -> None:
    syntax = parse("unit.slot.includes(probe)")
    assert isinstance(syntax, ApplicationSyntax)
    resolved = resolve_application(syntax, _world())
    with pytest.raises(TypeError, match="immutable tuple"):
        ResolvedApplication(
            target=resolved.target,
            arguments=cast(tuple[ResolvedInput, ...], list(resolved.arguments)),
            trace=resolved.trace,
        )
    with pytest.raises(ValueError, match="traces must agree"):
        ResolvedApplication(
            target=resolved.target,
            arguments=resolved.arguments,
            trace=ResolutionTrace(anchor=resolved.trace.anchor),
        )


def test_missing_context_binding_and_local_value_are_source_located() -> None:
    syntax = parse("unit.slot.includes(probe)")
    assert isinstance(syntax, ApplicationSyntax)
    world = _world()
    world.contexts = tuple(item for item in world.contexts if item.identifier != "unit-context")
    with pytest.raises(ResolutionError, match=r"unit-context.*unavailable"):
        resolve_root(syntax.path.segments[0], world)

    world = _world()
    world.local_state = LocalState(
        bindings=tuple(item for item in world.local_state.bindings if item.name.text != "unit")
    )
    with pytest.raises(ResolutionError, match="has no local binding"):
        resolve_root(syntax.path.segments[0], world)


def test_invalid_root_and_lost_relationship_definition_are_rejected() -> None:
    syntax = parse("unit.slot.includes(probe)")
    assert isinstance(syntax, ApplicationSyntax)
    world = _world()
    root = cast(RootBinding, world.root("unit"))
    object.__setattr__(root.definition, "kind", DefinitionKind.OPERATION)
    with pytest.raises(ResolutionError, match="root must expose"):
        resolve_root(syntax.path.segments[0], world)

    world = _world()
    slot_key = _key("slot")
    world.registry = DefinitionRegistry(
        definitions=tuple(
            item for item in world.registry.definitions if item.meaning_key != slot_key
        )
    )
    with pytest.raises(ResolutionError, match="no registered meaning"):
        resolve_application(syntax, world)


def test_relationship_contract_category_mismatch_is_rejected() -> None:
    syntax = parse("unit.slot.includes(probe)")
    assert isinstance(syntax, ApplicationSyntax)
    world = _world()
    definition = world.registry.get(_key("slot"))
    assert definition is not None
    object.__setattr__(definition, "kind", DefinitionKind.CONTEXT)
    with pytest.raises(ResolutionError, match="categories disagree"):
        resolve_application(syntax, world)


def test_only_value_and_context_relationships_can_be_intermediate() -> None:
    with pytest.raises(ResolutionError, match="cannot be traversed"):
        resolve_application(parse("unit.slot.includes.more()"), _world())  # type: ignore[arg-type]


def test_structural_relationship_cannot_follow_context_receiver() -> None:
    world = _world()
    slot_relationship = next(
        item
        for item in cast(CoherentContext, world.context("unit-context")).relationships
        if item.exposed_name.text == "slot"
    )
    section_context = finalize_context(
        ContextDraft(identifier="section-context", candidates=(slot_relationship,)),
        world.registry,
    )
    assert isinstance(section_context, CoherentContext)
    world.contexts = tuple(
        section_context if item.identifier == "section-context" else item for item in world.contexts
    )
    with pytest.raises(ResolutionError, match="requires a value receiver"):
        resolve_application(parse("domain.section.slot.includes(probe)"), world)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("next_context", "message"),
    [(None, "must declare its result context"), ("missing", "missing.*unavailable")],
)
def test_traversal_requires_available_declared_result_context(
    next_context: str | None,
    message: str,
) -> None:
    syntax = parse("unit.slot.includes(probe)")
    assert isinstance(syntax, ApplicationSyntax)
    world = _world()
    relationship = cast(CoherentContext, world.context("unit-context")).relationships[0]
    object.__setattr__(relationship.contract, "result_context_id", next_context)
    with pytest.raises(ResolutionError, match=message):
        resolve_application(syntax, world)


def test_context_and_behavior_terminal_category_errors_are_early() -> None:
    syntax = parse("unit.slot.includes(probe)")
    assert isinstance(syntax, ApplicationSyntax)
    value_path = type(syntax.path)(
        segments=syntax.path.segments[:2],
        span=SourceSpan(
            source_id=syntax.path.span.source_id,
            start=syntax.path.segments[0].span.start,
            end=syntax.path.segments[1].span.end,
        ),
    )
    with pytest.raises(ResolutionError, match="value, not a context"):
        resolve_context(value_path, _world())
    with pytest.raises(ResolutionError, match="not behavior"):
        resolve_application(parse("unit.slot(probe)"), _world())  # type: ignore[arg-type]


def test_action_requires_registered_shared_wrapper_and_context_is_not_input() -> None:
    world = _world()
    world.action_contracts = ()
    with pytest.raises(ResolutionError, match="no matching shared action contract"):
        resolve_form(parse("do device.emit(payload)"), world)
    with pytest.raises(ResolutionError, match="context cannot be supplied"):
        resolve_application(parse("unit.slot.includes(domain)"), _world())  # type: ignore[arg-type]


def test_update_form_branches_and_arity_check_are_explicit() -> None:
    pure = resolve_form(parse("result <- unit.slot.includes(probe)"), _world())
    action = resolve_form(parse("result <- do device.emit(payload)"), _world())
    assert isinstance(pure, ResolvedUpdateForm)
    assert isinstance(action, ResolvedUpdateForm)
    assert pure.action_requested is False
    assert action.action_requested is True
    missing = check_form(parse("unit.slot.includes()"), _world())
    assert missing.contract.reasons == ("expected 1 arguments; received 0",)


def test_input_definition_can_satisfy_contract_without_kind_match() -> None:
    syntax = parse("unit.slot.includes(probe)")
    assert isinstance(syntax, ApplicationSyntax)
    resolved = resolve_application(syntax, _world())
    relationship = resolved.target.contract.relationship
    definition_requirement = InputObligation(
        meaning_key=_key("definition-input"),
        label=Name(text="candidate"),
        accepted_kinds=frozenset(),
        accepted_definitions=frozenset({_key("probe")}),
    )
    updated_relationship = replace(relationship, inputs=(definition_requirement,))
    object.__setattr__(resolved.target.contract, "relationship", updated_relationship)
    assert check_application(resolved, action_requested=False).valid
    assert check_form(parse("do device.emit(payload)"), _world()).contract.valid
