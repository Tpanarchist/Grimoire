"""Generic registry and independently removable demonstration fixtures."""

from grimoire.fixtures.registry import (
    FixtureLoadError,
    FixtureRegistration,
    FixtureRegistry,
    fixture_registry,
)

__all__ = [
    "FixtureLoadError",
    "FixtureRegistration",
    "FixtureRegistry",
    "fixture_registry",
]
