"""Source-first workbench orchestration and presentation.

Every input route in this module ends at the same ``execute_case`` function.
The pipeline and canonical fixture are late-bound so this presentation layer
does not become a second semantic implementation.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from importlib import import_module
from pathlib import Path
from typing import Protocol, cast

from pydantic import JsonValue
from rich.console import Console
from rich.panel import Panel
from rich.syntax import Syntax
from rich.text import Text

from .boundary import (
    CASE_SCHEMA_VERSION,
    REPORT_SCHEMA_VERSION,
    SCENARIO_NAMES,
    STAGE_NAMES,
    ScenarioName,
    StageName,
    WorkbenchCaseDocument,
    WorkbenchReportDocument,
    report_json,
    to_json_value,
)

_MISSING = object()


class PipelineRunner(Protocol):
    """Callable shape supplied by the semantic pipeline."""

    def __call__(
        self,
        source: str,
        world: object,
        stop_after: StageName | None = None,
    ) -> object: ...


class WorldLoader(Protocol):
    """Callable shape supplied by the canonical fixture package."""

    def __call__(self, *, scenario: ScenarioName) -> object: ...


class Prompt(Protocol):
    """Small prompt surface used to make the interactive loop testable."""

    def __call__(self, message: str) -> str: ...


class WorkbenchError(RuntimeError):
    """A user-facing workbench or integration error."""


@dataclass(frozen=True, slots=True, kw_only=True)
class WorkbenchExecution:
    """One pipeline execution and its stable serialized projection."""

    case: WorkbenchCaseDocument
    world_before: object
    world_after: object
    pipeline_report: object
    report_document: WorkbenchReportDocument


_STAGE_ALIASES: dict[str, StageName | None] = {
    "source": "source",
    "parse": "parsed",
    "parsed": "parsed",
    "resolve": "resolved",
    "resolved": "resolved",
    "check": "checked",
    "checked": "checked",
    "location": "location_validated",
    "location_validated": "location_validated",
    "evaluate": "value_evaluated",
    "evaluated": "value_evaluated",
    "value_evaluated": "value_evaluated",
    "proposal": "action_proposed",
    "proposed": "action_proposed",
    "action_proposed": "action_proposed",
    "appraise": "appraised",
    "appraised": "appraised",
    "execute": "action_executed",
    "executed": "action_executed",
    "action_executed": "action_executed",
    "observe": "system_observed",
    "observed": "system_observed",
    "system_observed": "system_observed",
    "commit": "local_replaced",
    "replace": "local_replaced",
    "replaced": "local_replaced",
    "local_replaced": "local_replaced",
    "report": "reported",
    "reported": "reported",
    "all": None,
}


def normalize_stage(value: str) -> StageName | None:
    """Normalize user-facing stage names and familiar verb aliases."""

    normalized = value.strip().lower().replace("-", "_")
    if normalized.startswith("stagekind."):
        normalized = normalized.removeprefix("stagekind.")
    try:
        return _STAGE_ALIASES[normalized]
    except KeyError as error:
        choices = ", ".join((*STAGE_NAMES, "all"))
        raise WorkbenchError(f"unknown stage {value!r}; expected one of: {choices}") from error


def normalize_scenario(value: str) -> ScenarioName:
    """Validate a Messenger scenario without Pydantic coercion."""

    normalized = value.strip().lower()
    if normalized not in SCENARIO_NAMES:
        choices = ", ".join(SCENARIO_NAMES)
        raise WorkbenchError(f"unknown scenario {value!r}; expected one of: {choices}")
    return normalized


def default_pipeline_runner(
    source: str,
    world: object,
    stop_after: StageName | None = None,
) -> object:
    """Late-bind the kernel entry point to keep imports acyclic."""

    module = import_module("grimoire.pipeline")
    runner = getattr(module, "run_pipeline", None)
    if not callable(runner):
        raise WorkbenchError("grimoire.pipeline.run_pipeline is not available")
    return cast(Callable[[str, object, StageName | None], object], runner)(
        source,
        world,
        stop_after,
    )


def default_world_loader(*, scenario: ScenarioName) -> object:
    """Late-bind canonical fixture construction to keep it out of the kernel."""

    module = import_module("grimoire.fixtures")
    loader = getattr(module, "load_canonical_world", None)
    if not callable(loader):
        raise WorkbenchError("grimoire.fixtures.load_canonical_world is not available")
    return cast(Callable[..., object], loader)(scenario=scenario)


def load_case_document(path: Path) -> WorkbenchCaseDocument:
    """Read one strict, versioned JSON case from disk."""

    try:
        payload = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise WorkbenchError(f"could not read case file {path}: {error}") from error
    return WorkbenchCaseDocument.model_validate_json(payload)


def load_source_text(path: Path) -> str:
    """Read one UTF-8 ``.grim`` source file."""

    if path.suffix.lower() != ".grim":
        raise WorkbenchError(f"source file must use the .grim extension: {path}")
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise WorkbenchError(f"could not read source file {path}: {error}") from error


def execute_case(
    case: WorkbenchCaseDocument,
    *,
    runner: PipelineRunner = default_pipeline_runner,
    world_loader: WorldLoader = default_world_loader,
    world: object = _MISSING,
) -> WorkbenchExecution:
    """Execute a validated case through the single semantic pipeline."""

    world_before = world_loader(scenario=case.scenario) if world is _MISSING else world
    pipeline_report = runner(case.source, world_before, case.stop_after)
    world_after = _world_after(pipeline_report, world_before)
    report_document = adapt_pipeline_report(case, pipeline_report)
    return WorkbenchExecution(
        case=case,
        world_before=world_before,
        world_after=world_after,
        pipeline_report=pipeline_report,
        report_document=report_document,
    )


def execute_source(
    source: str,
    *,
    scenario: ScenarioName = "success",
    stop_after: StageName | None = None,
    runner: PipelineRunner = default_pipeline_runner,
    world_loader: WorldLoader = default_world_loader,
    world: object = _MISSING,
) -> WorkbenchExecution:
    """Validate source-route metadata and execute it through ``execute_case``."""

    case = WorkbenchCaseDocument(
        schema_version=CASE_SCHEMA_VERSION,
        source=source,
        scenario=scenario,
        stop_after=stop_after,
    )
    return execute_case(case, runner=runner, world_loader=world_loader, world=world)


def execute_source_file(
    path: Path,
    *,
    scenario: ScenarioName = "success",
    stop_after: StageName | None = None,
    runner: PipelineRunner = default_pipeline_runner,
    world_loader: WorldLoader = default_world_loader,
) -> WorkbenchExecution:
    """Read a source file and send it through the ordinary source route."""

    return execute_source(
        load_source_text(path),
        scenario=scenario,
        stop_after=stop_after,
        runner=runner,
        world_loader=world_loader,
    )


def execute_case_file(
    path: Path,
    *,
    runner: PipelineRunner = default_pipeline_runner,
    world_loader: WorldLoader = default_world_loader,
) -> WorkbenchExecution:
    """Read a boundary document and send it through the same case route."""

    return execute_case(load_case_document(path), runner=runner, world_loader=world_loader)


def adapt_pipeline_report(
    case: WorkbenchCaseDocument,
    pipeline_report: object,
) -> WorkbenchReportDocument:
    """Project a kernel report into the stable V0 JSON boundary."""

    serialized = to_json_value(pipeline_report)
    artifacts: dict[str, JsonValue] = (
        dict(serialized) if isinstance(serialized, dict) else {"pipeline_report": serialized}
    )
    raw_stages = artifacts.get("artifacts")
    if isinstance(raw_stages, list):
        for artifact in raw_stages:
            if not isinstance(artifact, dict):
                continue
            stage = artifact.get("stage")
            if isinstance(stage, str):
                artifacts[stage] = artifact
    completed_stages = _completed_stages(pipeline_report, artifacts)
    outcome = _first_json_member(
        pipeline_report,
        ("outcome", "expression_result", "execution_outcome", "result", "judgment"),
    )
    local_changes = _json_members(pipeline_report, "local_changes")
    system_changes = _json_members(pipeline_report, "system_changes")
    cost_dependencies = _cost_dependencies(pipeline_report)
    return WorkbenchReportDocument(
        schema_version=REPORT_SCHEMA_VERSION,
        source=case.source,
        scenario=case.scenario,
        stop_after=case.stop_after,
        completed_stages=completed_stages,
        outcome=outcome,
        local_changes=local_changes,
        system_changes=system_changes,
        cost_dependencies=cost_dependencies,
        artifacts=artifacts,
    )


def render_report(
    document: WorkbenchReportDocument,
    *,
    console: Console,
    focus: str = "summary",
) -> None:
    """Render a report with textual labels; color is supplementary only."""

    data = cast(dict[str, object], document.model_dump(mode="json", exclude_none=True))
    normalized_focus = focus.strip().lower().replace("-", "_")
    view_aliases = {
        "syntax": "parsed",
        "resolution": "resolved",
        "resolutions": "resolved",
        "typed_resolution": "resolved",
        "typed_resolutions": "resolved",
        "provenance": "resolved",
        "contract": "checked",
        "contracts": "checked",
        "judgment": "appraised",
        "judgments": "appraised",
        "execution": "action_executed",
        "executions": "action_executed",
        "outcomes": "outcome",
        "result": "outcome",
        "results": "outcome",
        "cost": "cost_dependencies",
        "cost_evidence": "cost_dependencies",
    }
    normalized_focus = view_aliases.get(normalized_focus, normalized_focus)
    if normalized_focus == "summary":
        summary_view: dict[str, object] = {
            key: data[key]
            for key in (
                "schema_version",
                "source",
                "scenario",
                "stop_after",
                "completed_stages",
                "outcome",
                "local_changes",
                "system_changes",
                "cost_dependencies",
            )
            if key in data
        }
        if "reported" in document.artifacts:
            summary_view["report"] = document.artifacts["reported"]
        selected: object = summary_view
    elif normalized_focus == "changes":
        selected = {
            "local_changes": document.local_changes,
            "system_changes": document.system_changes,
        }
    elif normalized_focus == "all":
        selected = data
    elif normalized_focus in data:
        selected = data[normalized_focus]
    elif normalized_focus in document.artifacts:
        selected = document.artifacts[normalized_focus]
    else:
        available = sorted({*data, *document.artifacts})
        raise WorkbenchError(
            f"report has no {focus!r} view; available views: {', '.join(available)}"
        )
    rendered = json.dumps(selected, ensure_ascii=False, indent=2, sort_keys=True)
    completed = ", ".join(document.completed_stages) or "none"
    panel = Panel(
        Syntax(rendered, "json", word_wrap=True),
        title=f"Grimoire report: {normalized_focus}",
        subtitle=f"Completed stages: {completed}",
        expand=False,
    )
    console.print(panel)


def render_state(world: object, *, console: Console) -> None:
    """Render the current world when it has a JSON-safe trusted shape."""

    try:
        serialized = to_json_value(world)
        rendered = json.dumps(serialized, ensure_ascii=False, indent=2, sort_keys=True)
        content: Syntax | Text = Syntax(rendered, "json", word_wrap=True)
    except TypeError:
        content = Text(repr(world))
    console.print(Panel(content, title="Grimoire state", expand=False))


def render_error(message: str, *, console: Console) -> None:
    """Render an error whose meaning remains explicit without color."""

    text = Text("Error: ", style="bold red")
    text.append(message)
    console.print(text)


def render_notice(message: str, *, console: Console) -> None:
    """Render a textual status notice."""

    text = Text("Status: ", style="bold cyan")
    text.append(message)
    console.print(text)


@dataclass(slots=True, kw_only=True)
class WorkbenchSession:
    """Mutable terminal session around immutable pipeline runs."""

    runner: PipelineRunner = default_pipeline_runner
    world_loader: WorldLoader = default_world_loader
    console: Console = field(default_factory=Console)
    scenario: ScenarioName = "success"
    stop_after: StageName | None = None
    world: object = field(init=False)
    last_execution: WorkbenchExecution | None = field(init=False, default=None)

    def __post_init__(self) -> None:
        self.world = self.world_loader(scenario=self.scenario)

    def execute(self, source: str) -> WorkbenchExecution:
        """Run source against current state and retain the resulting state."""

        execution = execute_source(
            source,
            scenario=self.scenario,
            stop_after=self.stop_after,
            runner=self.runner,
            world_loader=self.world_loader,
            world=self.world,
        )
        self.world = execution.world_after
        self.last_execution = execution
        return execution

    def load(self, path: Path) -> WorkbenchExecution:
        """Read and execute a ``.grim`` file in the current session."""

        return self.execute(load_source_text(path))

    def choose_scenario(self, scenario: str) -> None:
        """Select a deterministic fixture scenario and reset its world."""

        self.scenario = normalize_scenario(scenario)
        self.reset()

    def choose_stage(self, stage: str) -> None:
        """Choose a stopping stage (``all`` means no early stop)."""

        self.stop_after = normalize_stage(stage)

    def reset(self) -> None:
        """Reconstruct the current fixture and discard the last run."""

        self.world = self.world_loader(scenario=self.scenario)
        self.last_execution = None

    def show(self, focus: str = "all") -> None:
        """Render the most recent report or explain that none exists."""

        if self.last_execution is None:
            raise WorkbenchError("there is no pipeline report to show")
        render_report(self.last_execution.report_document, console=self.console, focus=focus)

    def show_state(self) -> None:
        """Render the current fixture state."""

        render_state(self.world, console=self.console)

    def export(self, path: Path) -> None:
        """Write the most recent strict report document as UTF-8 JSON."""

        if self.last_execution is None:
            raise WorkbenchError("there is no pipeline report to export")
        try:
            path.write_text(
                report_json(self.last_execution.report_document) + "\n",
                encoding="utf-8",
            )
        except OSError as error:
            raise WorkbenchError(f"could not export report to {path}: {error}") from error


def process_interactive_line(line: str, *, session: WorkbenchSession) -> bool:
    """Process one source form or colon command; return whether to continue."""

    stripped = line.strip()
    if not stripped:
        return True
    if not stripped.startswith(":"):
        execution = session.execute(line)
        render_report(execution.report_document, console=session.console)
        return True

    command_text = stripped[1:]
    command, separator, raw_argument = command_text.partition(" ")
    argument = raw_argument.strip() if separator else ""
    command = command.lower()

    if command == "quit":
        _reject_argument(command, argument)
        return False
    if command == "load":
        execution = session.load(_path_argument(command, argument))
        render_report(execution.report_document, console=session.console)
    elif command == "scenario":
        _require_argument(command, argument)
        session.choose_scenario(argument)
        render_notice(f"scenario is now {session.scenario}; world reset", console=session.console)
    elif command == "through":
        _require_argument(command, argument)
        session.choose_stage(argument)
        label = session.stop_after or "all"
        render_notice(f"pipeline will run through {label}", console=session.console)
    elif command == "show":
        session.show(argument or "all")
    elif command == "state":
        _reject_argument(command, argument)
        session.show_state()
    elif command == "export":
        path = _path_argument(command, argument)
        session.export(path)
        render_notice(f"report exported to {path}", console=session.console)
    elif command == "reset":
        _reject_argument(command, argument)
        session.reset()
        render_notice("world reset", console=session.console)
    else:
        raise WorkbenchError(f"unknown command :{command}")
    return True


def run_interactive(
    *,
    runner: PipelineRunner = default_pipeline_runner,
    world_loader: WorldLoader = default_world_loader,
    console: Console | None = None,
    prompt: Prompt | None = None,
    scenario: ScenarioName = "success",
    stop_after: StageName | None = None,
) -> int:
    """Run the prompt-toolkit terminal workbench."""

    active_console = console or Console()
    session = WorkbenchSession(
        runner=runner,
        world_loader=world_loader,
        console=active_console,
        scenario=scenario,
        stop_after=stop_after,
    )
    active_prompt = prompt or _prompt_toolkit_prompt()
    render_notice("Grimoire V0 workbench; use :quit to exit", console=active_console)
    while True:
        try:
            line = active_prompt("grimoire> ")
            if not process_interactive_line(line, session=session):
                return 0
        except EOFError:
            return 0
        except KeyboardInterrupt:
            render_notice("input cancelled", console=active_console)
        except Exception as error:  # The REPL must survive invalid source and boundary input.
            render_error(str(error), console=active_console)


def _prompt_toolkit_prompt() -> Prompt:
    """Create an in-memory-history prompt without importing it in file mode."""

    from prompt_toolkit import PromptSession
    from prompt_toolkit.history import InMemoryHistory

    prompt_session: PromptSession[str] = PromptSession(history=InMemoryHistory())
    return prompt_session.prompt


def _world_after(pipeline_report: object, world_before: object) -> object:
    candidate = _member(pipeline_report, "world_after")
    return world_before if candidate is _MISSING else candidate


def _completed_stages(
    pipeline_report: object,
    artifacts: Mapping[str, object],
) -> tuple[StageName, ...]:
    raw = _member(pipeline_report, "completed_stages")
    if raw is _MISSING:
        raw = _member(pipeline_report, "stages")
    if raw is _MISSING:
        raw = tuple(key for key in artifacts if _looks_like_stage(key))
    if isinstance(raw, Mapping):
        raw = tuple(raw)
    elif not isinstance(raw, Sequence) or isinstance(raw, (str, bytes, bytearray)):
        raw = (raw,)
    normalized: list[StageName] = []
    for item in raw:
        stage_value = _stage_value(item)
        stage = normalize_stage(stage_value)
        if stage is not None and stage not in normalized:
            normalized.append(stage)
    return tuple(normalized)


def _stage_value(stage: object) -> str:
    if isinstance(stage, Enum):
        return str(stage.value)
    if isinstance(stage, str):
        return stage
    kind = _member(stage, "kind")
    if kind is not _MISSING:
        return _stage_value(kind)
    name = _member(stage, "name")
    if name is not _MISSING:
        return str(name)
    raise WorkbenchError(f"cannot identify completed pipeline stage from {stage!r}")


def _looks_like_stage(value: str) -> bool:
    try:
        normalize_stage(value)
    except WorkbenchError:
        return False
    return True


def _first_json_member(value: object, names: Sequence[str]) -> JsonValue | None:
    for name in names:
        member = _member(value, name)
        if member is not _MISSING and member is not None:
            return to_json_value(member)
    return None


def _json_members(value: object, name: str) -> tuple[JsonValue, ...]:
    member = _member(value, name)
    if member is _MISSING or member is None:
        return ()
    if isinstance(member, Sequence) and not isinstance(member, (str, bytes, bytearray)):
        return tuple(to_json_value(item) for item in member)
    return (to_json_value(member),)


def _cost_dependencies(value: object) -> tuple[JsonValue, ...]:
    direct = _member(value, "cost_dependencies")
    if direct is not _MISSING:
        return _json_members({"cost_dependencies": direct}, "cost_dependencies")
    cost = _member(value, "cost")
    if cost is _MISSING:
        cost = _member(value, "cost_explanation")
    if cost is _MISSING:
        return ()
    dependencies = _member(cost, "dependencies")
    if dependencies is _MISSING:
        return ()
    return _json_members({"dependencies": dependencies}, "dependencies")


def _member(value: object, name: str) -> object:
    if isinstance(value, Mapping):
        return value.get(name, _MISSING)
    return getattr(value, name, _MISSING)


def _path_argument(command: str, argument: str) -> Path:
    _require_argument(command, argument)
    if len(argument) >= 2 and argument[0] == argument[-1] and argument[0] in {'"', "'"}:
        argument = argument[1:-1]
    return Path(argument)


def _require_argument(command: str, argument: str) -> None:
    if not argument:
        raise WorkbenchError(f":{command} requires an argument")


def _reject_argument(command: str, argument: str) -> None:
    if argument:
        raise WorkbenchError(f":{command} does not accept an argument")


__all__ = [
    "PipelineRunner",
    "WorkbenchError",
    "WorkbenchExecution",
    "WorkbenchSession",
    "WorldLoader",
    "adapt_pipeline_report",
    "default_pipeline_runner",
    "default_world_loader",
    "execute_case",
    "execute_case_file",
    "execute_source",
    "execute_source_file",
    "load_case_document",
    "load_source_text",
    "normalize_scenario",
    "normalize_stage",
    "process_interactive_line",
    "render_error",
    "render_notice",
    "render_report",
    "render_state",
    "run_interactive",
]
