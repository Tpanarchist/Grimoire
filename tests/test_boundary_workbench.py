from __future__ import annotations

from dataclasses import dataclass
from io import StringIO
from pathlib import Path

import pytest
from pydantic import ValidationError
from rich.console import Console

from grimoire.boundary import (
    CASE_SCHEMA_VERSION,
    REPORT_SCHEMA_VERSION,
    ScenarioName,
    StageName,
    WorkbenchCaseDocument,
    WorkbenchReportDocument,
    report_json,
    to_json_value,
)
from grimoire.cli import main
from grimoire.workbench import (
    WorkbenchSession,
    execute_case_file,
    execute_source,
    execute_source_file,
    process_interactive_line,
)


@dataclass(frozen=True, slots=True)
class FakeCost:
    dependencies: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class FakeReport:
    completed_stages: tuple[str, ...]
    outcome: dict[str, object]
    local_changes: tuple[dict[str, object], ...]
    system_changes: tuple[dict[str, object], ...]
    cost: FakeCost
    world_after: dict[str, object]


@dataclass(slots=True)
class FakeServices:
    calls: list[tuple[str, object, StageName | None]]
    loads: list[ScenarioName]

    def load_world(self, *, scenario: ScenarioName) -> object:
        self.loads.append(scenario)
        return {"scenario": scenario, "revision": 0}

    def run(
        self,
        source: str,
        world: object,
        stop_after: StageName | None = None,
    ) -> object:
        self.calls.append((source, world, stop_after))
        assert isinstance(world, dict)
        return FakeReport(
            completed_stages=("source", "parsed", "reported"),
            outcome={"kind": "value", "text": "true"},
            local_changes=(),
            system_changes=(),
            cost=FakeCost(dependencies=("collection length",)),
            world_after={**world, "revision": 1},
        )


@pytest.fixture
def services() -> FakeServices:
    return FakeServices(calls=[], loads=[])


def test_case_boundary_is_strict_versioned_frozen_and_forbids_extras() -> None:
    case = WorkbenchCaseDocument.model_validate_json(
        """{
            "schema_version": "grimoire.workbench.case.v0",
            "source": "inventory.contains(key)",
            "scenario": "success",
            "stop_after": "checked"
        }"""
    )
    assert case.stop_after == "checked"

    with pytest.raises(ValidationError):
        WorkbenchCaseDocument.model_validate(
            {
                "schema_version": CASE_SCHEMA_VERSION,
                "source": "inventory.contains(key)",
                "scenario": 1,
                "stop_after": "checked",
            }
        )
    with pytest.raises(ValidationError):
        WorkbenchCaseDocument.model_validate(
            {
                "schema_version": "grimoire.workbench.case.v1",
                "source": "inventory.contains(key)",
                "scenario": "success",
                "stop_after": "checked",
            }
        )
    with pytest.raises(ValidationError):
        WorkbenchCaseDocument.model_validate(
            {
                "schema_version": CASE_SCHEMA_VERSION,
                "source": "inventory.contains(key)",
                "scenario": "success",
                "stop_after": "checked",
                "surprise": True,
            }
        )
    with pytest.raises(ValidationError):
        case.__setattr__("source", "changed")


def test_report_boundary_is_strict_and_omits_absent_outcome() -> None:
    report = WorkbenchReportDocument(
        schema_version=REPORT_SCHEMA_VERSION,
        source="inventory.contains(key)",
        scenario="success",
        stop_after="checked",
        completed_stages=("source", "parsed", "checked"),
        artifacts={"checked": {"valid": True}},
    )
    serialized = report_json(report)
    assert '"outcome"' not in serialized
    assert WorkbenchReportDocument.model_validate_json(serialized) == report

    with pytest.raises(ValidationError):
        WorkbenchReportDocument.model_validate(
            {
                **report.model_dump(),
                "completed_stages": ["source"],
            }
        )


def test_json_projection_is_deterministic_and_refuses_arbitrary_host_objects() -> None:
    assert to_json_value({"names": frozenset({"zeta", "alpha"})}) == {"names": ["alpha", "zeta"]}
    with pytest.raises(TypeError, match="string keys"):
        to_json_value({1: "not allowed"})
    with pytest.raises(TypeError, match="cannot serialize object"):
        to_json_value(object())


def test_execute_source_uses_one_loader_and_runner_and_indexes_report(
    services: FakeServices,
) -> None:
    execution = execute_source(
        "inventory.contains(key)",
        scenario="partial",
        stop_after="checked",
        runner=services.run,
        world_loader=services.load_world,
    )

    assert services.loads == ["partial"]
    assert services.calls == [
        ("inventory.contains(key)", {"scenario": "partial", "revision": 0}, "checked")
    ]
    assert execution.world_after == {"scenario": "partial", "revision": 1}
    assert execution.report_document.completed_stages == ("source", "parsed", "reported")
    assert execution.report_document.outcome == {"kind": "value", "text": "true"}
    assert execution.report_document.cost_dependencies == ("collection length",)
    assert "world_after" in execution.report_document.artifacts


def test_source_file_and_case_file_share_the_same_pipeline_route(
    tmp_path: Path,
    services: FakeServices,
) -> None:
    source_path = tmp_path / "example.grim"
    source_path.write_text("inventory.contains(key)", encoding="utf-8")
    case_path = tmp_path / "example.json"
    case_path.write_text(
        """{
            "schema_version": "grimoire.workbench.case.v0",
            "source": "inventory.contains(key)",
            "scenario": "success",
            "stop_after": null
        }""",
        encoding="utf-8",
    )

    from_source = execute_source_file(
        source_path,
        runner=services.run,
        world_loader=services.load_world,
    )
    from_case = execute_case_file(
        case_path,
        runner=services.run,
        world_loader=services.load_world,
    )

    assert from_source.report_document == from_case.report_document
    assert [call[0] for call in services.calls] == [
        "inventory.contains(key)",
        "inventory.contains(key)",
    ]


def test_noninteractive_cli_renders_textual_stage_labels(
    tmp_path: Path,
    services: FakeServices,
) -> None:
    source_path = tmp_path / "example.grim"
    source_path.write_text("inventory.contains(key)", encoding="utf-8")
    stream = StringIO()
    console = Console(file=stream, color_system=None, force_terminal=False, width=100)

    result = main(
        [str(source_path), "--through", "check", "--no-color"],
        runner=services.run,
        world_loader=services.load_world,
        console=console,
    )

    assert result == 0
    rendered = stream.getvalue()
    assert "Grimoire report: summary" in rendered
    assert "Completed stages: source, parsed, reported" in rendered
    assert services.calls[-1][2] == "checked"


def test_noninteractive_cli_reports_wrong_source_extension(
    tmp_path: Path,
    services: FakeServices,
) -> None:
    source_path = tmp_path / "example.txt"
    source_path.write_text("inventory.contains(key)", encoding="utf-8")
    stream = StringIO()
    console = Console(file=stream, color_system=None, force_terminal=False)

    result = main(
        [str(source_path)],
        runner=services.run,
        world_loader=services.load_world,
        console=console,
    )

    assert result == 1
    assert "Error: source file must use the .grim extension" in stream.getvalue()
    assert services.calls == []


def test_session_commands_select_branch_export_and_reset(
    tmp_path: Path,
    services: FakeServices,
) -> None:
    stream = StringIO()
    console = Console(file=stream, color_system=None, force_terminal=False, width=100)
    session = WorkbenchSession(
        runner=services.run,
        world_loader=services.load_world,
        console=console,
    )

    assert process_interactive_line(":through appraise", session=session)
    assert session.stop_after == "appraised"
    assert process_interactive_line("inventory.contains(key)", session=session)
    export_path = tmp_path / "report.json"
    assert process_interactive_line(f':export "{export_path}"', session=session)
    exported = WorkbenchReportDocument.model_validate_json(export_path.read_text(encoding="utf-8"))
    assert exported.stop_after == "appraised"
    assert process_interactive_line(":scenario failed", session=session)
    assert session.scenario == "failed"
    assert session.last_execution is None
    assert not process_interactive_line(":quit", session=session)
