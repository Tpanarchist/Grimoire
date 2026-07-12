"""Fixture-local option documents for the demonstration worlds."""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CanonicalFault(StrEnum):
    """Host faults available to the canonical in-memory action adapter."""

    NONE = "none"
    BEFORE_EFFECT = "before_effect"
    AFTER_EFFECT_BEFORE_RESULT = "after_effect_before_result"
    UNDECLARED_EFFECT = "undeclared_effect"
    UNDECLARED_RESOURCE = "undeclared_resource"
    INACCURATE_RESOURCE = "inaccurate_resource"


class CanonicalFixtureOptions(BaseModel):
    """Strict causes used to construct a fresh canonical world."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    actor_authority: tuple[str, ...] = ("deliver",)
    message: str = "hello"
    fault: CanonicalFault = CanonicalFault.NONE
    resource_limits: dict[str, int] = Field(default_factory=lambda: {"delivery_work": 10})

    @field_validator("fault", mode="before")
    @classmethod
    def fault_is_a_declared_enum(cls, value: object) -> CanonicalFault:
        if isinstance(value, CanonicalFault):
            return value
        if isinstance(value, str):
            return CanonicalFault(value)
        raise ValueError("fault must name a declared canonical fault")

    @field_validator("actor_authority")
    @classmethod
    def authority_is_named_and_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not item.strip() or "\x00" in item for item in value):
            raise ValueError("authority entries must be non-empty names without NUL")
        if len(set(value)) != len(value):
            raise ValueError("authority entries must be unique")
        return tuple(sorted(value))

    @field_validator("message")
    @classmethod
    def message_has_no_nul(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("message must not contain NUL")
        return value

    @field_validator("resource_limits")
    @classmethod
    def only_delivery_work_is_bounded(cls, value: dict[str, int]) -> dict[str, int]:
        if set(value) - {"delivery_work"}:
            raise ValueError("canonical resource_limits only supports delivery_work")
        if any(isinstance(limit, bool) or limit < 0 for limit in value.values()):
            raise ValueError("resource limits must be non-negative integers")
        return dict(sorted(value.items()))

    @classmethod
    def from_mapping(cls, options: Mapping[str, object]) -> CanonicalFixtureOptions:
        prepared = dict(options)
        limits = prepared.get("resource_limits")
        if isinstance(limits, Mapping):
            prepared["resource_limits"] = dict(limits)
        return cls.model_validate(prepared, strict=True)


class AlternateFixtureOptions(BaseModel):
    """Strict data used to construct the unrelated pure-operation fixture."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    samples: tuple[int, ...] = (2, 3, 2)
    marker: int = 2

    @field_validator("samples")
    @classmethod
    def samples_are_integers(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        if any(isinstance(item, bool) for item in value):
            raise ValueError("samples must contain integers rather than booleans")
        return value

    @field_validator("marker")
    @classmethod
    def marker_is_an_integer(cls, value: int) -> int:
        if isinstance(value, bool):
            raise ValueError("marker must be an integer rather than a boolean")
        return value

    @classmethod
    def from_mapping(cls, options: Mapping[str, object]) -> AlternateFixtureOptions:
        return cls.model_validate(dict(options), strict=True)


__all__ = [
    "AlternateFixtureOptions",
    "CanonicalFault",
    "CanonicalFixtureOptions",
]
