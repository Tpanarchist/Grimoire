"""Unrelated pure-operation world loaded through the ordinary fixture registry."""

from __future__ import annotations

import json
from collections.abc import Mapping

from grimoire.fixtures.options import AlternateFixtureOptions
from grimoire.model import (
    ActingContext,
    Binding,
    CollectionValue,
    ContextDraft,
    DefinitionKind,
    Dependency,
    InputObligation,
    IntegerValue,
    Invalid,
    JudgmentEvidence,
    MeaningKey,
    Name,
    ObjectValue,
    ObligationConclusion,
    ObligationJudgment,
    OperationContract,
    OperationImplementation,
    Provenance,
    RelationshipCandidate,
    RelationshipContract,
    RelationshipOrigin,
    ResolvedContext,
    ResolvedInput,
    ResolvedValue,
    ResourceEstimate,
    ResourceObligation,
    ResultCase,
    ResultKind,
    ResultObligation,
    SemanticDefinition,
    SystemPolicy,
    Value,
    ValueKind,
    ValueProduced,
    create_meaning_key,
)
from grimoire.runtime import ResultClassification
from grimoire.world import (
    Realization,
    ResultClassifier,
    RuntimeWorld,
    StructuralRealization,
    WorldBuilder,
)

_ORIGIN = Provenance(
    origin=RelationshipOrigin.COMPOSITION,
    contributor="fixtures/alternate_world",
    detail="ordinary unrelated fixture contribution",
)


def _name(text: str) -> Name:
    return Name(text=text)


def _key(name: str) -> MeaningKey:
    return create_meaning_key(namespace="alternate", name=name)


def load_alternate_world(options: Mapping[str, object]) -> RuntimeWorld:
    """Build an unrelated world after validating only its own options."""

    fixture_options = AlternateFixtureOptions.from_mapping(options)
    garden = SemanticDefinition(
        meaning_key=_key("garden"),
        kind=DefinitionKind.VALUE,
        description="a garden observation",
    )
    samples = SemanticDefinition(
        meaning_key=_key("samples"),
        kind=DefinitionKind.VALUE,
        description="observed samples",
    )
    integer = SemanticDefinition(
        meaning_key=_key("integer"),
        kind=DefinitionKind.VALUE,
        description="an integer marker",
    )
    measure = SemanticDefinition(
        meaning_key=_key("measure"),
        kind=DefinitionKind.OPERATION,
        description="count equal samples",
        signature=("collection", "integer", "integer"),
    )
    structural_contract = RelationshipContract(
        meaning_key=samples.meaning_key,
        kind=DefinitionKind.VALUE,
        receiver=None,
        inputs=(),
        result=None,
        result_context_id="alternate.samples",
    )
    dependency = ResourceObligation(
        meaning_key=_key("resource.comparisons"),
        dependency=Dependency(
            name=_name("comparisons"),
            description="sample comparisons",
            unit="samples",
            bounded=True,
        ),
    )
    operation_relation = RelationshipContract(
        meaning_key=measure.meaning_key,
        kind=DefinitionKind.OPERATION,
        receiver=InputObligation(
            meaning_key=_key("obligation.input.samples"),
            label=_name("samples"),
            accepted_kinds=frozenset({ValueKind.COLLECTION}),
        ),
        inputs=(
            InputObligation(
                meaning_key=_key("obligation.input.marker"),
                label=_name("marker"),
                accepted_kinds=frozenset({ValueKind.INTEGER}),
            ),
        ),
        result=ResultObligation(
            meaning_key=_key("obligation.result.measure"),
            cases=(
                ResultCase(
                    code=_name("produced"),
                    description="the number of equal samples",
                    kind=ResultKind.VALUE,
                    value_kind=ValueKind.INTEGER,
                ),
                ResultCase(
                    code=_name("invalid"),
                    description="the supplied values are incompatible",
                    kind=ResultKind.INVALID_INPUT,
                ),
            ),
        ),
        resources=(dependency,),
        result_context_id="alternate.integer",
    )
    implementation = OperationImplementation(
        identifier="alternate.measure.linear",
        operation=measure.meaning_key,
        contract=operation_relation,
        evaluator_id="alternate.evaluate.measure",
        estimator_id="alternate.estimate.measure",
        classifier_id="alternate.classify.operation",
        applicability_rule_id="alternate.applicable",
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
                    contract=structural_contract,
                    provenance=(_ORIGIN,),
                    realization_ids=("alternate.field.samples",),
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
                    contract=operation_relation,
                    provenance=(_ORIGIN,),
                    realization_ids=(implementation.identifier,),
                ),
            ),
        )
    )
    builder.add_context(ContextDraft(identifier="alternate.integer"))
    builder.add_structural_realization(
        StructuralRealization(
            identifier="alternate.field.samples",
            meaning_key=samples.meaning_key,
            contract=structural_contract,
            field=_name("samples"),
            next_context_id="alternate.samples",
            applicability_rule_id="alternate.applicable",
            estimator_id="alternate.estimate.zero",
        )
    )
    builder.add_operation_contract(OperationContract(relationship=operation_relation))
    builder.add_operation_realization(implementation)
    builder.register_applicability(rule_id="alternate.applicable", handler=_always_applicable)
    builder.register_estimator(estimator_id="alternate.estimate.zero", handler=_estimate_zero)
    builder.register_estimator(estimator_id="alternate.estimate.measure", handler=_estimate_measure)
    builder.register_operation_handler(
        implementation_id=implementation.identifier, handler=_measure
    )
    builder.register_classifier(
        classifier_id="alternate.classify.operation",
        handler=_operation_classifier(OperationContract(relationship=operation_relation)),
    )
    builder.add_binding(
        name=_name("garden"),
        value=ObjectValue(
            type_name=_name("Garden"),
            fields=(
                Binding(
                    name=_name("samples"),
                    value=CollectionValue(
                        items=tuple(IntegerValue(value=item) for item in fixture_options.samples)
                    ),
                ),
            ),
        ),
        definition=garden,
        context_id="alternate.garden",
        provenance=(_ORIGIN,),
    )
    builder.add_binding(
        name=_name("marker"),
        value=IntegerValue(value=fixture_options.marker),
        definition=integer,
        context_id="alternate.integer",
        provenance=(_ORIGIN,),
    )
    options_json = json.dumps(
        fixture_options.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
    )
    return (
        builder.set_actor(ActingContext(identifier="alternate-observer"))
        .set_system_policy(
            SystemPolicy(
                identifier="alternate.policy",
                authority_rule_id="alternate.authority",
            )
        )
        .set_fixture_basis(identifier="alternate", options_json=options_json)
        .build()
    )


def _always_applicable(
    realization: Realization,
    _receiver: ResolvedValue | ResolvedContext,
    _inputs: tuple[ResolvedInput, ...],
    _system_state: object,
    _requirements: tuple[str, ...],
) -> tuple[ObligationJudgment, ...]:
    return (
        ObligationJudgment(
            obligation=_key("obligation.applicability"),
            rule_id=realization.applicability_rule_id,
            evidence=(JudgmentEvidence(label="fixture", value="alternate"),),
            conclusion=ObligationConclusion.SATISFIED,
            applicable_policy="alternate.policy",
        ),
    )


def _estimate_zero(
    _realization: Realization,
    _receiver: ResolvedValue | ResolvedContext,
    _inputs: tuple[ResolvedInput, ...],
    _world: object,
) -> tuple[ResourceEstimate, ...]:
    return ()


def _estimate_measure(
    realization: Realization,
    receiver: ResolvedValue | ResolvedContext,
    _inputs: tuple[ResolvedInput, ...],
    _world: object,
) -> tuple[ResourceEstimate, ...]:
    amount = (
        len(receiver.value.items)
        if isinstance(receiver, ResolvedValue) and isinstance(receiver.value, CollectionValue)
        else 0
    )
    return (
        ResourceEstimate(
            realization_id=realization.identifier,
            dependency=_key("resource.comparisons"),
            amount=amount,
            unit="samples",
            estimator_id=realization.estimator_id,
        ),
    )


def _measure(receiver: Value, arguments: tuple[Value, ...]) -> ValueProduced | Invalid:
    if (
        not isinstance(receiver, CollectionValue)
        or len(arguments) != 1
        or not isinstance(arguments[0], IntegerValue)
    ):
        return Invalid(reason="measure received incompatible values")
    return ValueProduced(
        value=IntegerValue(value=sum(item == arguments[0] for item in receiver.items))
    )


def _operation_classifier(contract: OperationContract) -> ResultClassifier:
    by_kind = {case.kind: case for case in contract.results}

    def classify(
        value: object,
        _realization_id: str,
        _proposal_id: str | None,
    ) -> ResultClassification:
        if isinstance(value, ValueProduced):
            kind = ResultKind.VALUE
        elif isinstance(value, Invalid):
            kind = ResultKind.INVALID_INPUT
        else:
            return ResultClassification(result_case=None)
        return ResultClassification(
            result_case=by_kind.get(kind),
            expression_result=value,
        )

    return classify


__all__ = ["load_alternate_world"]
