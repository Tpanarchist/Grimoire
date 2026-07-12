"""Validated JSON boundaries for the Grimoire V0 workbench.

Only data entering or leaving the workbench is represented with Pydantic.  The
semantic kernel owns its own immutable records; this module deliberately knows
nothing about their concrete classes.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence, Set
from dataclasses import fields, is_dataclass
from enum import Enum
from pathlib import Path
from typing import Literal, cast

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator

CASE_SCHEMA_VERSION: Literal["grimoire.workbench.case.v0"] = "grimoire.workbench.case.v0"
REPORT_SCHEMA_VERSION: Literal["grimoire.workbench.report.v0"] = "grimoire.workbench.report.v0"

type ScenarioName = Literal["success", "denied", "refused", "failed", "partial"]
type StageName = Literal[
    "source",
    "parsed",
    "resolved",
    "checked",
    "location_validated",
    "value_evaluated",
    "action_proposed",
    "appraised",
    "action_executed",
    "system_observed",
    "local_replaced",
    "reported",
]

SCENARIO_NAMES: tuple[ScenarioName, ...] = (
    "success",
    "denied",
    "refused",
    "failed",
    "partial",
)
STAGE_NAMES: tuple[StageName, ...] = (
    "source",
    "parsed",
    "resolved",
    "checked",
    "location_validated",
    "value_evaluated",
    "action_proposed",
    "appraised",
    "action_executed",
    "system_observed",
    "local_replaced",
    "reported",
)


class WorkbenchCaseDocument(BaseModel):
    """A strict, versioned request entering the workbench."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    schema_version: Literal["grimoire.workbench.case.v0"]
    source: str = Field(min_length=1)
    scenario: ScenarioName = "success"
    stop_after: StageName | None = None

    @field_validator("source")
    @classmethod
    def source_must_not_contain_nul(cls, value: str) -> str:
        """Reject text that cannot be a portable UTF-8 source document."""

        if "\x00" in value:
            raise ValueError("source must not contain NUL characters")
        return value


class WorkbenchReportDocument(BaseModel):
    """A strict, versioned projection of a completed pipeline run.

    ``artifacts`` carries the complete machine-readable pipeline report.  The
    remaining fields are stable, high-value indexes that consumers can inspect
    without knowing the kernel's current record layout.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    schema_version: Literal["grimoire.workbench.report.v0"]
    source: str = Field(min_length=1)
    scenario: ScenarioName
    stop_after: StageName | None
    completed_stages: tuple[StageName, ...]
    outcome: JsonValue | None = None
    local_changes: tuple[JsonValue, ...] = ()
    system_changes: tuple[JsonValue, ...] = ()
    cost_dependencies: tuple[JsonValue, ...] = ()
    artifacts: dict[str, JsonValue]


def to_json_value(value: object) -> JsonValue:
    """Convert a trusted record tree into deterministic JSON-compatible data.

    Conversion is explicit and intentionally refuses arbitrary Python objects.
    Kernel reports should be dataclasses, enums, mappings, or immutable
    collections.  Refusing unknown objects keeps a host implementation detail
    from silently becoming part of the serialized interface.
    """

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
        return {
            field.name: to_json_value(getattr(value, field.name))
            for field in fields(value)
            if field.metadata.get("serialize", True)
        }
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


def _stable_json_sort_key(value: JsonValue) -> str:
    """Return a deterministic, dependency-free ordering key for set members."""

    if isinstance(value, dict):
        pairs = ((key, _stable_json_sort_key(item)) for key, item in sorted(value.items()))
        return repr(tuple(pairs))
    if isinstance(value, list):
        return repr(tuple(_stable_json_sort_key(item) for item in value))
    return repr(value)


__all__ = [
    "CASE_SCHEMA_VERSION",
    "REPORT_SCHEMA_VERSION",
    "SCENARIO_NAMES",
    "STAGE_NAMES",
    "ScenarioName",
    "StageName",
    "WorkbenchCaseDocument",
    "WorkbenchReportDocument",
    "report_json",
    "to_json_value",
]
