from __future__ import annotations

from grimoire.boundary import FixtureRequest
from grimoire.fixtures import fixture_registry
from grimoire.pipeline import perform_working, prepare_working
from grimoire.world import RuntimeWorld

SOURCE = "receipt <- do messenger.send(message)"


def _world() -> RuntimeWorld:
    return fixture_registry().load(
        FixtureRequest(fixture="canonical_messenger", fixture_options={})
    )


def test_fingerprint_includes_caller_requirements_and_resource_estimates() -> None:
    ordinary = perform_working(SOURCE, _world())
    required = perform_working(SOURCE, _world(), requirements=("audited",))

    ordinary_fingerprint = ordinary.preparation_fingerprint
    required_fingerprint = required.preparation_fingerprint
    assert ordinary_fingerprint is not None
    assert required_fingerprint is not None
    assert ordinary_fingerprint.digest != required_fingerprint.digest
    assert ordinary_fingerprint.data.caller_requirements == ()
    assert required_fingerprint.data.caller_requirements == ("audited",)
    assert required_fingerprint.data.resource_estimates_json != "[]"


def test_prepare_and_perform_share_the_exact_requirement_fingerprint() -> None:
    ordinary = prepare_working(SOURCE, _world())
    preview = prepare_working(SOURCE, _world(), requirements=("audited",))
    performed = perform_working(SOURCE, _world(), requirements=("audited",))

    assert ordinary.preparation_fingerprint is not None
    assert preview.preparation_fingerprint is not None
    assert preview.preparation_fingerprint != ordinary.preparation_fingerprint
    assert preview.preparation_fingerprint == performed.preparation_fingerprint
    assert preview.preparation_fingerprint.data.caller_requirements == ("audited",)


def test_source_identity_is_deterministic_and_content_addressed() -> None:
    first = prepare_working(SOURCE, _world()).preparation_fingerprint
    second = prepare_working(SOURCE, _world()).preparation_fingerprint
    changed = prepare_working("do messenger.send(message)", _world()).preparation_fingerprint

    assert first is not None
    assert second is not None
    assert changed is not None
    assert first.data.source_id == second.data.source_id
    assert first.data.source_id.startswith("source:sha256:")
    assert first.data.source_id != changed.data.source_id
    assert first.digest != changed.digest
