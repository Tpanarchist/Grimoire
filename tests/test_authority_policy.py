from __future__ import annotations

from dataclasses import replace
from typing import cast

from grimoire.boundary import FixtureRequest
from grimoire.fixtures import fixture_registry
from grimoire.model import (
    ActionProposal,
    Admitted,
    Denied,
    JudgmentEvidence,
    MeaningKey,
    ObligationConclusion,
    ObligationJudgment,
    ResolvedAction,
)
from grimoire.planning import PlanningWorld, plan_action
from grimoire.resolution import ResolvedUpdateForm, resolve_form
from grimoire.runtime import appraise_action, form_action_proposal
from grimoire.syntax import parse
from grimoire.world import RuntimeWorld


def _world() -> RuntimeWorld:
    return fixture_registry().load(
        FixtureRequest(fixture="canonical_messenger", fixture_options={})
    )


def _proposal(world: RuntimeWorld) -> ActionProposal:
    resolved = resolve_form(parse("receipt <- do messenger.send(message)"), world)
    assert isinstance(resolved, ResolvedUpdateForm)
    assert isinstance(resolved.application.target, ResolvedAction)
    planned = plan_action(
        resolved.application.target,
        resolved.application.arguments,
        cast(PlanningWorld, world),
    )
    assert planned.failure is None
    assert planned.artifact is not None
    return form_action_proposal(
        action=planned.artifact,
        inputs=resolved.application.arguments,
        world=world,
        resource_estimates=planned.resource_estimates,
        planning_judgments=planned.obligation_judgments,
    )


def _authority_judgment(
    appraisal: Admitted | Denied, proposal: ActionProposal
) -> ObligationJudgment:
    authority = proposal.action.resolved.contract.relationship.authorities[0]
    return next(
        judgment
        for judgment in appraisal.judgments
        if isinstance(judgment, ObligationJudgment) and judgment.obligation == authority.meaning_key
    )


def test_canonical_policy_selects_its_registered_authority_interpreter() -> None:
    world = _world()
    proposal = _proposal(world)

    appraisal = appraise_action(world, proposal)

    assert isinstance(appraisal, Admitted)
    judgment = _authority_judgment(appraisal, proposal)
    assert judgment.rule_id == world.system_policy.authority_rule_id
    assert judgment.applicable_policy == world.system_policy.identifier
    assert judgment.conclusion is ObligationConclusion.SATISFIED
    assert judgment.evidence == (JudgmentEvidence(label="authority", value="present"),)


def test_policy_authority_override_changes_judgment_and_preserves_evidence() -> None:
    world = _world()
    proposal = _proposal(world)
    override_rule = "coverage.policy.authority.deny"
    declared_binding = next(
        binding
        for binding in world.obligation_evaluators
        if binding.identifier == world.system_policy.authority_rule_id
    )
    evaluator_evidence = (JudgmentEvidence(label="policy_override", value="denied"),)

    def deny_authority(
        _obligation: object, _proposal: ActionProposal, _world: RuntimeWorld
    ) -> ObligationJudgment:
        return ObligationJudgment(
            obligation=MeaningKey(value="coverage:incorrect-handler-identity"),
            rule_id="coverage.incorrect-handler-rule",
            evidence=evaluator_evidence,
            conclusion=ObligationConclusion.UNSATISFIED,
            applicable_policy="coverage.incorrect-handler-policy",
        )

    changed = replace(
        world,
        system_policy=replace(world.system_policy, authority_rule_id=override_rule),
        obligation_evaluators=tuple(
            sorted(
                (
                    *world.obligation_evaluators,
                    replace(
                        declared_binding,
                        identifier=override_rule,
                        handler=deny_authority,
                    ),
                ),
                key=lambda binding: binding.identifier,
            )
        ),
    )

    appraisal = appraise_action(changed, proposal)

    assert isinstance(appraisal, Denied)
    judgment = _authority_judgment(appraisal, proposal)
    authority = proposal.action.resolved.contract.relationship.authorities[0]
    assert judgment.obligation == authority.meaning_key
    assert judgment.rule_id == override_rule
    assert judgment.applicable_policy == changed.system_policy.identifier
    assert judgment.conclusion is ObligationConclusion.UNSATISFIED
    assert judgment.evidence == evaluator_evidence


def test_unregistered_policy_authority_interpreter_denies_without_crashing() -> None:
    world = _world()
    proposal = _proposal(world)
    missing_rule = "coverage.policy.authority.unregistered"
    changed = replace(
        world,
        system_policy=replace(world.system_policy, authority_rule_id=missing_rule),
    )

    appraisal = appraise_action(changed, proposal)

    assert isinstance(appraisal, Denied)
    judgment = _authority_judgment(appraisal, proposal)
    assert judgment.rule_id == missing_rule
    assert judgment.conclusion is ObligationConclusion.UNKNOWN
    assert judgment.evidence == ()
    assert judgment.unknown_facts == ("System policy authority evaluator is unavailable",)


def test_policy_authority_interpreter_returning_wrong_shape_is_unknown() -> None:
    world = _world()
    proposal = _proposal(world)

    def invalid_judgment(
        _obligation: object, _proposal: ActionProposal, _world: RuntimeWorld
    ) -> object:
        return "not an obligation judgment"

    changed = replace(
        world,
        obligation_evaluators=tuple(
            replace(binding, handler=invalid_judgment)
            if binding.identifier == world.system_policy.authority_rule_id
            else binding
            for binding in world.obligation_evaluators
        ),
    )

    appraisal = appraise_action(changed, proposal)

    assert isinstance(appraisal, Denied)
    judgment = _authority_judgment(appraisal, proposal)
    assert judgment.conclusion is ObligationConclusion.UNKNOWN
    assert judgment.evidence == (JudgmentEvidence(label="host_result", value="builtins.str"),)
    assert judgment.unknown_facts == ("obligation evaluator returned an invalid judgment",)
