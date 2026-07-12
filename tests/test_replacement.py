from dataclasses import FrozenInstanceError

import pytest

from grimoire.model import (
    Binding,
    DefinitionKind,
    Invalid,
    LocalState,
    Name,
    ObjectValue,
    ResolutionTrace,
    ResolvedLocation,
    SemanticDefinition,
    TextValue,
    create_meaning_key,
)
from grimoire.replacement import replace_location


def _name(text: str) -> Name:
    return Name(text=text)


def _definition(label: str) -> SemanticDefinition:
    return SemanticDefinition(
        meaning_key=create_meaning_key(namespace="test", name=label),
        kind=DefinitionKind.VALUE,
        description=f"test value {label}",
    )


def _location(*segments: str, current: TextValue | None = None) -> ResolvedLocation:
    return ResolvedLocation(
        path=tuple(_name(segment) for segment in segments),
        current=current,
        definition=_definition(segments[-1]) if current is not None else None,
        trace=ResolutionTrace(),
    )


def test_root_replacement_can_create_binding_without_mutation() -> None:
    before = LocalState()
    after_value = TextValue(value="new")

    result = replace_location(before, _location("answer"), after_value)

    assert isinstance(result, tuple)
    after, change = result
    assert before.get("answer") is None
    assert after.get("answer") == after_value
    assert change.before is None
    assert change.after == after_value
    with pytest.raises(FrozenInstanceError):
        after.bindings = ()  # type: ignore[misc]


def test_nested_replacement_rebuilds_only_structural_path() -> None:
    leaf = TextValue(value="before")
    sibling = TextValue(value="preserved")
    child = ObjectValue(
        type_name=_name("Child"),
        fields=(Binding(name=_name("leaf"), value=leaf),),
    )
    root = ObjectValue(
        type_name=_name("Root"),
        fields=(
            Binding(name=_name("child"), value=child),
            Binding(name=_name("sibling"), value=sibling),
        ),
    )
    state = LocalState(bindings=(Binding(name=_name("root"), value=root),))
    value = TextValue(value="after")

    result = replace_location(state, _location("root", "child", "leaf", current=leaf), value)

    assert isinstance(result, tuple)
    changed, change = result
    changed_root = changed.get("root")
    assert isinstance(changed_root, ObjectValue)
    changed_child = changed_root.field("child")
    assert isinstance(changed_child, ObjectValue)
    assert changed_child.field("leaf") == value
    assert changed_root.field("sibling") is sibling
    assert state.get("root") is root
    assert change.before is leaf
    assert change.after is value


@pytest.mark.parametrize(
    ("state", "path", "reason"),
    [
        (LocalState(), ("missing", "leaf"), "root"),
        (
            LocalState(bindings=(Binding(name=_name("root"), value=TextValue(value="flat")),)),
            ("root", "leaf"),
            "structural object",
        ),
        (
            LocalState(
                bindings=(
                    Binding(
                        name=_name("root"),
                        value=ObjectValue(type_name=_name("Root")),
                    ),
                )
            ),
            ("root", "leaf"),
            "absent",
        ),
    ],
)
def test_invalid_nested_replacement_is_explicit(
    state: LocalState,
    path: tuple[str, ...],
    reason: str,
) -> None:
    result = replace_location(state, _location(*path), TextValue(value="value"))

    assert isinstance(result, Invalid)
    assert reason in result.reason
    assert state == state


def test_noop_replacement_is_invalid() -> None:
    value = TextValue(value="same")
    state = LocalState(bindings=(Binding(name=_name("root"), value=value),))

    result = replace_location(state, _location("root", current=value), value)

    assert isinstance(result, Invalid)
    assert "would not change" in result.reason
