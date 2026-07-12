"""Lazy entry points for ordinary, independently removable demonstration worlds."""

from __future__ import annotations

from grimoire.model import MessengerMode
from grimoire.world import RuntimeWorld


def load_canonical_world(*, scenario: str | MessengerMode = "success") -> RuntimeWorld:
    from grimoire.fixtures.canonical import load_canonical_world as build

    return build(scenario=scenario)


def load_alternate_world() -> RuntimeWorld:
    from grimoire.fixtures.alternate import load_alternate_world as build

    return build()


__all__ = ["load_alternate_world", "load_canonical_world"]
