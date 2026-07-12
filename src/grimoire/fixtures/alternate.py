"""An unrelated world proving that the kernel is not a canonical demo switch."""

from grimoire.model import (
    Binding,
    CollectionValue,
    ContextDraft,
    CostExplanation,
    DefinitionKind,
    Dependency,
    IntegerValue,
    Invalid,
    Name,
    ObjectValue,
    OperationContract,
    OperationImplementation,
    Provenance,
    RelationshipCandidate,
    RelationshipOrigin,
    ResultCase,
    SemanticDefinition,
    Value,
    ValueKind,
    ValueProduced,
    ValueRequirement,
    create_meaning_key,
)
from grimoire.world import OperationTarget, RuntimeWorld, StructuralTarget, WorldBuilder


def _name(text: str) -> Name:
    return Name(text=text)


def load_alternate_world() -> RuntimeWorld:
    """Build the alternate fixture through precisely the ordinary world API."""

    garden = SemanticDefinition(
        meaning_key=create_meaning_key(namespace="alternate", name="garden"),
        kind=DefinitionKind.VALUE,
        description="a garden observation",
    )
    samples = SemanticDefinition(
        meaning_key=create_meaning_key(namespace="alternate", name="samples"),
        kind=DefinitionKind.VALUE,
        description="observed samples",
    )
    integer = SemanticDefinition(
        meaning_key=create_meaning_key(namespace="alternate", name="integer"),
        kind=DefinitionKind.VALUE,
        description="an integer marker",
    )
    measure = SemanticDefinition(
        meaning_key=create_meaning_key(namespace="alternate", name="measure"),
        kind=DefinitionKind.OPERATION,
        description="count equal samples",
        signature=("collection", "integer", "integer"),
    )
    comparisons = Dependency(
        name=_name("comparisons"),
        description="sample comparisons",
        unit="samples",
        bounded=True,
    )
    contract = OperationContract(
        meaning_key=measure.meaning_key,
        receiver=ValueRequirement(
            label=_name("samples"),
            accepted_kinds=frozenset({ValueKind.COLLECTION}),
        ),
        inputs=(
            ValueRequirement(
                label=_name("marker"),
                accepted_kinds=frozenset({ValueKind.INTEGER}),
            ),
        ),
        results=(
            ResultCase(
                code=_name("produced"),
                description="the number of equal samples",
                value_kind=ValueKind.INTEGER,
            ),
            ResultCase(
                code=_name("invalid"),
                description="the supplied values are incompatible",
            ),
        ),
        dependencies=(comparisons,),
    )
    implementation = OperationImplementation(
        identifier="alternate.measure.linear",
        operation=measure.meaning_key,
        cost=CostExplanation(
            implementation_id="alternate.measure.linear",
            dependencies=(comparisons,),
            summary="at most one comparison per sample",
        ),
    )
    origin = Provenance(
        origin=RelationshipOrigin.COMPOSITION,
        contributor="fixtures/alternate_world",
    )
    builder = WorldBuilder()
    for definition in (garden, samples, integer, measure):
        builder.add_definition(definition)
    builder.add_context(
        ContextDraft(
            identifier="alternate.garden",
            candidates=(
                RelationshipCandidate(
                    exposed_name=_name("samples"),
                    meaning_key=samples.meaning_key,
                    provenance=(origin,),
                    target_ids=("alternate.field.samples",),
                ),
            ),
        )
    )
    builder.add_context(
        ContextDraft(
            identifier="alternate.samples",
            candidates=(
                RelationshipCandidate(
                    exposed_name=_name("measure"),
                    meaning_key=measure.meaning_key,
                    provenance=(origin,),
                    target_ids=("alternate.operation.measure",),
                    contract_ids=("alternate.contract.measure",),
                ),
            ),
        )
    )
    builder.add_context(ContextDraft(identifier="alternate.integer"))
    builder.add_structural_target(
        StructuralTarget(
            identifier="alternate.field.samples",
            field=_name("samples"),
            definition=samples,
            next_context_id="alternate.samples",
        )
    )
    builder.add_operation_target(
        OperationTarget(
            identifier="alternate.operation.measure",
            contract_id="alternate.contract.measure",
            definition=measure,
            contract=contract,
            implementation=implementation,
        )
    )
    builder.register_operation_handler(meaning_key=measure.meaning_key, handler=_measure)
    builder.add_binding(
        name=_name("garden"),
        value=ObjectValue(
            type_name=_name("Garden"),
            fields=(
                Binding(
                    name=_name("samples"),
                    value=CollectionValue(
                        items=(
                            IntegerValue(value=2),
                            IntegerValue(value=3),
                            IntegerValue(value=2),
                        )
                    ),
                ),
            ),
        ),
        definition=garden,
        context_id="alternate.garden",
    )
    builder.add_binding(
        name=_name("marker"),
        value=IntegerValue(value=2),
        definition=integer,
        context_id="alternate.integer",
    )
    return builder.build()


def _measure(
    receiver: Value,
    arguments: tuple[Value, ...],
    implementation: OperationImplementation,
) -> ValueProduced | Invalid:
    if (
        not isinstance(receiver, CollectionValue)
        or len(arguments) != 1
        or not isinstance(arguments[0], IntegerValue)
    ):
        return Invalid(reason="measure received incompatible values")
    return ValueProduced(
        value=IntegerValue(value=sum(item == arguments[0] for item in receiver.items)),
        cost=implementation.cost,
    )


__all__ = ["load_alternate_world"]
