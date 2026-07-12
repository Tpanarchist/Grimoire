"""Defensive branch coverage for independently owned V0 fixtures."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import cast

import pytest
from pydantic import ValidationError

import grimoire.fixtures.alternate as alternate
import grimoire.fixtures.canonical as canonical
from grimoire.boundary import FixtureRequest
from grimoire.fixtures import fixture_registry
from grimoire.fixtures.messenger import (
    AuditEntry,
    Delivery,
    MessengerBoundaryResult,
    MessengerResultKind,
    MessengerState,
    receipt_value,
)
from grimoire.fixtures.options import (
    AlternateFixtureOptions,
    CanonicalFault,
    CanonicalFixtureOptions,
)
from grimoire.fixtures.registry import (
    FixtureLoadError,
    FixtureRegistration,
    FixtureRegistry,
)
from grimoire.model import (
    Absent,
    CollectionValue,
    IntegerValue,
    Invalid,
    MapValue,
    ObjectValue,
    ResolvedContext,
    ResultKind,
    TextValue,
    ValueProduced,
)
from grimoire.runtime import ResultClassification
from grimoire.world import RuntimeWorld


def _world(fixture: str, options: Mapping[str, object] | None = None) -> RuntimeWorld:
    return fixture_registry().load(
        FixtureRequest(
            fixture=fixture,
            fixture_options={} if options is None else options,
        )
    )


@pytest.mark.parametrize(
    "factory",
    [
        lambda: Delivery(identifier="", payload="x", complete=True),
        lambda: AuditEntry(identifier="", description="x"),
        lambda: AuditEntry(identifier="audit", description=""),
        lambda: MessengerState(next_receipt=0),
        lambda: MessengerState(revision=-1),
        lambda: MessengerState(
            deliveries=(
                Delivery(identifier="same", payload="a", complete=True),
                Delivery(identifier="same", payload="b", complete=False),
            )
        ),
        lambda: MessengerState(
            audit_entries=(
                AuditEntry(identifier="same", description="a"),
                AuditEntry(identifier="same", description="b"),
            )
        ),
        lambda: MessengerBoundaryResult(
            proposal_id="",
            kind=MessengerResultKind.FAILED,
            reason="failed",
        ),
        lambda: MessengerBoundaryResult(
            proposal_id="p",
            kind=MessengerResultKind.SUCCEEDED,
        ),
        lambda: MessengerBoundaryResult(
            proposal_id="p",
            kind=MessengerResultKind.SUCCEEDED,
            receipt_identifier="r",
            reason="unexpected",
        ),
        lambda: MessengerBoundaryResult(
            proposal_id="p",
            kind=MessengerResultKind.FAILED,
        ),
        lambda: MessengerBoundaryResult(
            proposal_id="p",
            kind=MessengerResultKind.PARTIAL,
            receipt_identifier="unexpected",
            reason="partial",
        ),
        lambda: receipt_value(""),
    ],
)
def test_fixture_owned_messenger_records_reject_invalid_states(
    factory: Callable[[], object],
) -> None:
    with pytest.raises(ValueError):
        factory()


def test_fixture_owned_messenger_records_accept_each_boundary_family() -> None:
    success = MessengerBoundaryResult(
        proposal_id="p",
        kind=MessengerResultKind.SUCCEEDED,
        receipt_identifier="r",
    )
    failed = MessengerBoundaryResult(
        proposal_id="p",
        kind=MessengerResultKind.FAILED,
        reason="failed",
    )
    partial = MessengerBoundaryResult(
        proposal_id="p",
        kind=MessengerResultKind.PARTIAL,
        reason="partial",
    )
    assert success.receipt_identifier == "r"
    assert failed.reason and partial.reason
    receipt = receipt_value("r")
    assert isinstance(receipt, ObjectValue)
    assert receipt.field("identifier") == TextValue(value="r")


@pytest.mark.parametrize(
    "options",
    [
        {"fault": 1},
        {"fault": "unknown"},
        {"actor_authority": ("",)},
        {"actor_authority": ("same", "same")},
        {"message": "bad\x00message"},
        {"resource_limits": {"unknown": 1}},
        {"resource_limits": {"delivery_work": -1}},
        {"resource_limits": {"delivery_work": True}},
    ],
)
def test_canonical_fixture_options_reject_invalid_causes(options: dict[str, object]) -> None:
    with pytest.raises((ValidationError, ValueError)):
        CanonicalFixtureOptions.from_mapping(options)


def test_canonical_fixture_options_normalize_enum_authority_and_mapping() -> None:
    declared = CanonicalFixtureOptions.from_mapping(
        {
            "fault": CanonicalFault.NONE,
            "actor_authority": ("z", "a"),
            "resource_limits": {"delivery_work": 3},
        }
    )
    text = CanonicalFixtureOptions.from_mapping({"fault": "before_effect"})
    assert declared.actor_authority == ("a", "z")
    assert declared.resource_limits == {"delivery_work": 3}
    assert text.fault is CanonicalFault.BEFORE_EFFECT


@pytest.mark.parametrize(
    "options",
    [
        {"samples": (True,)},
        {"marker": True},
    ],
)
def test_alternate_fixture_options_reject_booleans(options: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        AlternateFixtureOptions.from_mapping(options)


def test_alternate_fixture_validators_defend_direct_host_calls() -> None:
    with pytest.raises(ValueError, match="booleans"):
        AlternateFixtureOptions.samples_are_integers((True,))
    with pytest.raises(ValueError, match="boolean"):
        AlternateFixtureOptions.marker_is_an_integer(True)


def test_fixture_registry_rejects_invalid_registration_and_lookup() -> None:
    def loader(_options: Mapping[str, object]) -> RuntimeWorld:
        return _world("alternate")

    with pytest.raises(FixtureLoadError, match="identifiers"):
        FixtureRegistration(identifier="", loader=loader)
    registration = FixtureRegistration(identifier="one", loader=loader)
    with pytest.raises(FixtureLoadError, match="unique"):
        FixtureRegistry(registrations=(registration, registration), default_fixture="one")
    with pytest.raises(FixtureLoadError, match="default"):
        FixtureRegistry(registrations=(registration,), default_fixture="missing")
    registry = FixtureRegistry(registrations=(registration,), default_fixture="one")
    with pytest.raises(FixtureLoadError, match="unknown fixture"):
        registry.load(FixtureRequest(fixture="missing", fixture_options={}))


def test_alternate_defensive_operation_and_classifier_paths() -> None:
    world = _world("alternate")
    realization = world.operation_realizations[0]
    context = cast(ResolvedContext, object())
    estimate = alternate._estimate_measure(realization, context, (), world)
    assert estimate[0].amount == 0
    assert isinstance(alternate._measure(TextValue(value="bad"), ()), Invalid)
    assert isinstance(
        alternate._measure(CollectionValue(items=()), (TextValue(value="bad"),)),
        Invalid,
    )
    classifier = alternate._operation_classifier(world.operation_contracts[0])
    invalid = Invalid(reason="bad")
    classified = cast(ResultClassification, classifier(invalid, realization.identifier, None))
    unknown = cast(ResultClassification, classifier(object(), realization.identifier, None))
    assert isinstance(classified, ResultClassification)
    assert classified.result_case is not None
    assert classified.result_case.kind is ResultKind.INVALID_INPUT
    assert unknown.result_case is None


def test_canonical_defensive_operations_estimators_and_classifiers() -> None:
    world = _world("canonical_messenger")
    context = cast(ResolvedContext, object())
    by_meaning = {item.operation: item for item in world.operation_realizations}
    contracts = {item.meaning_key: item for item in world.operation_contracts}

    contains = next(item for item in by_meaning.values() if "contains" in item.identifier)
    subtract = next(item for item in by_meaning.values() if "subtract" in item.identifier)
    at = next(item for item in by_meaning.values() if ".at." in item.identifier)
    assert canonical._estimate_contains(contains, context, (), world)[0].amount == 0
    assert canonical._estimate_subtract(subtract, context, (), world)[0].amount == 0
    assert canonical._estimate_at(at, context, (), world)[0].amount == 0

    assert isinstance(canonical._contains(TextValue(value="bad"), ()), Invalid)
    assert isinstance(canonical._contains(CollectionValue(items=()), ()), Invalid)
    assert isinstance(canonical._subtract(TextValue(value="bad"), ()), Invalid)
    assert isinstance(
        canonical._subtract(IntegerValue(value=1), (TextValue(value="bad"),)), Invalid
    )
    assert isinstance(canonical._at(TextValue(value="bad"), ()), Invalid)
    assert isinstance(canonical._at(MapValue(entries=()), (IntegerValue(value=1),)), Invalid)
    assert isinstance(
        canonical._at(
            MapValue(entries=((TextValue(value="key"), IntegerValue(value=1)),)),
            (TextValue(value="key"),),
        ),
        ValueProduced,
    )

    at_classifier = canonical._operation_classifier(contracts[at.operation])
    absent_classification = cast(
        ResultClassification,
        at_classifier(Absent(reason="missing"), at.identifier, None),
    )
    invalid_classification = cast(
        ResultClassification,
        at_classifier(Invalid(reason="bad"), at.identifier, None),
    )
    unknown_classification = cast(
        ResultClassification,
        at_classifier(object(), at.identifier, None),
    )
    assert absent_classification.result_case is not None
    assert invalid_classification.result_case is not None
    assert unknown_classification.result_case is None


@pytest.mark.parametrize("fault", ["undeclared_resource", "inaccurate_resource"])
def test_resource_faults_are_accounted_and_disable_the_realization(fault: str) -> None:
    from grimoire.pipeline import perform_working

    report = perform_working(
        "receipt <- do messenger.send(message)",
        _world("canonical_messenger", {"fault": fault}),
    )
    assert report.resource_discrepancies
    assert report.trust_changes
