"""Pure, explicit replacement of immutable local structural paths."""

from __future__ import annotations

from dataclasses import replace

from grimoire.model import (
    Binding,
    Invalid,
    LocalChange,
    LocalState,
    Name,
    ObjectValue,
    ResolvedLocation,
    Value,
)


def replace_location(
    state: LocalState,
    location: ResolvedLocation,
    value: Value,
) -> tuple[LocalState, LocalChange] | Invalid:
    """Return a new state and one explicit change without mutating ``state``.

    Root bindings may be introduced. Every segment of a nested location must
    already be structural data in an ``ObjectValue``; map keys never participate
    in dotted replacement.
    """

    root, *tail = location.path
    before = state.get(root)
    if not tail:
        if before == value:
            return Invalid(reason="replacement would not change the local value")
        changed = state.bind(root, value)
        return changed, LocalChange(path=location.path, before=before, after=value)

    if before is None:
        return Invalid(reason=f"nested location root {root} is absent")
    rebuilt = _replace_object_path(before, tuple(tail), value)
    if isinstance(rebuilt, Invalid):
        return rebuilt
    if rebuilt == before:
        return Invalid(reason="replacement would not change the local value")
    changed = state.bind(root, rebuilt)
    return changed, LocalChange(path=location.path, before=location.current, after=value)


def _replace_object_path(
    current: Value,
    path: tuple[Name, ...],
    value: Value,
) -> Value | Invalid:
    if not isinstance(current, ObjectValue):
        return Invalid(reason=f"{path[0]} is not within a structural object")

    segment, *tail = path
    existing = current.field(segment)
    if existing is None:
        return Invalid(reason=f"nested structural location {segment} is absent")

    replacement: Value
    if tail:
        nested = _replace_object_path(existing, tuple(tail), value)
        if isinstance(nested, Invalid):
            return nested
        replacement = nested
    else:
        replacement = value

    fields = tuple(
        Binding(name=binding.name, value=replacement) if binding.name == segment else binding
        for binding in current.fields
    )
    return replace(current, fields=fields)


__all__ = ["replace_location"]
