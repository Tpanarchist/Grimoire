from __future__ import annotations

import io
import json
import re
import runpy
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

import pytest
from pydantic import ValidationError
from rich.console import Console

import grimoire.cli as cli_module
import grimoire.workbench as workbench
from grimoire.boundary import (
    CASE_SCHEMA_VERSION,
    REPORT_SCHEMA_VERSION,
    FixtureRequest,
    WorkbenchCaseDocument,
    WorkbenchReportDocument,
)
from grimoire.workbench import (
    WorkbenchError,
    WorkbenchSession,
    normalize_stage,
    process_interactive_line,
    render_error,
    render_notice,
    render_report,
    render_state,
    run_interactive,
)


@dataclass(frozen=True, slots=True)
class Evidence:
    value: str


@dataclass(frozen=True, slots=True)
class ResolutionAnchor:
    name: str


@dataclass(frozen=True, slots=True)
class StageRequiresPerformance:
    requested_stage: str


class Step(Enum):
    SOURCE = "source"


@dataclass(frozen=True, slots=True)
class StageRecord:
    stage: str


@dataclass(frozen=True, slots=True)
class KindRecord:
    kind: str


@dataclass(frozen=True, slots=True)
class NameRecord:
    name: str


@dataclass(frozen=True, slots=True)
class SurfaceReport:
    completed_stages: tuple[object, ...]
    world_after: object
    preparation_fingerprint: object | None = None
    outcome: object | None = None
    local_changes: tuple[object, ...] = ()
    system_changes: tuple[object, ...] = ()
    artifacts: tuple[object, ...] = ()


@dataclass(slots=True)
class SurfaceServices:
    calls: list[tuple[object, ...]] = field(default_factory=list)
    generation: int = 0
    reverse_fingerprint: bool = False

    def inspect_working(self, source: str, world: object, through: str | None = None) -> object:
        self.calls.append(("inspect", source, world, through))
        return SurfaceReport(
            completed_stages=(Step.SOURCE, KindRecord(through or "reported")),
            world_after={"should": "not-commit"},
            outcome="safe",
            artifacts=(ResolutionAnchor(name="root"),),
        )

    def prepare_working(
        self,
        source: str,
        world: object,
        requirements: tuple[str, ...] = (),
    ) -> object:
        self.calls.append(("prepare", source, world, requirements))
        pairs = (
            (
                ("generation", self.generation),
                ("requirements", requirements),
                ("source", source),
            )
            if not self.reverse_fingerprint
            else (
                ("source", source),
                ("requirements", requirements),
                ("generation", self.generation),
            )
        )
        self.reverse_fingerprint = not self.reverse_fingerprint
        return SurfaceReport(
            completed_stages=(Step.SOURCE, NameRecord("appraised")),
            world_after={"should": "not-commit"},
            preparation_fingerprint=dict(pairs),
            outcome="prepared",
        )

    def perform_working(
        self, source: str, world: object, requirements: tuple[str, ...] = ()
    ) -> object:
        self.calls.append(("perform", source, world, requirements))
        revision = int(world.get("revision", 0)) + 1 if isinstance(world, dict) else 1
        return SurfaceReport(
            completed_stages=(Step.SOURCE, StageRecord("reported")),
            world_after={"revision": revision},
            preparation_fingerprint={"generation": self.generation, "source": source},
            outcome="performed",
            local_changes=("bound",),
        )


@dataclass(slots=True)
class SurfaceRegistry:
    default_fixture: str = "sample"
    loads: list[FixtureRequest] = field(default_factory=list)

    def load(self, request: FixtureRequest) -> object:
        self.loads.append(request)
        return {"revision": 0, "fixture": request.fixture, "options": dict(request.fixture_options)}


@dataclass(slots=True)
class ScriptedPrompt:
    events: list[str | BaseException]

    def __call__(self, message: str) -> str:
        assert message == "grimoire> "
        event = self.events.pop(0)
        if isinstance(event, BaseException):
            raise event
        return event


def make_console() -> tuple[Console, io.StringIO]:
    stream = io.StringIO()
    return Console(file=stream, force_terminal=False, width=120), stream


def make_document() -> WorkbenchReportDocument:
    return WorkbenchReportDocument(
        schema_version=REPORT_SCHEMA_VERSION,
        source="root.branch.call()",
        fixture="sample",
        fixture_options={},
        request="prepare",
        through=None,
        planning_requirements=(),
        completed_stages=("source", "appraised"),
        preparation_fingerprint={"revision": 0},
        outcome={"$record": "ValueDerivation", "value": 1},
        local_changes=({"path": "root"},),
        system_changes=({"change": "one"},),
        conformance_judgments=("valid",),
        resource_accounting=("bounded",),
        artifacts={
            "resolved": {
                "$record": "ResolutionAnchor",
                "name": "root",
                "nested": {"$record": "ResolvedInput", "value": 1},
            },
            "custom": {"value": True},
        },
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (" StageKind.CHECKED ", "checked"),
        ("value-evaluated", "value_evaluated"),
        ("parse", "parsed"),
        ("resolve", "resolved"),
        ("plan", "realization_planned"),
        ("location", "location_validated"),
        ("prepare-replacement", "replacement_prepared"),
        ("estimate", "resource_estimated"),
        ("evaluate", "value_evaluated"),
        ("proposal", "action_proposed"),
        ("appraise", "appraised"),
        ("execute", "action_executed"),
        ("observe", "system_observed"),
        ("conformance", "conformance_checked"),
        ("commitment", "local_commitment_decided"),
        ("trust", "world_trust_updated"),
        ("commit", "local_replaced"),
        ("report", "reported"),
        ("all", None),
    ],
)
def test_stage_normalization(raw: str, expected: str | None) -> None:
    assert normalize_stage(raw) == expected


def test_stage_normalization_explains_invalid_name() -> None:
    with pytest.raises(WorkbenchError, match="unknown stage"):
        normalize_stage("impossible")


@pytest.mark.parametrize(
    "focus",
    [
        "summary",
        "provenance",
        "changes",
        "all",
        "outcome",
        "custom",
        "syntax",
        "resolution",
        "resolutions",
        "contract",
        "contracts",
        "judgment",
        "judgments",
        "execution",
        "executions",
        "outcomes",
        "result",
        "results",
        "resources",
    ],
)
def test_render_report_views_are_textually_labeled(focus: str) -> None:
    document = make_document()
    if focus in {
        "syntax",
        "contract",
        "contracts",
        "judgment",
        "judgments",
        "execution",
        "executions",
    }:
        target = {
            "syntax": "parsed",
            "contract": "checked",
            "contracts": "checked",
            "judgment": "appraised",
            "judgments": "appraised",
            "execution": "action_executed",
            "executions": "action_executed",
        }[focus]
        document = document.model_copy(update={"artifacts": {**document.artifacts, target: {}}})
    console, stream = make_console()
    render_report(document, console=console, focus=focus)
    assert "Grimoire report:" in stream.getvalue()
    assert "Completed stages:" in stream.getvalue()


def test_provenance_view_includes_tagged_evidence() -> None:
    console, stream = make_console()
    render_report(make_document(), console=console, focus="provenance")
    rendered = stream.getvalue()
    assert "ResolutionAnchor" in rendered
    assert "ResolvedInput" in rendered


def test_render_report_explains_unknown_view() -> None:
    console, _ = make_console()
    with pytest.raises(WorkbenchError, match="available views"):
        render_report(make_document(), console=console, focus="missing")


def test_render_state_notice_and_error_support_json_and_fallback() -> None:
    console, stream = make_console()
    render_state({"revision": 1}, console=console)
    render_state(object(), console=console)
    render_notice("ready", console=console)
    render_error("bad", console=console)
    output = stream.getvalue()
    assert '"revision": 1' in output
    assert "object at" in output
    assert "Status: ready" in output
    assert "Error: bad" in output


def test_session_safe_analysis_does_not_adopt_reported_world() -> None:
    services = SurfaceServices()
    registry = SurfaceRegistry()
    session = WorkbenchSession(services=services, registry=registry)
    before = session.world
    session.set_source("root.branch.call()")
    session.open()
    session.inspect()
    assert session.world is before
    assert session.current_source == "root.branch.call()"


def test_effect_stage_through_remains_on_inspection_route() -> None:
    class GuardedServices(SurfaceServices):
        def inspect_working(self, source: str, world: object, through: str | None = None) -> object:
            self.calls.append(("inspect", source, world, through))
            return SurfaceReport(
                completed_stages=("source", "reported"),
                world_after={"should": "not-commit"},
                outcome=StageRequiresPerformance(requested_stage=through or "reported"),
            )

    services = GuardedServices()
    session = WorkbenchSession(services=services, registry=SurfaceRegistry())
    before = session.world
    session.set_source("root.branch.call()")
    session.choose_stage("action_executed")
    execution = session.inspect()
    assert services.calls == [("inspect", "root.branch.call()", before, "action_executed")]
    assert execution.report_document.outcome == {
        "$record": "StageRequiresPerformance",
        "requested_stage": "action_executed",
    }
    assert session.world is before


def test_session_resolves_default_registry_when_not_injected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry = SurfaceRegistry()
    monkeypatch.setattr(workbench, "default_fixture_registry", lambda: registry)
    session = WorkbenchSession(services=SurfaceServices())
    assert session.registry is registry


def test_session_prepare_then_perform_uses_sorted_fingerprint_and_updates_world() -> None:
    services = SurfaceServices()
    registry = SurfaceRegistry()
    session = WorkbenchSession(services=services, registry=registry)
    session.set_source("root.branch.call()")
    prepared = session.prepare(requirements=("bounded",))
    assert prepared.report_document.request == "prepare"
    performed, happened = session.perform_interactively(requirements=("bounded",))
    assert happened
    assert performed.report_document.request == "perform"
    assert session.world == {"revision": 1}
    assert session.preparation_fingerprint is None
    assert services.calls[-1][-1] == ("bounded",)


def test_distinct_requirement_sets_require_a_fresh_two_step_confirmation() -> None:
    services = SurfaceServices()
    session = WorkbenchSession(services=services, registry=SurfaceRegistry())
    session.set_source("root.branch.call()")
    session.prepare(requirements=("first",))

    changed, happened = session.perform_interactively(requirements=("second",))
    assert not happened
    assert changed.report_document.planning_requirements == ("second",)
    performed, happened = session.perform_interactively(requirements=("second",))
    assert happened
    assert performed.report_document.planning_requirements == ("second",)
    assert services.calls[-3][-1] == ("second",)
    assert services.calls[-2][-1] == ("second",)
    assert services.calls[-1][-1] == ("second",)


def test_partial_preparation_through_stage_does_not_create_authorization() -> None:
    services = SurfaceServices()
    session = WorkbenchSession(services=services, registry=SurfaceRegistry())
    session.set_source("root.branch.call()")
    session.choose_stage("checked")
    partial = session.prepare()
    assert isinstance(partial.pipeline_report, SurfaceReport)
    assert partial.pipeline_report.outcome == "safe"
    assert session.preparation_fingerprint is None
    displayed, happened = session.perform_interactively()
    assert not happened
    assert displayed.report_document.request == "prepare"


def test_interactive_perform_first_displays_changed_preparation() -> None:
    services = SurfaceServices()
    session = WorkbenchSession(services=services, registry=SurfaceRegistry())
    session.set_source("root.branch.call()")
    first, happened = session.perform_interactively()
    assert not happened
    assert first.report_document.request == "prepare"
    services.generation += 1
    changed, happened = session.perform_interactively()
    assert not happened
    assert changed.report_document.preparation_fingerprint == {
        "generation": 1,
        "requirements": [],
        "source": "root.branch.call()",
    }
    final, happened = session.perform_interactively()
    assert happened
    assert final.report_document.request == "perform"


def test_session_fixture_configuration_reset_and_stage() -> None:
    services = SurfaceServices()
    registry = SurfaceRegistry()
    session = WorkbenchSession(services=services, registry=registry)
    session.set_source("root.branch.call()")
    session.choose_stage("appraised")
    session.choose_fixture("other")
    assert session.fixture_request == FixtureRequest(fixture="other", fixture_options={})
    session.configure_fixture({"count": 2})
    assert session.fixture_request is not None
    assert dict(session.fixture_request.fixture_options) == {"count": 2}
    assert session.current_source == "root.branch.call()"
    assert session.latest_analysis is None


def test_session_requires_source_and_latest_report(tmp_path: Path) -> None:
    session = WorkbenchSession(services=SurfaceServices(), registry=SurfaceRegistry())
    with pytest.raises(WorkbenchError, match="no current source"):
        session.inspect()
    with pytest.raises(WorkbenchError, match="no workbench report to show"):
        session.show()
    with pytest.raises(WorkbenchError, match="no workbench report to export"):
        session.export(tmp_path / "report.json")
    with pytest.raises(WorkbenchError, match="must not be empty"):
        session.set_source("")


def test_session_load_show_state_and_export(tmp_path: Path) -> None:
    console, stream = make_console()
    session = WorkbenchSession(
        services=SurfaceServices(), registry=SurfaceRegistry(), console=console
    )
    source = tmp_path / "source.grim"
    source.write_text("root.branch.call()", encoding="utf-8")
    session.load(source)
    session.show("summary")
    session.show_state()
    target = tmp_path / "report.json"
    session.export(target)
    assert json.loads(target.read_text(encoding="utf-8"))["schema_version"] == REPORT_SCHEMA_VERSION
    with pytest.raises(WorkbenchError, match="could not export"):
        session.export(tmp_path)
    assert "Grimoire state" in stream.getvalue()


def test_interactive_commands_cover_safe_and_effectful_routes(tmp_path: Path) -> None:
    console, stream = make_console()
    session = WorkbenchSession(
        services=SurfaceServices(), registry=SurfaceRegistry(), console=console
    )
    source = tmp_path / "quoted source.grim"
    source.write_text("root.branch.call()", encoding="utf-8")
    options = tmp_path / "options.json"
    options.write_text('{"enabled":true}', encoding="utf-8")

    assert process_interactive_line("   ", session=session)
    assert process_interactive_line(":through all", session=session)
    assert process_interactive_line(f':load "{source}"', session=session)
    assert process_interactive_line(":fixture other", session=session)
    assert process_interactive_line(':configure {"count":2}', session=session)
    assert process_interactive_line(f":configure @{options}", session=session)
    assert process_interactive_line("root.branch.call()", session=session)
    assert process_interactive_line(":inspect", session=session)
    assert process_interactive_line(":prepare", session=session)
    assert process_interactive_line(":perform", session=session)
    assert process_interactive_line(":show provenance", session=session)
    assert process_interactive_line(":state", session=session)
    report = tmp_path / "out.json"
    assert process_interactive_line(f":export {report}", session=session)
    assert process_interactive_line(":reset", session=session)
    assert not process_interactive_line(":quit", session=session)
    assert "world reset" in stream.getvalue()


def test_first_perform_command_displays_preparation_notice() -> None:
    console, stream = make_console()
    session = WorkbenchSession(
        services=SurfaceServices(), registry=SurfaceRegistry(), console=console
    )
    session.set_source("root.branch.call()")
    assert process_interactive_line(":perform", session=session)
    assert "repeat :perform unchanged" in stream.getvalue()


@pytest.mark.parametrize(
    ("command", "message"),
    [
        (":load", "requires an argument"),
        (":fixture", "requires an argument"),
        (":configure", "requires an argument"),
        (":through", "requires an argument"),
        (":export", "requires an argument"),
        (":quit extra", "does not accept"),
        (":inspect extra", "does not accept"),
        (':prepare "unterminated', "invalid requirement names"),
        (":state extra", "does not accept"),
        (":reset extra", "does not accept"),
        (":through unknown", "unknown stage"),
        (":unknown", "unknown command"),
        (":", "unknown command"),
    ],
)
def test_interactive_command_errors(command: str, message: str) -> None:
    session = WorkbenchSession(services=SurfaceServices(), registry=SurfaceRegistry())
    with pytest.raises(WorkbenchError, match=message):
        process_interactive_line(command, session=session)


def test_interactive_prepare_and_perform_parse_and_validate_requirement_names() -> None:
    session = WorkbenchSession(services=SurfaceServices(), registry=SurfaceRegistry())
    session.set_source("root.branch.call()")

    assert process_interactive_line(':prepare bounded "named guarantee"', session=session)
    assert session.latest_analysis is not None
    assert session.latest_analysis.case.planning_requirements == (
        "bounded",
        "named guarantee",
    )
    assert process_interactive_line(':perform bounded "named guarantee"', session=session)
    with pytest.raises(ValidationError, match="duplicates"):
        process_interactive_line(":prepare same same", session=session)


@pytest.mark.parametrize(
    "argument",
    ["[]", "{bad", "@missing.json"],
)
def test_interactive_configuration_errors(argument: str) -> None:
    session = WorkbenchSession(services=SurfaceServices(), registry=SurfaceRegistry())
    with pytest.raises(WorkbenchError):
        process_interactive_line(f":configure {argument}", session=session)


@pytest.mark.parametrize("argument", ['"unterminated', "one two"])
def test_interactive_path_errors(argument: str) -> None:
    session = WorkbenchSession(services=SurfaceServices(), registry=SurfaceRegistry())
    with pytest.raises(WorkbenchError, match=r"invalid path|exactly one path"):
        process_interactive_line(f":load {argument}", session=session)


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
def test_interactive_loop_recovers_and_exits(
    events: list[str | BaseException], expected: str
) -> None:
    console, stream = make_console()
    assert (
        run_interactive(
            services=SurfaceServices(),
            registry=SurfaceRegistry(),
            console=console,
            prompt=ScriptedPrompt(events.copy()),
        )
        == 0
    )
    assert expected in stream.getvalue()


def test_prompt_factory_and_default_console(monkeypatch: pytest.MonkeyPatch) -> None:
    class History:
        pass

    class Session:
        def __init__(self, *, history: object) -> None:
            assert isinstance(history, History)

        def prompt(self, message: str) -> str:
            return message

    import prompt_toolkit
    import prompt_toolkit.history

    monkeypatch.setattr(prompt_toolkit, "PromptSession", Session)
    monkeypatch.setattr(prompt_toolkit.history, "InMemoryHistory", History)
    prompt = workbench._prompt_toolkit_prompt()
    assert prompt("ready") == "ready"
    monkeypatch.setattr(workbench, "_prompt_toolkit_prompt", lambda: ScriptedPrompt([EOFError()]))
    assert run_interactive(services=SurfaceServices(), registry=SurfaceRegistry()) == 0


def test_private_stage_and_member_helpers() -> None:
    assert workbench._completed_stages(
        {"completed_stages": (StageRecord("source"), KindRecord("parsed"), "source")},
        {},
    ) == ("source", "parsed")
    assert workbench._completed_stages({"stages": "checked"}, {}) == ("checked",)
    assert workbench._completed_stages({}, {"source": {}, "noise": {}}) == ("source",)
    with pytest.raises(WorkbenchError, match="cannot identify"):
        workbench._completed_stages({"stages": object()}, {})
    assert workbench._first_json_member({}, ("result",)) is None
    assert workbench._json_members({}, "changes") == ()
    assert workbench._json_members({"changes": None}, "changes") == ()
    assert workbench._json_members({"changes": ["a", "b"]}, "changes") == ("a", "b")
    assert workbench._first_available_members({"b": [1]}, ("a", "b")) == (1,)


def test_missing_preparation_fingerprint_is_explained() -> None:
    with pytest.raises(WorkbenchError, match="preparation fingerprint"):
        workbench._preparation_identity({})


def test_cli_parser_rejects_conflicting_and_invalid_routes(tmp_path: Path) -> None:
    source = tmp_path / "source.grim"
    case = tmp_path / "case.json"
    with pytest.raises(SystemExit):
        cli_module.main([str(source), "other.grim"])
    with pytest.raises(SystemExit):
        cli_module.main(["inspect"])
    with pytest.raises(SystemExit):
        cli_module.main(["open", str(source)])
    with pytest.raises(SystemExit):
        cli_module.main([str(source), "--case", str(case)])
    with pytest.raises(SystemExit):
        cli_module.main(["--case", str(case), "--fixture", "x"])
    with pytest.raises(SystemExit):
        cli_module.main(["perform", str(source), "--through", "checked"])
    with pytest.raises(SystemExit):
        cli_module.main(["inspect", str(source), "--planning-requirement", "x"])


@pytest.mark.parametrize(
    ("arguments", "expected_call"),
    [
        (["source.grim"], "inspect"),
        (["inspect", "source.grim"], "inspect"),
        (["prepare", "source.grim"], "prepare"),
        (["prepare", "source.grim", "--planning-requirement", "bounded"], "prepare"),
        (["perform", "source.grim", "--planning-requirement", "bounded"], "perform"),
    ],
)
def test_cli_source_routes(tmp_path: Path, arguments: list[str], expected_call: str) -> None:
    source = tmp_path / "source.grim"
    source.write_text("root.branch.call()", encoding="utf-8")
    arguments[0 if len(arguments) == 1 else 1] = str(source)
    services = SurfaceServices()
    console, stream = make_console()
    assert (
        cli_module.main(
            arguments,
            services=services,
            registry=SurfaceRegistry(),
            console=console,
        )
        == 0
    )
    assert services.calls[0][0] == expected_call
    if "--planning-requirement" in arguments:
        assert services.calls[0][-1] == ("bounded",)
    assert "Grimoire report" in stream.getvalue()


def test_cli_case_fixture_options_and_interactive_routes(tmp_path: Path) -> None:
    case = WorkbenchCaseDocument(
        schema_version=CASE_SCHEMA_VERSION,
        source="root.branch.call()",
        fixture="other",
        fixture_options={},
        request="inspect",
        through="checked",
        planning_requirements=(),
    )
    case_path = tmp_path / "case.json"
    case_path.write_text(case.model_dump_json(), encoding="utf-8")
    options = tmp_path / "options.json"
    options.write_text('{"enabled":true}', encoding="utf-8")
    registry = SurfaceRegistry()
    services = SurfaceServices()
    console, _ = make_console()
    assert (
        cli_module.main(
            ["--case", str(case_path)], services=services, registry=registry, console=console
        )
        == 0
    )
    assert registry.loads[-1].fixture == "other"
    assert (
        cli_module.main(
            ["--fixture", "configured", "--fixture-options", str(options), "--through", "checked"],
            services=services,
            registry=registry,
            console=console,
            prompt=ScriptedPrompt([":quit"]),
        )
        == 0
    )
    assert registry.loads[-1].fixture == "configured"


def test_cli_reports_boundary_errors(tmp_path: Path) -> None:
    source = tmp_path / "bad.txt"
    source.write_text("source", encoding="utf-8")
    console, stream = make_console()
    assert (
        cli_module.main(
            [str(source)],
            services=SurfaceServices(),
            registry=SurfaceRegistry(),
            console=console,
        )
        == 1
    )
    assert ".grim" in stream.getvalue()


def test_cli_builds_console_and_module_entrypoint(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "source.grim"
    source.write_text("root.branch.call()", encoding="utf-8")
    assert (
        cli_module.main(
            [str(source), "--no-color"], services=SurfaceServices(), registry=SurfaceRegistry()
        )
        == 0
    )
    assert "Grimoire report" in capsys.readouterr().out

    monkeypatch.setattr(cli_module, "main", lambda: 9)
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_module("grimoire.__main__", run_name="__main__")
    assert exit_info.value.code == 9


def test_generic_surface_contains_no_fixture_domain_vocabulary() -> None:
    root = Path(__file__).parents[1] / "src" / "grimoire"
    forbidden = re.compile(
        r"\b(?:messenger|receipt|fault|scenario|canonical)\b",
        flags=re.IGNORECASE,
    )
    for name in ("boundary.py", "workbench.py", "cli.py", "__main__.py"):
        assert forbidden.search((root / name).read_text(encoding="utf-8")) is None
