"""Strict imported and exported documents for the V0 workbench."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence, Set
from dataclasses import dataclass, fields, is_dataclass
from enum import Enum
from pathlib import Path
from types import MappingProxyType
from typing import Literal, cast

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator

CASE_SCHEMA_VERSION: Literal["grimoire.workbench.case.v1"] = "grimoire.workbench.case.v1"
REPORT_SCHEMA_VERSION: Literal["grimoire.workbench.report.v1"] = "grimoire.workbench.report.v1"

type RequestKind = Literal["open", "inspect", "prepare", "perform"]
type StageName = Literal[
    "source",
    "parsed",
    "resolved",
    "checked",
    "realization_planned",
    "location_validated",
    "replacement_prepared",
    "resource_estimated",
    "value_evaluated",
    "action_proposed",
    "appraised",
    "action_executed",
    "system_observed",
    "conformance_checked",
    "local_commitment_decided",
    "world_trust_updated",
    "local_replaced",
    "reported",
]

REQUEST_KINDS: tuple[RequestKind, ...] = ("open", "inspect", "prepare", "perform")
STAGE_NAMES: tuple[StageName, ...] = (
    "source",
    "parsed",
    "resolved",
    "checked",
    "realization_planned",
    "location_validated",
    "replacement_prepared",
    "resource_estimated",
    "value_evaluated",
    "action_proposed",
    "appraised",
    "action_executed",
    "system_observed",
    "conformance_checked",
    "local_commitment_decided",
    "world_trust_updated",
    "local_replaced",
    "reported",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class FixtureRequest:
    """Trusted request passed opaquely from the workbench to a fixture loader."""

    fixture: str
    fixture_options: Mapping[str, object]

    def __post_init__(self) -> None:
        fixture = self.fixture.strip()
        if not fixture or "\x00" in fixture:
            raise ValueError("fixture must be a non-empty name without NUL characters")
        object.__setattr__(self, "fixture", fixture)
        object.__setattr__(
            self,
            "fixture_options",
            cast(Mapping[str, object], _freeze_json(dict(self.fixture_options))),
        )


class WorkbenchCaseDocument(BaseModel):
    """A strict, independently versioned request entering the workbench."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    schema_version: Literal["grimoire.workbench.case.v1"]
    source: str = Field(min_length=1)
    fixture: str = Field(min_length=1)
    fixture_options: dict[str, JsonValue] = Field(default_factory=dict)
    request: RequestKind = "open"
    through: StageName | None = None
    planning_requirements: tuple[str, ...] = ()

    @field_validator("source", "fixture")
    @classmethod
    def text_must_not_contain_nul(cls, value: str) -> str:
        """Reject text that cannot be transported as a portable document."""

        if "\x00" in value:
            raise ValueError("value must not contain NUL characters")
        return value

    @field_validator("planning_requirements")
    @classmethod
    def requirements_must_be_named(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        """Require stable, non-empty host boundary names."""

        if any(not item.strip() or "\x00" in item for item in value):
            raise ValueError("planning requirements must be non-empty names without NUL")
        if len(set(value)) != len(value):
            raise ValueError("planning requirements must not contain duplicates")
        return value

    @model_validator(mode="after")
    def performance_cannot_stop_early(self) -> WorkbenchCaseDocument:
        """Early stopping is analysis and never authorizes effects."""

        if self.request == "perform" and self.through is not None:
            raise ValueError("perform requests cannot specify through")
        if self.request not in {"prepare", "perform"} and self.planning_requirements:
            raise ValueError("planning requirements are only valid for prepare or perform requests")
        if self.request == "prepare" and self.through is not None and self.planning_requirements:
            raise ValueError(
                "a requirement-aware preparation cannot specify through; "
                "full preparation is required for an authorization fingerprint"
            )
        return self

    def fixture_request(self) -> FixtureRequest:
        """Create the immutable request consumed by a fixture registry."""

        return FixtureRequest(fixture=self.fixture, fixture_options=self.fixture_options)


class WorkbenchReportDocument(BaseModel):
    """A strict projection of one analysis or performance report."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    schema_version: Literal["grimoire.workbench.report.v1"]
    source: str = Field(min_length=1)
    fixture: str = Field(min_length=1)
    fixture_options: dict[str, JsonValue]
    request: RequestKind
    through: StageName | None
    planning_requirements: tuple[str, ...]
    completed_stages: tuple[StageName, ...]
    preparation_fingerprint: JsonValue | None = None
    outcome: JsonValue | None = None
    local_changes: tuple[JsonValue, ...] = ()
    system_changes: tuple[JsonValue, ...] = ()
    conformance_judgments: tuple[JsonValue, ...] = ()
    resource_accounting: tuple[JsonValue, ...] = ()
    artifacts: dict[str, JsonValue]


def to_json_value(value: object) -> JsonValue:
    """Convert a trusted record tree into deterministic tagged JSON data."""

    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise TypeError("non-finite floats are not valid workbench JSON values")
        return value
    if isinstance(value, Enum):
        return to_json_value(value.value)
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, BaseModel):
        return cast(JsonValue, value.model_dump(mode="json", exclude_none=True))
    if is_dataclass(value) and not isinstance(value, type):
        result: dict[str, JsonValue] = {"$record": type(value).__name__}
        for field in fields(value):
            if field.metadata.get("serialize", True):
                result[field.name] = to_json_value(getattr(value, field.name))
        return result
    if isinstance(value, Mapping):
        converted: dict[str, JsonValue] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("workbench JSON mappings require string keys")
            converted[key] = to_json_value(item)
        return converted
    if isinstance(value, Set):
        items = [to_json_value(item) for item in value]
        return sorted(items, key=_stable_json_sort_key)
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [to_json_value(item) for item in value]
    raise TypeError(f"cannot serialize {type(value).__name__} as workbench JSON")


def report_json(document: WorkbenchReportDocument, *, indent: int | None = 2) -> str:
    """Serialize a report consistently, omitting genuinely absent artifacts."""

    return document.model_dump_json(indent=indent, exclude_none=True)


def _freeze_json(value: object) -> object:
    if isinstance(value, Mapping):
        frozen = {key: _freeze_json(item) for key, item in value.items()}
        if any(not isinstance(key, str) for key in frozen):
            raise TypeError("fixture option mappings require string keys")
        return MappingProxyType(frozen)
    if isinstance(value, list | tuple):
        return tuple(_freeze_json(item) for item in value)
    if value is None or isinstance(value, str | bool | int):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return value
    raise TypeError("fixture options must contain JSON-compatible values")


def _stable_json_sort_key(value: JsonValue) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


__all__ = [
    "CASE_SCHEMA_VERSION",
    "REPORT_SCHEMA_VERSION",
    "REQUEST_KINDS",
    "STAGE_NAMES",
    "FixtureRequest",
    "RequestKind",
    "StageName",
    "WorkbenchCaseDocument",
    "WorkbenchReportDocument",
    "report_json",
    "to_json_value",
]
