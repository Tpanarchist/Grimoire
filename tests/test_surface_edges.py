from __future__ import annotations

import runpy
from dataclasses import dataclass, field
from enum import Enum
from io import StringIO
from pathlib import Path
from types import SimpleNamespace

import prompt_toolkit
import prompt_toolkit.history
import pytest
from pydantic import BaseModel, ConfigDict, ValidationError
from rich.console import Console

import grimoire.cli as cli_module
import grimoire.workbench as workbench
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
from grimoire.workbench import (
    WorkbenchError,
    WorkbenchSession,
    adapt_pipeline_report,
    default_pipeline_runner,
    default_world_loader,
    load_case_document,
    load_source_text,
    normalize_scenario,
    normalize_stage,
    process_interactive_line,
    render_report,
    render_state,
    run_interactive,
)


class ExampleModel(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str


class ExampleEnum(Enum):
    NAME = "name"


class SequenceEnum(Enum):
    PAIR = ("second", "first")


class PipelineStage(Enum):
    SOURCE = "source"
    PARSED = "parsed"


@dataclass(frozen=True, slots=True)
class JsonRecord:
    visible: str
    hidden: str = field(metadata={"serialize": False})


@dataclass(frozen=True, slots=True)
class HashableJsonRecord:
    value: str


@dataclass(frozen=True, slots=True)
class StageWithKind:
    kind: object


@dataclass(frozen=True, slots=True)
class StageWithName:
    name: str


@dataclass(slots=True)
class SurfaceServices:
    calls: list[tuple[str, object, StageName | None]] = field(default_factory=list)
    loads: list[ScenarioName] = field(default_factory=list)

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
        return {
            "completed_stages": ("source", "reported"),
            "result": {"source": source},
            "local_changes": (),
            "system_changes": (),
            "world_after": {"scenario": "after", "revision": 1},
        }


@dataclass(slots=True)
class ScriptedPrompt:
    events: list[str | BaseException]

    def __call__(self, message: str) -> str:
        del message
        event = self.events.pop(0)
        if isinstance(event, BaseException):
            raise event
        return event


def make_console() -> tuple[Console, StringIO]:
    stream = StringIO()
    console = Console(file=stream, color_system=None, force_terminal=False, width=120)
    return console, stream


def make_case(
    *, source: str = "root.branch.call()", stop_after: StageName | None = None
) -> WorkbenchCaseDocument:
    return WorkbenchCaseDocument(
        schema_version=CASE_SCHEMA_VERSION,
        source=source,
        scenario="success",
        stop_after=stop_after,
    )


def make_report_document() -> WorkbenchReportDocument:
    artifacts: dict[str, object] = {
        "parsed": {"node": "application"},
        "resolved": {"path": ["root", "branch", "call"]},
        "checked": {"valid": True},
        "appraised": {"judgment": "admitted"},
        "action_executed": {"outcome": "succeeded"},
        "reported": {"value": True},
        "custom": {"detail": "fixture"},
    }
    return WorkbenchReportDocument(
        schema_version=REPORT_SCHEMA_VERSION,
        source="root.branch.call()",
        scenario="success",
        stop_after=None,
        completed_stages=(),
        outcome={"kind": "value"},
        local_changes=({"path": "root"},),
        system_changes=({"delivery": "one"},),
        cost_dependencies=("entry count",),
        artifacts=artifacts,  # type: ignore[arg-type]
    )


def test_boundary_projects_every_supported_json_shape() -> None:
    record = JsonRecord(visible="shown", hidden="secret")
    set_value: set[object] = {
        HashableJsonRecord("record"),
        SequenceEnum.PAIR,
    }

    assert to_json_value(None) is None
    assert to_json_value("text") == "text"
    assert to_json_value(True) is True
    assert to_json_value(3) == 3
    assert to_json_value(2.5) == 2.5
    assert to_json_value(ExampleEnum.NAME) == "name"
    assert to_json_value(Path("somewhere") / "source.grim") == str(
        Path("somewhere") / "source.grim"
    )
    assert to_json_value(ExampleModel(name="model")) == {"name": "model"}
    assert to_json_value(record) == {"visible": "shown"}
    assert to_json_value({"nested": (1, 2)}) == {"nested": [1, 2]}
    assert to_json_value(set_value) == [
        ["second", "first"],
        {"value": "record"},
    ]


@pytest.mark.parametrize("value", [float("inf"), float("-inf"), float("nan")])
def test_boundary_rejects_non_finite_floats(value: float) -> None:
    with pytest.raises(TypeError, match="non-finite"):
        to_json_value(value)


def test_boundary_rejects_invalid_mapping_and_host_values() -> None:
    with pytest.raises(TypeError, match="string keys"):
        to_json_value({1: "value"})
    with pytest.raises(TypeError, match="cannot serialize bytes"):
        to_json_value(b"bytes")


def test_case_rejects_nul_and_report_json_supports_compact_output() -> None:
    with pytest.raises(ValidationError, match="NUL"):
        WorkbenchCaseDocument(
            schema_version=CASE_SCHEMA_VERSION,
            source="bad\x00source",
        )

    compact = report_json(make_report_document(), indent=None)
    assert "\n" not in compact


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (" StageKind.CHECKED ", "checked"),
        ("value-evaluated", "value_evaluated"),
        ("parse", "parsed"),
        ("resolve", "resolved"),
        ("location", "location_validated"),
        ("evaluate", "value_evaluated"),
        ("proposal", "action_proposed"),
        ("appraise", "appraised"),
        ("execute", "action_executed"),
        ("observe", "system_observed"),
        ("commit", "local_replaced"),
        ("report", "reported"),
        ("all", None),
    ],
)
def test_normalize_stage_aliases(raw: str, expected: StageName | None) -> None:
    assert normalize_stage(raw) == expected


def test_normalizers_report_invalid_values() -> None:
    assert normalize_scenario(" PARTIAL ") == "partial"
    with pytest.raises(WorkbenchError, match="unknown scenario"):
        normalize_scenario("impossible")
    with pytest.raises(WorkbenchError, match="unknown stage"):
        normalize_stage("impossible")


def test_default_services_are_late_bound(monkeypatch: pytest.MonkeyPatch) -> None:
    runner_calls: list[tuple[str, object, object]] = []
    loader_calls: list[str] = []

    def run(source: str, world: object, stop_after: object) -> object:
        runner_calls.append((source, world, stop_after))
        return "report"

    def load_world(*, scenario: str) -> object:
        loader_calls.append(scenario)
        return "world"

    modules = {
        "grimoire.pipeline": SimpleNamespace(run_pipeline=run),
        "grimoire.fixtures": SimpleNamespace(load_canonical_world=load_world),
    }
    monkeypatch.setattr(workbench, "import_module", modules.__getitem__)

    assert default_pipeline_runner("source", "before", "checked") == "report"
    assert default_world_loader(scenario="partial") == "world"
    assert runner_calls == [("source", "before", "checked")]
    assert loader_calls == ["partial"]


@pytest.mark.parametrize(
    ("module_name", "attribute", "call"),
    [
        (
            "grimoire.pipeline",
            "run_pipeline",
            lambda: default_pipeline_runner("source", "world"),
        ),
        (
            "grimoire.fixtures",
            "load_canonical_world",
            lambda: default_world_loader(scenario="success"),
        ),
    ],
)
def test_default_services_explain_missing_entry_points(
    monkeypatch: pytest.MonkeyPatch,
    module_name: str,
    attribute: str,
    call: object,
) -> None:
    module = SimpleNamespace(**{attribute: None})
    monkeypatch.setattr(
        workbench,
        "import_module",
        lambda requested: module if requested == module_name else SimpleNamespace(),
    )
    assert callable(call)
    with pytest.raises(WorkbenchError, match="is not available"):
        call()


def test_file_loaders_explain_extension_and_read_failures(tmp_path: Path) -> None:
    with pytest.raises(WorkbenchError, match=r"\.grim extension"):
        load_source_text(tmp_path / "source.txt")
    with pytest.raises(WorkbenchError, match="could not read source file"):
        load_source_text(tmp_path / "missing.grim")
    with pytest.raises(WorkbenchError, match="could not read case file"):
        load_case_document(tmp_path / "missing.json")


def test_report_adapter_accepts_flat_scalar_and_artifact_list_shapes() -> None:
    report: dict[str, object] = {
        "artifacts": [
            "skip",
            {"other": True},
            {"stage": 3},
            {"stage": "parsed", "syntax": "application"},
        ],
        "stages": {"source": {}, "parse": {}, "reported": {}},
        "expression_result": False,
        "local_changes": {"binding": "created"},
        "system_changes": None,
        "cost_explanation": {"dependencies": "entry count"},
    }

    document = adapt_pipeline_report(make_case(), report)

    assert document.completed_stages == ("source", "parsed", "reported")
    assert document.outcome is False
    assert document.local_changes == ({"binding": "created"},)
    assert document.system_changes == ()
    assert document.cost_dependencies == ("entry count",)
    assert document.artifacts["parsed"] == {
        "stage": "parsed",
        "syntax": "application",
    }


def test_report_adapter_handles_non_mapping_and_artifact_inference() -> None:
    non_mapping = adapt_pipeline_report(make_case(), ("value", 1))
    assert non_mapping.completed_stages == ()
    assert non_mapping.outcome is None
    assert non_mapping.artifacts == {"pipeline_report": ["value", 1]}

    inferred = adapt_pipeline_report(
        make_case(),
        {
            "source": {"text": "root.branch.call()"},
            "reported": {"value": 1},
            "noise": True,
            "judgment": "admitted",
            "cost_dependencies": ["work"],
        },
    )
    assert inferred.completed_stages == ("source", "reported")
    assert inferred.outcome == "admitted"
    assert inferred.cost_dependencies == ("work",)


def test_report_adapter_helper_shapes_and_failures() -> None:
    stages = workbench._completed_stages(
        {
            "completed_stages": (
                PipelineStage.SOURCE,
                StageWithKind(PipelineStage.PARSED),
                StageWithName("checked"),
                "all",
                "source",
            )
        },
        {},
    )
    assert stages == ("source", "parsed", "checked")
    assert workbench._completed_stages({"stages": "source"}, {}) == ("source",)

    with pytest.raises(WorkbenchError, match="cannot identify"):
        workbench._completed_stages({"stages": object()}, {})

    assert workbench._first_json_member({}, ("result",)) is None
    assert workbench._json_members({}, "changes") == ()
    assert workbench._json_members({"changes": None}, "changes") == ()
    assert workbench._json_members({"changes": "one"}, "changes") == ("one",)
    assert workbench._json_members({"changes": ["one", "two"]}, "changes") == (
        "one",
        "two",
    )
    assert workbench._cost_dependencies({}) == ()
    assert workbench._cost_dependencies({"cost": {}}) == ()
    assert workbench._cost_dependencies({"cost_explanation": {"dependencies": ["one"]}}) == ("one",)


@pytest.mark.parametrize(
    "focus",
    [
        "summary",
        "changes",
        "all",
        "outcome",
        "custom",
        "syntax",
        "resolution",
        "resolutions",
        "typed-resolution",
        "typed_resolutions",
        "provenance",
        "contract",
        "contracts",
        "judgment",
        "judgments",
        "execution",
        "executions",
        "outcomes",
        "result",
        "results",
        "cost",
        "cost_evidence",
    ],
)
def test_render_report_supports_views_and_aliases(focus: str) -> None:
    console, stream = make_console()
    render_report(make_report_document(), console=console, focus=focus)
    assert "Grimoire report:" in stream.getvalue()
    assert "Completed stages: none" in stream.getvalue()


def test_render_report_explains_unknown_view() -> None:
    console, _ = make_console()
    with pytest.raises(WorkbenchError, match="available views"):
        render_report(make_report_document(), console=console, focus="missing")


def test_render_state_uses_json_and_repr_fallback() -> None:
    console, stream = make_console()
    render_state({"revision": 1}, console=console)
    render_state(object(), console=console)
    rendered = stream.getvalue()
    assert '"revision": 1' in rendered
    assert "object at" in rendered


def test_execute_with_explicit_world_preserves_it_without_reported_world() -> None:
    before = {"revision": 10}

    def run(
        source: str,
        world: object,
        stop_after: StageName | None = None,
    ) -> object:
        del source, stop_after
        assert world is before
        return {"stages": ["source", "reported"], "result": 7}

    def forbidden_loader(*, scenario: ScenarioName) -> object:
        raise AssertionError(scenario)

    execution = workbench.execute_source(
        "root.branch.call()",
        runner=run,
        world_loader=forbidden_loader,
        world=before,
    )
    assert execution.world_before is before
    assert execution.world_after is before


def test_session_load_show_state_and_export_errors(tmp_path: Path) -> None:
    services = SurfaceServices()
    console, stream = make_console()
    session = WorkbenchSession(
        runner=services.run,
        world_loader=services.load_world,
        console=console,
    )

    with pytest.raises(WorkbenchError, match="no pipeline report to show"):
        session.show()
    with pytest.raises(WorkbenchError, match="no pipeline report to export"):
        session.export(tmp_path / "before.json")

    source_path = tmp_path / "loaded.grim"
    source_path.write_text("root.branch.call()", encoding="utf-8")
    session.load(source_path)
    session.show("summary")
    session.show_state()
    with pytest.raises(WorkbenchError, match="could not export"):
        session.export(tmp_path)
    assert "Grimoire report: summary" in stream.getvalue()
    assert "Grimoire state" in stream.getvalue()


def test_all_successful_interactive_commands(tmp_path: Path) -> None:
    services = SurfaceServices()
    console, stream = make_console()
    session = WorkbenchSession(
        runner=services.run,
        world_loader=services.load_world,
        console=console,
    )
    source_path = tmp_path / "quoted source.grim"
    source_path.write_text("root.branch.call()", encoding="utf-8")

    assert process_interactive_line("   ", session=session)
    assert process_interactive_line(":through all", session=session)
    assert process_interactive_line(f":load '{source_path}'", session=session)
    assert process_interactive_line(":show", session=session)
    assert process_interactive_line(":state", session=session)
    assert process_interactive_line(":reset", session=session)
    assert session.last_execution is None
    assert "pipeline will run through all" in stream.getvalue()
    assert "world reset" in stream.getvalue()
    assert workbench._path_argument("load", "plain.grim") == Path("plain.grim")


@pytest.mark.parametrize(
    ("command", "message"),
    [
        (":load", "requires an argument"),
        (":scenario", "requires an argument"),
        (":through", "requires an argument"),
        (":export", "requires an argument"),
        (":quit extra", "does not accept an argument"),
        (":state extra", "does not accept an argument"),
        (":reset extra", "does not accept an argument"),
        (":scenario unknown", "unknown scenario"),
        (":through unknown", "unknown stage"),
        (":unknown", "unknown command"),
        (":", "unknown command"),
    ],
)
def test_interactive_command_errors(command: str, message: str) -> None:
    services = SurfaceServices()
    console, _ = make_console()
    session = WorkbenchSession(
        runner=services.run,
        world_loader=services.load_world,
        console=console,
    )
    with pytest.raises(WorkbenchError, match=message):
        process_interactive_line(command, session=session)


@pytest.mark.parametrize(
    ("events", "expected"),
    [
        ([":quit"], "Grimoire V0 workbench"),
        ([EOFError()], "Grimoire V0 workbench"),
        ([KeyboardInterrupt(), ":quit"], "input cancelled"),
        ([":unknown", ":quit"], "unknown command"),
        ([":state", ":quit"], "Grimoire state"),
    ],
)
def test_interactive_loop_exit_cancel_and_recovery(
    events: list[str | BaseException], expected: str
) -> None:
    services = SurfaceServices()
    console, stream = make_console()
    assert (
        run_interactive(
            runner=services.run,
            world_loader=services.load_world,
            console=console,
            prompt=ScriptedPrompt(events.copy()),
        )
        == 0
    )
    assert expected in stream.getvalue()


def test_interactive_loop_recovers_from_source_error() -> None:
    def fail(
        source: str,
        world: object,
        stop_after: StageName | None = None,
    ) -> object:
        del source, world, stop_after
        raise ValueError("bad source")

    def load_world(*, scenario: ScenarioName) -> object:
        return {"scenario": scenario}

    console, stream = make_console()
    result = run_interactive(
        runner=fail,
        world_loader=load_world,
        console=console,
        prompt=ScriptedPrompt(["root.branch.call()", ":quit"]),
    )
    assert result == 0
    assert "Error: bad source" in stream.getvalue()


def test_interactive_default_console_and_prompt_factory(monkeypatch: pytest.MonkeyPatch) -> None:
    services = SurfaceServices()
    scripted = ScriptedPrompt([EOFError()])
    monkeypatch.setattr(workbench, "_prompt_toolkit_prompt", lambda: scripted)
    assert run_interactive(runner=services.run, world_loader=services.load_world) == 0


def test_prompt_toolkit_prompt_factory_returns_callable(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeHistory:
        pass

    class FakePromptSession:
        def __init__(self, *, history: object) -> None:
            self.history = history

        def prompt(self, message: str) -> str:
            return message

    monkeypatch.setattr(prompt_toolkit, "PromptSession", FakePromptSession)
    monkeypatch.setattr(prompt_toolkit.history, "InMemoryHistory", FakeHistory)
    real_prompt = workbench._prompt_toolkit_prompt()
    assert callable(real_prompt)
    assert real_prompt("ready") == "ready"


def test_cli_parser_rejects_conflicting_routes(tmp_path: Path) -> None:
    source_path = tmp_path / "source.grim"
    case_path = tmp_path / "case.json"
    with pytest.raises(SystemExit) as conflict:
        cli_module.main([str(source_path), "--case", str(case_path)])
    assert conflict.value.code == 2

    with pytest.raises(SystemExit) as scenario_override:
        cli_module.main(["--case", str(case_path), "--scenario", "success"])
    assert scenario_override.value.code == 2

    with pytest.raises(SystemExit) as stage_override:
        cli_module.main(["--case", str(case_path), "--through", "checked"])
    assert stage_override.value.code == 2


def test_cli_case_and_interactive_routes(tmp_path: Path) -> None:
    services = SurfaceServices()
    case_path = tmp_path / "case.json"
    case_path.write_text(
        WorkbenchCaseDocument(
            schema_version=CASE_SCHEMA_VERSION,
            source="root.branch.call()",
            scenario="denied",
            stop_after="checked",
        ).model_dump_json(),
        encoding="utf-8",
    )
    console, stream = make_console()
    assert (
        cli_module.main(
            ["--case", str(case_path)],
            runner=services.run,
            world_loader=services.load_world,
            console=console,
        )
        == 0
    )
    assert services.loads == ["denied"]
    assert "Grimoire report: summary" in stream.getvalue()

    assert (
        cli_module.main(
            ["--scenario", "partial", "--through", "all"],
            runner=services.run,
            world_loader=services.load_world,
            console=console,
            prompt=ScriptedPrompt([":quit"]),
        )
        == 0
    )
    assert services.loads[-1] == "partial"


def test_cli_catches_normalization_and_execution_errors(tmp_path: Path) -> None:
    services = SurfaceServices()
    console, stream = make_console()
    assert (
        cli_module.main(
            ["--scenario", "unknown"],
            runner=services.run,
            world_loader=services.load_world,
            console=console,
        )
        == 1
    )

    source_path = tmp_path / "source.grim"
    source_path.write_text("root.branch.call()", encoding="utf-8")

    def fail(
        source: str,
        world: object,
        stop_after: StageName | None = None,
    ) -> object:
        del source, world, stop_after
        raise RuntimeError("pipeline unavailable")

    assert (
        cli_module.main(
            [str(source_path)],
            runner=fail,
            world_loader=services.load_world,
            console=console,
        )
        == 1
    )
    assert "unknown scenario" in stream.getvalue()
    assert "pipeline unavailable" in stream.getvalue()


def test_cli_constructs_default_console(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    services = SurfaceServices()
    source_path = tmp_path / "source.grim"
    source_path.write_text("root.branch.call()", encoding="utf-8")
    assert (
        cli_module.main(
            [str(source_path), "--scenario", "failed"],
            runner=services.run,
            world_loader=services.load_world,
        )
        == 0
    )
    captured = capsys.readouterr()
    assert "Grimoire report: summary" in captured.out


def test_python_module_entry_point_delegates_to_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_main() -> int:
        return 9

    monkeypatch.setattr(cli_module, "main", fake_main)
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_module("grimoire.__main__", run_name="__main__")
    assert exit_info.value.code == 9
