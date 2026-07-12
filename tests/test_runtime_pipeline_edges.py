"""Branch and host-boundary tests for runtime and pipeline accounting."""

from __future__ import annotations

from dataclasses import replace
from typing import cast

import pytest

from grimoire.boundary import CASE_SCHEMA_VERSION, FixtureRequest, WorkbenchCaseDocument
from grimoire.fixtures import fixture_registry
from grimoire.model import (
    ActionProposal,
    ActionSucceeded,
    CommitmentNotApplicable,
    CommitmentWithheld,
    ConformanceCategory,
    ObservationContradictory,
    ObservationPartial,
    ObservationUnavailable,
    OutcomeUncertain,
    RealizationConformanceViolation,
    StageKind,
    StageRequiresPerformance,
    SystemChange,
    TextValue,
    WorldTrustChange,
    create_meaning_key,
)
from grimoire.pipeline import inspect_working, perform_working, prepare_working
from grimoire.runtime import ResultClassification, reported_occurrence
from grimoire.workbench import adapt_pipeline_report
from grimoire.world import (
    ActionExecutor,
    ActionObserver,
    HostActionExecution,
    HostActionObservation,
    ResultClassifier,
    RuntimeWorld,
    _HandlerBinding,
)

SOURCE = "receipt <- do messenger.send(message)"


def _world(options: dict[str, object] | None = None) -> RuntimeWorld:
    return fixture_registry().load(
        FixtureRequest(
            fixture="canonical_messenger",
            fixture_options={} if options is None else options,
        )
    )


def _replace_handler(
    bindings: tuple[_HandlerBinding, ...], identifier: str, handler: object
) -> tuple[_HandlerBinding, ...]:
    return tuple(
        replace(binding, handler=handler) if binding.identifier == identifier else binding
        for binding in bindings
    )


@pytest.mark.parametrize(
    ("through", "last_stage"),
    [
        ("source", StageKind.SOURCE),
        ("parsed", StageKind.PARSED),
        ("resolved", StageKind.RESOLVED),
        ("checked", StageKind.CHECKED),
        ("location_validated", StageKind.LOCATION_VALIDATED),
        ("realization_planned", StageKind.REALIZATION_PLANNED),
        ("resource_estimated", StageKind.RESOURCE_ESTIMATED),
        ("replacement_prepared", StageKind.REPLACEMENT_PREPARED),
        ("action_proposed", StageKind.ACTION_PROPOSED),
        ("appraised", StageKind.APPRAISED),
        ("reported", StageKind.REPORTED),
    ],
)
def test_inspection_can_stop_at_every_safe_action_stage(
    through: str, last_stage: StageKind
) -> None:
    world = _world()
    report = inspect_working(SOURCE, world, through=through)
    assert report.completed_stages[-1] is last_stage
    assert report.world_after is world
    assert report.system_changes == ()
    assert report.local_changes == ()


@pytest.mark.parametrize(
    "through",
    [
        "action_executed",
        "system_observed",
        "conformance_checked",
        "local_commitment_decided",
        "world_trust_updated",
        "local_replaced",
    ],
)
def test_effect_stages_return_a_guard_instead_of_shortening_performance(through: str) -> None:
    report = inspect_working(SOURCE, _world(), through=through)
    guards = tuple(item for item in report.records if isinstance(item, StageRequiresPerformance))
    assert len(guards) == 1
    assert guards[0].requested_stage.value == through
    assert StageKind(through) not in report.completed_stages
    assert report.completed_stages[-1] is StageKind.REPORTED
    assert report.execution_outcome is None


@pytest.mark.parametrize(
    ("source", "stage", "reason"),
    [
        ("", StageKind.PARSED, "Expected"),
        ("unknown.value.call()", StageKind.RESOLVED, "unknown root"),
        ("messenger.send(message)", StageKind.CHECKED, "action relationship requires"),
        ("do player.inventory.contains(key)", StageKind.CHECKED, "pure operation"),
    ],
)
def test_front_half_failures_are_explained_without_effects(
    source: str, stage: StageKind, reason: str
) -> None:
    report = perform_working(source, _world())
    assert stage in report.completed_stages
    assert reason in " ".join(item.summary for item in report.artifacts)
    assert report.system_changes == ()
    assert report.local_changes == ()


def test_inapplicable_safe_stage_is_reported_instead_of_an_empty_artifact() -> None:
    report = inspect_working(
        "player.inventory.contains(key)",
        _world(),
        through="location_validated",
    )
    assert report.completed_stages[-1] is StageKind.REPORTED
    assert "inapplicable" in report.artifacts[-1].summary


def test_pure_paths_preserve_false_absence_and_update_without_action_stages() -> None:
    world = _world()
    false_report = perform_working("player.inventory.contains(missing)", world)
    assert false_report.expression_result is not None
    assert false_report.expression_result.value.value is False  # type: ignore[union-attr]
    absent = perform_working("record.at(missing)", world)
    assert type(absent.expression_result).__name__ == "Absent"
    updated = perform_working("player.health <- player.health.subtract(10)", world)
    assert len(updated.local_changes) == 1
    assert updated.system_changes == ()
    assert StageKind.APPRAISED not in updated.completed_stages
    assert StageKind.ACTION_EXECUTED not in updated.completed_stages


def test_direct_action_never_performs_a_local_replacement() -> None:
    report = perform_working("do messenger.send(message)", _world())
    assert isinstance(report.action_report.commitment, CommitmentNotApplicable)  # type: ignore[union-attr]
    assert report.local_changes == ()
    assert len(report.system_changes) == 1


def test_prepare_fingerprint_changes_with_world_policy_and_is_repeatable() -> None:
    world = _world()
    first = prepare_working(SOURCE, world).preparation_fingerprint
    second = prepare_working(SOURCE, world).preparation_fingerprint
    assert first == second
    limited = _world({"resource_limits": {"delivery_work": 0}})
    changed = prepare_working(SOURCE, limited).preparation_fingerprint
    assert changed != first


def test_budget_excess_is_refused_after_selection_not_no_applicable_realization() -> None:
    report = perform_working(
        SOURCE,
        _world({"resource_limits": {"delivery_work": 0}}),
    )
    assert type(report.judgment).__name__ == "Refused"
    assert not any(type(item).__name__ == "NoApplicableRealization" for item in report.records)
    assert report.system_changes == ()


def test_unknown_host_output_is_safe_evidence_and_never_an_admitted_value() -> None:
    world = _world()
    action = world.action_realizations[0]

    def unknown_execute(proposal: ActionProposal, state: object) -> HostActionExecution:
        return HostActionExecution(
            adapter_id=action.executor_id,
            boundary_output=object(),
            resulting_state_hint=state,
        )

    changed = replace(
        world,
        action_executors=_replace_handler(
            world.action_executors,
            action.executor_id,
            cast(ActionExecutor, unknown_execute),
        ),
    )
    report = perform_working(SOURCE, changed)
    action_report = report.action_report
    assert action_report is not None
    assert isinstance(action_report.functional_outcome, OutcomeUncertain)
    assert action_report.execution is not None
    occurrence = action_report.execution.reported_occurrence
    assert occurrence is not None
    assert occurrence.stable_representation is None
    assert isinstance(action_report.commitment, CommitmentWithheld)


def test_wrong_classifier_family_is_a_conformance_violation_not_invalid() -> None:
    world = _world()
    action = world.action_realizations[0]
    invalid_case = action.contract.result
    assert invalid_case is not None

    def wrong_classifier(
        _raw: object, _realization_id: str, proposal_id: str | None
    ) -> ResultClassification:
        assert proposal_id is not None
        return ResultClassification(
            result_case=invalid_case.cases[0],
            functional_outcome=ActionSucceeded(
                proposal_id="another-proposal",
                reported_value=TextValue(value="wrong kind"),
            ),
        )

    changed = replace(
        world,
        result_classifiers=_replace_handler(
            world.result_classifiers,
            action.classifier_id,
            cast(ResultClassifier, wrong_classifier),
        ),
    )
    report = perform_working(SOURCE, changed)
    violations = tuple(
        item
        for item in report.conformance_judgments
        if isinstance(item, RealizationConformanceViolation)
    )
    assert {item.category for item in violations} >= {
        ConformanceCategory.PROPOSAL_IDENTITY,
        ConformanceCategory.VALUE_KIND,
        ConformanceCategory.VALUE_DEFINITION,
    }
    assert report.expression_result is None
    assert report.trust_changes


@pytest.mark.parametrize(
    "observation",
    [
        ObservationUnavailable(observer_id="test.observer", reason="connection lost"),
        ObservationPartial(
            system_changes=(),
            resource_observations=(),
            observer_id="test.observer",
            unknown_facts=("remote state",),
        ),
        ObservationContradictory(
            system_changes=(),
            resource_observations=(),
            observer_id="test.observer",
            contradictions=("two revisions",),
        ),
    ],
)
def test_incomplete_observation_never_means_no_change_and_disables_realization(
    observation: object,
) -> None:
    world = _world()
    action = world.action_realizations[0]

    def observe(
        _proposal: ActionProposal,
        state: object,
        _execution: HostActionExecution,
    ) -> HostActionObservation:
        return HostActionObservation(
            status=cast(
                ObservationUnavailable | ObservationPartial | ObservationContradictory,
                observation,
            ),
            best_system_state=state,
            system_revision=world.system_revision,
        )

    changed = replace(
        world,
        action_observers=_replace_handler(
            world.action_observers,
            action.observer_id,
            cast(ActionObserver, observe),
        ),
    )
    report = perform_working(SOURCE, changed)
    assert isinstance(report.functional_outcome, OutcomeUncertain)
    assert report.trust_changes
    assert isinstance(report.trust_changes[0], WorldTrustChange)
    assert isinstance(report.action_report.commitment, CommitmentWithheld)  # type: ignore[union-attr]


def test_observer_exception_still_completes_mandatory_accounting_tail() -> None:
    world = _world()
    action = world.action_realizations[0]

    def broken_observer(
        _proposal: ActionProposal,
        _state: object,
        _execution: HostActionExecution,
    ) -> HostActionObservation:
        raise OSError("observer unavailable")

    changed = replace(
        world,
        action_observers=_replace_handler(
            world.action_observers,
            action.observer_id,
            cast(ActionObserver, broken_observer),
        ),
    )
    report = perform_working(SOURCE, changed)
    assert StageKind.ACTION_EXECUTED in report.completed_stages
    assert StageKind.SYSTEM_OBSERVED in report.completed_stages
    assert StageKind.CONFORMANCE_CHECKED in report.completed_stages
    assert StageKind.LOCAL_COMMITMENT_DECIDED in report.completed_stages
    assert StageKind.WORLD_TRUST_UPDATED in report.completed_stages
    document = adapt_pipeline_report(
        WorkbenchCaseDocument(
            schema_version=CASE_SCHEMA_VERSION,
            source=SOURCE,
            fixture="canonical_messenger",
            request="perform",
        ),
        report,
    )
    assert isinstance(document.outcome, dict)
    assert document.outcome["$record"] == "OutcomeUncertain"


def test_executor_exception_is_safe_and_observer_still_runs() -> None:
    world = _world()
    action = world.action_realizations[0]

    def broken_executor(_proposal: ActionProposal, _state: object) -> HostActionExecution:
        raise RuntimeError("host implementation failed")

    changed = replace(
        world,
        action_executors=_replace_handler(
            world.action_executors,
            action.executor_id,
            cast(ActionExecutor, broken_executor),
        ),
    )
    report = perform_working(SOURCE, changed)
    assert report.action_report.execution is not None  # type: ignore[union-attr]
    assert report.action_report.observation is not None  # type: ignore[union-attr]


def test_safe_occurrence_supports_stable_records_and_rejects_live_objects() -> None:
    stable = reported_occurrence(TextValue(value="hello"), realization_id="r", proposal_id="p")
    unavailable = reported_occurrence(object(), realization_id="r", proposal_id="p")
    assert stable.stable_representation is not None
    assert unavailable.stable_representation is None


def test_post_effect_conformance_retains_reality_and_blocks_next_selection() -> None:
    report = perform_working(SOURCE, _world({"fault": "undeclared_effect"}))
    assert len(report.system_changes) == 2
    assert report.trust_changes
    again = perform_working(SOURCE, cast(RuntimeWorld, report.world_after))
    assert any(type(item).__name__ == "NoApplicableRealization" for item in again.records)


def test_system_change_effect_identity_is_used_for_conformance() -> None:
    world = _world()
    action = world.action_realizations[0]
    contract = world.action_contract(action.action)
    assert contract is not None
    effect = create_meaning_key(namespace="test", name="different-effect")
    change = SystemChange(
        system=contract.system,
        effect=effect,
        description="different observed effect",
        before_revision=0,
        after_revision=1,
    )
    assert change.effect is effect


def test_unknown_stage_name_is_rejected_at_pipeline_api() -> None:
    with pytest.raises(ValueError, match="unknown pipeline stage"):
        inspect_working(SOURCE, _world(), through="not-a-stage")


@pytest.mark.parametrize(
    "alias",
    ["parse", "resolve", "check", "evaluate", "appraise", "execute", "observe", "commit"],
)
def test_pipeline_api_accepts_documented_stage_aliases(alias: str) -> None:
    report = inspect_working(SOURCE, _world(), through=alias)
    assert report.completed_stages
