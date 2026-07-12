"""Generic loading of independently validated demonstration fixtures."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from grimoire.boundary import FixtureRequest
from grimoire.world import RuntimeWorld

type FixtureLoader = Callable[[Mapping[str, object]], RuntimeWorld]


class FixtureLoadError(ValueError):
    """A fixture name is unknown or its local options are invalid."""


@dataclass(frozen=True, slots=True, kw_only=True)
class FixtureRegistration:
    """One opaque fixture name and its independently owned loader."""

    identifier: str
    loader: FixtureLoader

    def __post_init__(self) -> None:
        if not self.identifier.strip():
            raise FixtureLoadError("fixture identifiers cannot be empty")


@dataclass(frozen=True, slots=True, kw_only=True)
class FixtureRegistry:
    """An immutable registry with a caller-visible default fixture."""

    registrations: tuple[FixtureRegistration, ...]
    default_fixture: str

    def __post_init__(self) -> None:
        names = tuple(item.identifier for item in self.registrations)
        if len(set(names)) != len(names):
            raise FixtureLoadError("fixture identifiers must be unique")
        if self.default_fixture not in names:
            raise FixtureLoadError("default fixture must be registered")

    def load(self, request: FixtureRequest) -> RuntimeWorld:
        """Load a fresh world while leaving option validation to its fixture."""

        registration = next(
            (item for item in self.registrations if item.identifier == request.fixture),
            None,
        )
        if registration is None:
            available = ", ".join(sorted(item.identifier for item in self.registrations))
            raise FixtureLoadError(
                f"unknown fixture {request.fixture!r}; available fixtures: {available}"
            )
        return registration.loader(request.fixture_options)


def fixture_registry() -> FixtureRegistry:
    """Build the ordinary V0 fixture registry without loading either world."""

    from grimoire.fixtures.alternate import load_alternate_world
    from grimoire.fixtures.canonical import load_canonical_world

    return FixtureRegistry(
        registrations=(
            FixtureRegistration(identifier="alternate", loader=load_alternate_world),
            FixtureRegistration(
                identifier="canonical_messenger",
                loader=load_canonical_world,
            ),
        ),
        default_fixture="canonical_messenger",
    )


__all__ = [
    "FixtureLoadError",
    "FixtureRegistration",
    "FixtureRegistry",
    "fixture_registry",
]
