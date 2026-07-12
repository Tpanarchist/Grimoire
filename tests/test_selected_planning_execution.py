from __future__ import annotations

from dataclasses import replace
from typing import cast

import pytest

import grimoire.pipeline as pipeline
from grimoire.boundary import FixtureRequest
from grimoire.fixtures import fixture_registry
from grimoire.model import (
    ActionProposal,
    Admitted,
    MeaningKey,
    ObligationConclusion,
    OperationInvocation,
    ResolvedAction,
    ResolvedOperation,
    ValueProduced,
)
from grimoire.planning import PlanningWorld, plan_action, plan_operation
from grimoire.resolution import resolve_form
from grimoire.syntax import parse
from grimoire.world import RuntimeWorld


def _world() -> RuntimeWorld:
    return fixture_registry().load(
        FixtureRequest(fixture="canonical_messenger", fixture_options={})
    )


def test_rejected_action_evidence_and_path_cost_do_not_contaminate_proposal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _world()
    source = "receipt <- do messenger.send(message)"
    resolved = resolve_form(parse(source), world)
    assert isinstance(resolved.application.target, ResolvedAction)
    planned = plan_action(
        resolved.application.target,
        resolved.application.arguments,
        cast(PlanningWorld, world),
    )
    assert planned.artifact is not None
    assert planned.resource_estimates
    assert planned.obligation_judgments
    terminal = planned.resource_estimates[-1]
    rejected_estimate = replace(terminal, realization_id="rejected.action")
    path_estimate = replace(terminal, realization_id="selected.path")
    rejected_judgment = replace(
        planned.obligation_judgments[0],
        obligation=MeaningKey(value="test:rejected-action"),
        conclusion=ObligationConclusion.UNSATISFIED,
    )
    contaminated = replace(
        planned,
        obligation_judgments=(*planned.obligation_judgments, rejected_judgment),
        resource_estimates=(rejected_estimate, path_estimate, *planned.resource_estimates),
        selected_resource_estimates=(path_estimate, *planned.selected_resource_estimates),
    )
    monkeypatch.setattr(pipeline, "plan_action", lambda *_args, **_kwargs: contaminated)

    report = pipeline.prepare_working(source, world)

    assert isinstance(report.judgment, Admitted)
    proposal = next(record for record in report.records if isinstance(record, ActionProposal))
    selected = proposal.action.selection.selected_realization_id
    assert {item.realization_id for item in proposal.resource_estimates} == {selected}
    assert rejected_judgment not in proposal.obligation_judgments
    assert rejected_estimate in report.resource_estimates
    assert path_estimate in report.resource_estimates


def test_rejected_operation_evidence_and_path_cost_do_not_contaminate_invocation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _world()
    source = "player.inventory.contains(key)"
    resolved = resolve_form(parse(source), world)
    assert isinstance(resolved.application.target, ResolvedOperation)
    planned = plan_operation(
        resolved.application.target,
        resolved.application.arguments,
        cast(PlanningWorld, world),
    )
    assert planned.artifact is not None
    assert planned.resource_estimates
    assert planned.obligation_judgments
    terminal = planned.resource_estimates[-1]
    rejected_estimate = replace(terminal, realization_id="rejected.operation")
    path_estimate = replace(terminal, realization_id="selected.path")
    rejected_judgment = replace(
        planned.obligation_judgments[0],
        obligation=MeaningKey(value="test:rejected-operation"),
        conclusion=ObligationConclusion.UNSATISFIED,
    )
    contaminated = replace(
        planned,
        obligation_judgments=(*planned.obligation_judgments, rejected_judgment),
        resource_estimates=(rejected_estimate, path_estimate, *planned.resource_estimates),
        selected_resource_estimates=(path_estimate, *planned.selected_resource_estimates),
    )
    monkeypatch.setattr(pipeline, "plan_operation", lambda *_args, **_kwargs: contaminated)

    report = pipeline.prepare_working(source, world)

    assert isinstance(report.expression_result, ValueProduced)
    derivation = report.expression_result.derivation
    assert derivation is not None
    invocation: OperationInvocation = derivation.invocation
    selected = invocation.operation.selection.selected_realization_id
    assert {item.realization_id for item in invocation.resource_estimates} == {selected}
    assert rejected_judgment not in invocation.contract_judgments
    assert rejected_estimate in report.resource_estimates
    assert path_estimate in report.resource_estimates
