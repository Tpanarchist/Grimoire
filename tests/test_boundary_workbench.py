from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from types import MappingProxyType, SimpleNamespace

import pytest
from pydantic import BaseModel, ConfigDict, ValidationError

import grimoire.workbench as workbench
from grimoire.boundary import (
    CASE_SCHEMA_VERSION,
    REPORT_SCHEMA_VERSION,
    FixtureRequest,
    WorkbenchCaseDocument,
    WorkbenchReportDocument,
    report_json,
    to_json_value,
)
from grimoire.workbench import (
    WorkbenchError,
    adapt_pipeline_report,
    default_fixture_registry,
    default_pipeline_services,
    execute_case,
    execute_case_file,
    execute_source,
    execute_source_file,
    load_case_document,
    load_fixture_options,
    load_source_text,
)


@dataclass(frozen=True, slots=True)
class Tagged:
    visible: str
    hidden: str = field(metadata={"serialize": False})


@dataclass(frozen=True, slots=True)
class FakeReport:
    completed_stages: tuple[str, ...]
    world_after: object
    preparation_fingerprint: object | None = None
    outcome: object | None = None
    local_changes: tuple[object, ...] = ()
    system_changes: tuple[object, ...] = ()
    conformance_judgments: tuple[object, ...] = ()
    resource_estimates: tuple[object, ...] = ()
    resource_observations: tuple[object, ...] = ()
    artifacts: tuple[object, ...] = ()


@dataclass(slots=True)
class FakeServices:
    calls: list[tuple[object, ...]] = field(default_factory=list)

    def inspect_working(self, source: str, world: object, through: str | None = None) -> object:
        self.calls.append(("inspect", source, world, through))
        return FakeReport(
            completed_stages=("source", through or "reported"),
            world_after={"ignored": True},
            outcome="inspected",
        )

    def prepare_working(
        self,
        source: str,
        world: object,
        requirements: tuple[str, ...] = (),
    ) -> object:
        self.calls.append(("prepare", source, world, requirements))
        return FakeReport(
            completed_stages=("source", "appraised"),
            world_after={"ignored": True},
            preparation_fingerprint={
                "source": source,
                "world": world,
                "requirements": requirements,
            },
            outcome="prepared",
        )

    def perform_working(
        self, source: str, world: object, requirements: tuple[str, ...] = ()
    ) -> object:
        self.calls.append(("perform", source, world, requirements))
        return FakeReport(
            completed_stages=("source", "reported"),
            world_after={"revision": 1},
            preparation_fingerprint={"source": source, "world": world},
            outcome="performed",
            local_changes=("local",),
            system_changes=("system",),
        )


@dataclass(slots=True)
class FakeRegistry:
    default_fixture: str = "sample"
    loads: list[FixtureRequest] = field(default_factory=list)

    def load(self, request: FixtureRequest) -> object:
        self.loads.append(request)
        return {"fixture": request.fixture, "options": dict(request.fixture_options)}


class SmallModel(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True)
    name: str


class Label(Enum):
    ITEM = "item"


class ComplexLabel(Enum):
    MAPPING = MappingProxyType({"key": 1})
    SEQUENCE = (2, 1)


def make_case(
    *,
    request: str = "open",
    through: str | None = None,
    requirements: tuple[str, ...] = (),
) -> WorkbenchCaseDocument:
    return WorkbenchCaseDocument.model_validate(
        {
            "schema_version": CASE_SCHEMA_VERSION,
            "source": "root.branch.call()",
            "fixture": "sample",
            "fixture_options": {"mode": "test"},
            "request": request,
            "through": through,
            "planning_requirements": requirements,
        }
    )


def test_boundary_versions_and_strict_case_validation() -> None:
    assert CASE_SCHEMA_VERSION == "grimoire.workbench.case.v1"
    assert REPORT_SCHEMA_VERSION == "grimoire.workbench.report.v1"
    case = make_case()
    assert case.fixture_request().fixture == "sample"
    with pytest.raises(ValidationError, match=r"case\.v1"):
        WorkbenchCaseDocument.model_validate({**case.model_dump(), "schema_version": "old"})
    with pytest.raises(ValidationError, match="Extra inputs"):
        WorkbenchCaseDocument.model_validate({**case.model_dump(), "extra": True})
    with pytest.raises(ValidationError, match="NUL"):
        WorkbenchCaseDocument.model_validate({**case.model_dump(), "source": "bad\x00text"})
    with pytest.raises(ValidationError, match="NUL"):
        WorkbenchCaseDocument.model_validate({**case.model_dump(), "fixture": "bad\x00name"})
    with pytest.raises(ValidationError, match="cannot specify through"):
        make_case(request="perform", through="checked")


def test_case_requirement_validation() -> None:
    with pytest.raises(ValidationError, match="non-empty"):
        make_case(requirements=("",))
    with pytest.raises(ValidationError, match="duplicates"):
        make_case(requirements=("same", "same"))
    assert make_case(request="prepare", requirements=("bounded",)).planning_requirements == (
        "bounded",
    )
    with pytest.raises(ValidationError, match="full preparation"):
        make_case(request="prepare", through="checked", requirements=("bounded",))
    with pytest.raises(ValidationError, match="only valid for prepare or perform"):
        make_case(request="inspect", requirements=("bounded",))


def test_fixture_request_is_deeply_frozen_and_validated() -> None:
    source = {"nested": {"items": [1, 2]}}
    request = FixtureRequest(fixture=" sample ", fixture_options=source)
    source["nested"] = {}
    assert request.fixture == "sample"
    assert isinstance(request.fixture_options, MappingProxyType)
    nested = request.fixture_options["nested"]
    assert isinstance(nested, MappingProxyType)
    assert nested["items"] == (1, 2)
    with pytest.raises(ValueError, match="non-empty"):
        FixtureRequest(fixture=" ", fixture_options={})
    with pytest.raises(TypeError, match="string keys"):
        FixtureRequest(fixture="x", fixture_options={1: "bad"})  # type: ignore[dict-item]
    with pytest.raises(TypeError, match="JSON-compatible"):
        FixtureRequest(fixture="x", fixture_options={"bad": object()})


def test_json_projection_tags_records_and_supports_trusted_shapes(tmp_path: Path) -> None:
    assert to_json_value(Tagged("yes", "no")) == {
        "$record": "Tagged",
        "visible": "yes",
    }
    assert to_json_value(SmallModel(name="model")) == {"name": "model"}
    assert to_json_value(Label.ITEM) == "item"
    assert to_json_value(tmp_path / "file") == str(tmp_path / "file")
    assert to_json_value({"items": (1, True, None)}) == {"items": [1, True, None]}
    assert to_json_value({"z", "a"}) == ["a", "z"]
    assert to_json_value({ComplexLabel.MAPPING, ComplexLabel.SEQUENCE}) == [
        [2, 1],
        {"key": 1},
    ]
    assert to_json_value(1.5) == 1.5
    assert (
        FixtureRequest(fixture="x", fixture_options={"number": 1.5}).fixture_options["number"]
        == 1.5
    )


@pytest.mark.parametrize("value", [float("inf"), float("-inf"), float("nan")])
def test_json_projection_rejects_non_finite_numbers(value: float) -> None:
    with pytest.raises(TypeError, match="non-finite"):
        to_json_value(value)
    with pytest.raises(TypeError, match="JSON-compatible"):
        FixtureRequest(fixture="x", fixture_options={"number": value})


def test_json_projection_rejects_host_shapes() -> None:
    with pytest.raises(TypeError, match="string keys"):
        to_json_value({1: "bad"})
    with pytest.raises(TypeError, match="cannot serialize bytes"):
        to_json_value(b"bytes")


def test_report_document_and_json_omit_absent_fields() -> None:
    document = WorkbenchReportDocument(
        schema_version=REPORT_SCHEMA_VERSION,
        source="root.branch.call()",
        fixture="sample",
        fixture_options={},
        request="inspect",
        through=None,
        planning_requirements=(),
        completed_stages=("source",),
        artifacts={},
    )
    compact = report_json(document, indent=None)
    assert "\n" not in compact
    assert "preparation_fingerprint" not in compact


@pytest.mark.parametrize(
    ("request_kind", "through", "expected_call", "expected_after"),
    [
        ("open", None, "inspect", {"fixture": "sample", "options": {"mode": "test"}}),
        ("inspect", "resolved", "inspect", {"fixture": "sample", "options": {"mode": "test"}}),
        ("prepare", None, "prepare", {"fixture": "sample", "options": {"mode": "test"}}),
        ("prepare", "appraised", "inspect", {"fixture": "sample", "options": {"mode": "test"}}),
        ("perform", None, "perform", {"revision": 1}),
    ],
)
def test_case_dispatches_to_exactly_one_entry_point(
    request_kind: str,
    through: str | None,
    expected_call: str,
    expected_after: object,
) -> None:
    services = FakeServices()
    registry = FakeRegistry()
    requirements = (
        ("bounded",) if request_kind in {"prepare", "perform"} and through is None else ()
    )
    execution = execute_case(
        make_case(request=request_kind, through=through, requirements=requirements),
        services=services,
        registry=registry,
    )
    assert services.calls[0][0] == expected_call
    assert execution.world_after == expected_after
    assert len(registry.loads) == 1
    assert execution.report_document.request == request_kind


def test_open_defaults_to_checked_and_requirements_reach_prepare_and_performance() -> None:
    services = FakeServices()
    registry = FakeRegistry()
    execute_case(make_case(), services=services, registry=registry)
    execute_case(
        make_case(request="prepare", requirements=("preview",)),
        services=services,
        registry=registry,
    )
    execute_case(
        make_case(request="perform", requirements=("bounded",)),
        services=services,
        registry=registry,
    )
    assert services.calls[0][-1] == "checked"
    assert services.calls[1][-1] == ("preview",)
    assert services.calls[2][-1] == ("bounded",)


def test_explicit_world_bypasses_registry() -> None:
    services = FakeServices()
    registry = FakeRegistry()
    before = {"revision": 7}
    execution = execute_case(make_case(), services=services, registry=registry, world=before)
    assert not registry.loads
    assert execution.world_before is before
    assert execution.world_after is before


def test_performance_requires_accounted_world_after() -> None:
    class MissingWorld(FakeServices):
        def perform_working(
            self, source: str, world: object, requirements: tuple[str, ...] = ()
        ) -> object:
            del source, world, requirements
            return {"completed_stages": ["reported"]}

    with pytest.raises(WorkbenchError, match="accounted world_after"):
        execute_case(
            make_case(request="perform"),
            services=MissingWorld(),
            registry=FakeRegistry(),
        )


def test_execute_source_and_source_file_use_generic_fixture_request(tmp_path: Path) -> None:
    services = FakeServices()
    registry = FakeRegistry()
    request = FixtureRequest(fixture="other", fixture_options={"count": 2})
    direct = execute_source(
        "root.branch.call()",
        fixture_request=request,
        request="inspect",
        services=services,
        registry=registry,
    )
    path = tmp_path / "source.grim"
    path.write_text("root.branch.call()", encoding="utf-8")
    from_file = execute_source_file(path, services=services, registry=registry)
    assert direct.case.fixture == "other"
    assert from_file.case.fixture == registry.default_fixture


def test_execute_source_rejects_non_object_projection() -> None:
    request = FixtureRequest(fixture="x", fixture_options={})
    object.__setattr__(request, "fixture_options", ())
    with pytest.raises(WorkbenchError, match="JSON object"):
        execute_source(
            "root.branch.call()",
            fixture_request=request,
            services=FakeServices(),
            registry=FakeRegistry(),
        )


def test_case_and_fixture_option_file_loaders(tmp_path: Path) -> None:
    case_path = tmp_path / "case.json"
    case_path.write_text(make_case().model_dump_json(), encoding="utf-8")
    assert (
        execute_case_file(case_path, services=FakeServices(), registry=FakeRegistry()).case.request
        == "open"
    )
    assert load_case_document(case_path).fixture == "sample"

    options_path = tmp_path / "options.json"
    options_path.write_text('{"enabled": true}', encoding="utf-8")
    assert load_fixture_options(options_path) == {"enabled": True}


def test_file_loaders_report_version_shape_and_io_errors(tmp_path: Path) -> None:
    old = tmp_path / "old.json"
    old.write_text('{"schema_version":"grimoire.workbench.case.v0"}', encoding="utf-8")
    with pytest.raises(WorkbenchError, match="not supported"):
        load_case_document(old)
    invalid = tmp_path / "invalid.json"
    invalid.write_text("{", encoding="utf-8")
    with pytest.raises(WorkbenchError, match="not valid JSON"):
        load_case_document(invalid)
    scalar = tmp_path / "scalar.json"
    scalar.write_text("[]", encoding="utf-8")
    with pytest.raises(WorkbenchError, match="invalid workbench case"):
        load_case_document(scalar)
    with pytest.raises(WorkbenchError, match="could not read case"):
        load_case_document(tmp_path / "missing.json")
    with pytest.raises(WorkbenchError, match=r"\.grim"):
        load_source_text(tmp_path / "source.txt")
    with pytest.raises(WorkbenchError, match="could not read source"):
        load_source_text(tmp_path / "missing.grim")
    with pytest.raises(WorkbenchError, match="could not load fixture options"):
        load_fixture_options(tmp_path / "missing-options.json")
    array = tmp_path / "array.json"
    array.write_text("[]", encoding="utf-8")
    with pytest.raises(WorkbenchError, match="JSON object"):
        load_fixture_options(array)
    non_finite = tmp_path / "non-finite.json"
    non_finite.write_text('{"number": NaN}', encoding="utf-8")
    with pytest.raises(WorkbenchError, match="fixture options are invalid"):
        load_fixture_options(non_finite)


def test_report_adapter_preserves_tags_indexes_and_evidence() -> None:
    report = FakeReport(
        completed_stages=("source", "reported"),
        world_after={},
        preparation_fingerprint=Tagged("fingerprint", "hidden"),
        outcome=Tagged("result", "hidden"),
        local_changes=(Tagged("local", "hidden"),),
        system_changes=("system",),
        conformance_judgments=("valid",),
        resource_estimates=("estimate",),
        resource_observations=("observed",),
        artifacts=({"stage": "resolved", "value": 1},),
    )
    document = adapt_pipeline_report(make_case(request="inspect"), report)
    assert document.preparation_fingerprint == {
        "$record": "Tagged",
        "visible": "fingerprint",
    }
    assert document.outcome == {"$record": "Tagged", "visible": "result"}
    assert document.resource_accounting == ("estimate", "observed")
    assert document.artifacts["$record"] == "FakeReport"


def test_report_adapter_accepts_mapping_and_scalar_shapes() -> None:
    mapping = adapt_pipeline_report(
        make_case(request="inspect"),
        {
            "artifacts": [
                "skip",
                {"stage": 4},
                {"stage": "parsed", "node": "call"},
            ],
            "stages": {"source": {}, "reported": {}},
            "judgment": "allowed",
            "local_changes": "one",
            "system_changes": None,
            "conformance_violations": ["bad"],
            "resource_judgments": "bounded",
            "resource_discrepancies": ["none"],
        },
    )
    assert mapping.completed_stages == ("source", "reported")
    assert mapping.outcome == "allowed"
    assert mapping.local_changes == ("one",)
    assert mapping.system_changes == ()
    assert mapping.conformance_judgments == ("bad",)
    assert mapping.resource_accounting == ("bounded", "none")
    assert mapping.artifacts["parsed"] == {"stage": "parsed", "node": "call"}

    scalar = adapt_pipeline_report(make_case(request="inspect"), ("value", 1))
    assert scalar.artifacts == {"pipeline_report": ["value", 1]}
    assert scalar.completed_stages == ()


def test_default_services_and_registry_are_late_bound(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[object, ...]] = []

    def inspect(source: str, world: object, *, through: str | None = None) -> object:
        calls.append(("inspect", source, world, through))
        return "inspect-report"

    def prepare(source: str, world: object, *, requirements: tuple[str, ...] = ()) -> object:
        calls.append(("prepare", source, world, requirements))
        return "prepare-report"

    def perform(source: str, world: object, *, requirements: tuple[str, ...] = ()) -> object:
        calls.append(("perform", source, world, requirements))
        return "perform-report"

    registry = FakeRegistry()
    modules = {
        "grimoire.pipeline": SimpleNamespace(
            inspect_working=inspect,
            prepare_working=prepare,
            perform_working=perform,
        ),
        "grimoire.fixtures": SimpleNamespace(fixture_registry=lambda: registry),
    }
    monkeypatch.setattr(workbench, "import_module", modules.__getitem__)
    assert default_pipeline_services.inspect_working("s", "w", "checked") == "inspect-report"
    assert default_pipeline_services.prepare_working("s", "w", ("r",)) == "prepare-report"
    assert default_pipeline_services.perform_working("s", "w", ("r",)) == "perform-report"
    assert default_fixture_registry() is registry
    assert len(calls) == 3


@pytest.mark.parametrize(
    ("module", "message"),
    [
        (SimpleNamespace(), "fixture_registry is not available"),
        (
            SimpleNamespace(fixture_registry=lambda: SimpleNamespace(default_fixture="x")),
            "invalid interface",
        ),
    ],
)
def test_default_registry_reports_interface_errors(
    monkeypatch: pytest.MonkeyPatch, module: object, message: str
) -> None:
    monkeypatch.setattr(workbench, "import_module", lambda _: module)
    with pytest.raises(WorkbenchError, match=message):
        default_fixture_registry()


def test_default_pipeline_reports_missing_entry_point(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(workbench, "import_module", lambda _: SimpleNamespace())
    with pytest.raises(WorkbenchError, match="inspect_working is not available"):
        default_pipeline_services.inspect_working("s", "w")
