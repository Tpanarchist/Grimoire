from __future__ import annotations

from dataclasses import replace
from typing import cast

import pytest

import grimoire.fixtures.alternate as alternate_fixture
import grimoire.fixtures.canonical as canonical_fixture
from grimoire.fixtures import load_canonical_world
from grimoire.model import (
    ActionProposal,
    ActionSucceeded,
    Binding,
    CollectionValue,
    Denied,
    IntegerValue,
    Invalid,
    LocalState,
    MapValue,
    MeaningKey,
    MessengerMode,
    MessengerState,
    Name,
    ObjectValue,
    OperationalFailure,
    OperationImplementation,
    ReceiptValue,
    ResolutionTrace,
    ResolvedAction,
    ResolvedLocation,
    ResolvedOperation,
    StageKind,
    TextValue,
    Value,
    ValueKind,
)
from grimoire.pipeline import PipelineFailure, Reported, run_pipeline
from grimoire.replacement import replace_location
from grimoire.resolution import (
    ResolvedActionForm,
    ResolvedExpressionForm,
    resolve_form,
)
from grimoire.runtime import (
    check_values,
    evaluate_operation,
    execute_admitted_action,
    form_action_proposal,
)
from grimoire.syntax import parse
from grimoire.world import ActionExecution, OperationHandler, RuntimeWorld


def _operation(world: RuntimeWorld, source: str) -> ResolvedOperation:
    resolved = resolve_form(parse(source), world)
    assert isinstance(resolved, ResolvedExpressionForm)
    assert isinstance(resolved.application.target, ResolvedOperation)
    return resolved.application.target


def _action_and_proposal(world: RuntimeWorld) -> tuple[ResolvedAction, ActionProposal]:
    resolved = resolve_form(parse("do messenger.send(message)"), world)
    assert isinstance(resolved, ResolvedActionForm)
    action = resolved.application.target
    assert isinstance(action, ResolvedAction)
    proposal = form_action_proposal(world, action, resolved.application.arguments)
    assert isinstance(proposal, ActionProposal)
    return action, proposal


def _handler_world(
    world: RuntimeWorld,
    meaning: MeaningKey,
    handler: OperationHandler,
) -> RuntimeWorld:
    bindings = tuple(
        replace(binding, handler=handler) if binding.meaning_key == meaning else binding
        for binding in world.operation_handlers
    )
    return replace(world, operation_handlers=bindings)


def test_runtime_value_checks_report_receiver_arity_and_argument_failures() -> None:
    combined = check_values(
        receiver=IntegerValue(value=1),
        arguments=(),
        receiver_kinds=frozenset({ValueKind.TEXT}),
        input_kinds=(frozenset({ValueKind.INTEGER}),),
    )
    wrong_argument = check_values(
        receiver=IntegerValue(value=1),
        arguments=(TextValue(value="wrong"),),
        receiver_kinds=frozenset({ValueKind.INTEGER}),
        input_kinds=(frozenset({ValueKind.INTEGER}),),
    )
    valid = check_values(
        receiver=IntegerValue(value=1),
        arguments=(IntegerValue(value=2),),
        receiver_kinds=frozenset({ValueKind.INTEGER}),
        input_kinds=(frozenset({ValueKind.INTEGER}),),
    )

    assert not combined.valid
    assert len(combined.reasons) == 2
    assert not wrong_argument.valid
    assert "argument 1" in wrong_argument.reasons[0]
    assert valid.valid


def test_runtime_rejects_invalid_operation_values_and_missing_handler() -> None:
    world = load_canonical_world()
    operation = _operation(world, "player.health.subtract(10)")

    wrong = evaluate_operation(world, operation, (TextValue(value="wrong"),))
    missing = evaluate_operation(
        replace(world, operation_handlers=()),
        operation,
        (IntegerValue(value=1),),
    )

    assert isinstance(wrong, Invalid)
    assert isinstance(missing, Invalid)
    assert "no executable implementation" in missing.reason


def test_runtime_rejects_invalid_action_values_and_nonadmitted_execution() -> None:
    world = load_canonical_world()
    action, proposal = _action_and_proposal(world)

    invalid_proposal = form_action_proposal(world, action, (IntegerValue(value=1),))
    denied_execution = execute_admitted_action(
        world,
        proposal,
        Denied(
            proposal_id=proposal.identifier,
            reason="test denial",
            missing_authority=frozenset({"test"}),
        ),
    )

    assert isinstance(invalid_proposal, Invalid)
    assert isinstance(denied_execution, Invalid)


@pytest.mark.parametrize(
    ("function", "receiver", "arguments"),
    [
        (canonical_fixture._contains, TextValue(value="x"), (TextValue(value="x"),)),
        (canonical_fixture._contains, CollectionValue(items=()), ()),
        (canonical_fixture._subtract, TextValue(value="x"), (IntegerValue(value=1),)),
        (canonical_fixture._subtract, IntegerValue(value=1), ()),
        (canonical_fixture._subtract, IntegerValue(value=1), (TextValue(value="x"),)),
        (canonical_fixture._at, TextValue(value="x"), (TextValue(value="x"),)),
        (canonical_fixture._at, MapValue(entries=()), ()),
        (
            canonical_fixture._at,
            MapValue(entries=()),
            (IntegerValue(value=1),),
        ),
        (alternate_fixture._measure, TextValue(value="x"), (IntegerValue(value=1),)),
        (alternate_fixture._measure, CollectionValue(items=()), ()),
        (alternate_fixture._measure, CollectionValue(items=()), (TextValue(value="x"),)),
    ],
)
def test_fixture_operation_adapters_preserve_invalid_results(
    function: OperationHandler,
    receiver: Value,
    arguments: tuple[Value, ...],
) -> None:
    world = load_canonical_world()
    implementation = world.operation_targets[0].implementation
    result = function(receiver, arguments, implementation)

    assert isinstance(result, Invalid)


def test_fixture_action_adapter_defensive_results_are_explicit() -> None:
    world = load_canonical_world()
    _, proposal = _action_and_proposal(world)
    no_argument = replace(proposal, arguments=())
    wrong_argument = replace(proposal, arguments=(IntegerValue(value=1),))

    assert canonical_fixture._appraise_send(no_argument, MessengerState()).__class__.__name__ == (
        "Refused"
    )
    assert (
        canonical_fixture._appraise_send(wrong_argument, MessengerState()).__class__.__name__
        == "Refused"
    )

    executor = canonical_fixture._send_executor(MessengerMode.SUCCESS)
    bad_state = executor(proposal, object())
    bad_payload = executor(wrong_argument, MessengerState())
    assert isinstance(bad_state.outcome, OperationalFailure)
    assert isinstance(bad_payload.outcome, OperationalFailure)


def test_fixture_loader_accepts_the_typed_scenario_enum() -> None:
    assert isinstance(
        load_canonical_world(scenario=MessengerMode.SUCCESS).system_state,
        MessengerState,
    )


@pytest.mark.parametrize(
    ("source", "stage"),
    [
        ("player.inventory.contains(key)", StageKind.SOURCE),
        ("player.inventory.contains(key)", StageKind.RESOLVED),
        ("player.inventory.contains(key)", StageKind.CHECKED),
        ("player.inventory.contains(key)", StageKind.VALUE_EVALUATED),
        ("player.health <- player.health.subtract(10)", StageKind.LOCATION_VALIDATED),
        ("player.health <- player.health.subtract(10)", StageKind.VALUE_EVALUATED),
        ("player.health <- player.health.subtract(10)", StageKind.LOCAL_REPLACED),
        ("receipt <- do messenger.send(message)", StageKind.LOCATION_VALIDATED),
        ("do messenger.send(message)", StageKind.ACTION_PROPOSED),
        ("do messenger.send(message)", StageKind.ACTION_EXECUTED),
        ("do messenger.send(message)", StageKind.SYSTEM_OBSERVED),
        ("receipt <- do messenger.send(message)", StageKind.LOCAL_REPLACED),
    ],
)
def test_pipeline_can_stop_at_every_reachable_stage(source: str, stage: StageKind) -> None:
    report = run_pipeline(source, load_canonical_world(), stop_after=stage)

    assert report.completed_stages[-1] is stage
    assert StageKind.REPORTED not in report.completed_stages


def test_stopping_after_execution_preserves_the_executed_system_effect() -> None:
    report = run_pipeline(
        "receipt <- do messenger.send(message)",
        load_canonical_world(),
        stop_after=StageKind.ACTION_EXECUTED,
    )
    state = cast(RuntimeWorld, report.world_after).system_state

    assert isinstance(state, MessengerState)
    assert len(state.deliveries) == 1
    assert cast(RuntimeWorld, report.world_after).local_state.get("receipt") is None


def test_pipeline_reports_reader_resolution_world_and_stage_errors() -> None:
    world = load_canonical_world()
    reader = run_pipeline("not a form", world)
    resolution = run_pipeline("unknown.part()", world)

    assert reader.expression_result is None
    assert resolution.expression_result is None
    assert any(isinstance(record, PipelineFailure) for record in reader.records)
    assert any(isinstance(record, PipelineFailure) for record in resolution.records)
    assert reader.completed_stages[-1] is StageKind.REPORTED
    assert resolution.completed_stages[-1] is StageKind.REPORTED
    with pytest.raises(TypeError, match="RuntimeWorld"):
        run_pipeline("unknown.part()", object())
    with pytest.raises(ValueError, match="unknown pipeline stage"):
        run_pipeline("player.inventory.contains(key)", world, "unavailable")
    assert (
        run_pipeline("player.inventory.contains(key)", world, "all").completed_stages[-1]
        is StageKind.REPORTED
    )


def test_front_half_failure_record_rejects_wrong_stage_and_empty_reason() -> None:
    with pytest.raises(ValueError, match="parsing or resolution"):
        PipelineFailure(stage=StageKind.SOURCE, reason="wrong stage")
    with pytest.raises(ValueError, match="requires a reason"):
        PipelineFailure(stage=StageKind.PARSED, reason=" ")


def test_contract_invalid_update_modes_select_their_branch_without_effects() -> None:
    world = load_canonical_world()
    missing_do = run_pipeline("result <- messenger.send(message)", world)
    wrong_do = run_pipeline("result <- do player.inventory.contains(key)", world)

    assert isinstance(missing_do.records[-1], Reported)
    assert missing_do.completed_stages[-1] is StageKind.REPORTED
    assert wrong_do.completed_stages[-1] is StageKind.REPORTED
    assert missing_do.world_after is world
    assert wrong_do.world_after is world


def test_update_with_absence_or_noop_never_replaces_local_state() -> None:
    world = load_canonical_world()
    absent = run_pipeline("result <- record.at(missing)", world)
    noop = run_pipeline("player.health <- player.health.subtract(0)", world)

    assert absent.local_changes == ()
    assert noop.local_changes == ()
    assert isinstance(noop.expression_result, Invalid)
    assert cast(RuntimeWorld, absent.world_after).local_state is world.local_state
    assert cast(RuntimeWorld, noop.world_after).local_state is world.local_state


def test_invalid_operation_result_is_reported_without_change() -> None:
    world = load_canonical_world()
    operation = _operation(world, "player.inventory.contains(key)")

    def invalid_handler(
        _receiver: Value,
        _arguments: tuple[Value, ...],
        _implementation: OperationImplementation,
    ) -> Invalid:
        return Invalid(reason="adapter rejected values")

    changed = _handler_world(world, operation.definition.meaning_key, invalid_handler)
    report = run_pipeline("player.inventory.contains(key)", changed)

    assert isinstance(report.expression_result, Invalid)
    assert report.local_changes == ()
    assert report.system_changes == ()


def test_failed_direct_action_reports_no_system_or_local_change() -> None:
    report = run_pipeline("do messenger.send(message)", load_canonical_world(scenario="failed"))

    assert isinstance(report.execution_outcome, OperationalFailure)
    assert report.system_changes == ()
    assert report.local_changes == ()


def test_action_success_without_reported_value_cannot_bind_update_target() -> None:
    world = load_canonical_world()
    action, _ = _action_and_proposal(world)
    original = world.action_handler(action.definition.meaning_key)
    assert original is not None

    def execute_without_value(proposal: ActionProposal, state: object) -> ActionExecution:
        return ActionExecution(
            outcome=ActionSucceeded(proposal_id=proposal.identifier),
            system_state=state,
        )

    changed_binding = replace(original, execute=execute_without_value)
    changed = replace(world, action_handlers=(changed_binding,))
    report = run_pipeline("receipt <- do messenger.send(message)", changed)

    assert isinstance(report.execution_outcome, ActionSucceeded)
    assert report.execution_outcome.reported_value is None
    assert report.local_changes == ()


def test_action_reported_noop_value_leaves_preexisting_local_value_unchanged() -> None:
    world = load_canonical_world()
    receipt = ReceiptValue(identifier="receipt-0001")
    changed = world.with_local_state(world.local_state.bind(Name(text="receipt"), receipt))

    report = run_pipeline("receipt <- do messenger.send(message)", changed)

    assert isinstance(report.execution_outcome, ActionSucceeded)
    assert report.local_changes == ()
    assert cast(RuntimeWorld, report.world_after).local_state.get("receipt") == receipt


def test_pipeline_cost_projection_covers_operation_and_action_dependencies() -> None:
    expression = run_pipeline("player.inventory.contains(key)", load_canonical_world())
    action = run_pipeline("do messenger.send(message)", load_canonical_world())

    assert tuple(item.name.text for item in expression.cost_dependencies) == ("comparisons",)
    assert tuple(item.name.text for item in action.cost_dependencies) == ("delivery_work",)


def test_nested_replacement_propagates_recursive_invalidity_and_noop() -> None:
    leaf = TextValue(value="same")
    child = ObjectValue(
        type_name=Name(text="Child"),
        fields=(Binding(name=Name(text="leaf"), value=leaf),),
    )
    root = ObjectValue(
        type_name=Name(text="Root"),
        fields=(Binding(name=Name(text="child"), value=child),),
    )
    state = LocalState(bindings=(Binding(name=Name(text="root"), value=root),))
    noop_location = ResolvedLocation(
        path=(Name(text="root"), Name(text="child"), Name(text="leaf")),
        current=leaf,
        definition=None,
        trace=ResolutionTrace(),
    )
    invalid_location = replace(
        noop_location,
        path=(Name(text="root"), Name(text="child"), Name(text="leaf"), Name(text="deep")),
    )

    noop = replace_location(state, noop_location, leaf)
    invalid = replace_location(state, invalid_location, TextValue(value="new"))

    assert isinstance(noop, Invalid)
    assert isinstance(invalid, Invalid)
