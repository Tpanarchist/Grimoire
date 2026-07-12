"""Source-first orchestration and presentation for the semantic workbench."""

from __future__ import annotations

import json
import shlex
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from importlib import import_module
from pathlib import Path
from typing import Protocol, cast

from pydantic import JsonValue, ValidationError
from rich.console import Console
from rich.panel import Panel
from rich.syntax import Syntax
from rich.text import Text

from .boundary import (
    CASE_SCHEMA_VERSION,
    REPORT_SCHEMA_VERSION,
    STAGE_NAMES,
    FixtureRequest,
    RequestKind,
    StageName,
    WorkbenchCaseDocument,
    WorkbenchReportDocument,
    report_json,
    to_json_value,
)

_MISSING = object()


class PipelineServices(Protocol):
    """The three public semantic pipeline entry points used by the workbench."""

    def inspect_working(
        self,
        source: str,
        world: object,
        through: StageName | None = None,
    ) -> object: ...

    def prepare_working(
        self,
        source: str,
        world: object,
        requirements: tuple[str, ...] = (),
    ) -> object: ...

    def perform_working(
        self,
        source: str,
        world: object,
        requirements: tuple[str, ...] = (),
    ) -> object: ...


class FixtureRegistry(Protocol):
    """Named fixture lookup whose options remain opaque to the workbench."""

    @property
    def default_fixture(self) -> str: ...

    def load(self, request: FixtureRequest) -> object: ...


class Prompt(Protocol):
    """Small prompt surface used to keep the interactive loop testable."""

    def __call__(self, message: str) -> str: ...


class WorkbenchError(RuntimeError):
    """A user-facing workbench or integration error."""


@dataclass(frozen=True, slots=True, kw_only=True)
class WorkbenchExecution:
    """One analysis or performance and its serialized projection."""

    case: WorkbenchCaseDocument
    world_before: object
    world_after: object
    pipeline_report: object
    report_document: WorkbenchReportDocument


@dataclass(frozen=True, slots=True)
class _LateBoundPipelineServices:
    def inspect_working(
        self,
        source: str,
        world: object,
        through: StageName | None = None,
    ) -> object:
        function = _pipeline_function("inspect_working")
        return function(source, world, through=through)

    def prepare_working(
        self,
        source: str,
        world: object,
        requirements: tuple[str, ...] = (),
    ) -> object:
        function = _pipeline_function("prepare_working")
        return function(source, world, requirements=requirements)

    def perform_working(
        self,
        source: str,
        world: object,
        requirements: tuple[str, ...] = (),
    ) -> object:
        function = _pipeline_function("perform_working")
        return function(source, world, requirements=requirements)


default_pipeline_services: PipelineServices = _LateBoundPipelineServices()


_STAGE_ALIASES: dict[str, StageName | None] = {
    "source": "source",
    "parse": "parsed",
    "parsed": "parsed",
    "resolve": "resolved",
    "resolved": "resolved",
    "check": "checked",
    "checked": "checked",
    "plan": "realization_planned",
    "planned": "realization_planned",
    "realization_planned": "realization_planned",
    "location": "location_validated",
    "location_validated": "location_validated",
    "prepare_replacement": "replacement_prepared",
    "replacement_prepared": "replacement_prepared",
    "estimate": "resource_estimated",
    "resource_estimated": "resource_estimated",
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
    "conformance": "conformance_checked",
    "conformance_checked": "conformance_checked",
    "commitment": "local_commitment_decided",
    "local_commitment_decided": "local_commitment_decided",
    "trust": "world_trust_updated",
    "world_trust_updated": "world_trust_updated",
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


def default_fixture_registry() -> FixtureRegistry:
    """Late-bind the installed fixture registry without choosing a fixture here."""

    module = import_module("grimoire.fixtures")
    factory = getattr(module, "fixture_registry", None)
    if not callable(factory):
        raise WorkbenchError("grimoire.fixtures.fixture_registry is not available")
    registry = factory()
    if not hasattr(registry, "default_fixture") or not callable(getattr(registry, "load", None)):
        raise WorkbenchError("the installed fixture registry has an invalid interface")
    return cast(FixtureRegistry, registry)


def load_case_document(path: Path) -> WorkbenchCaseDocument:
    """Read one strict, versioned JSON case from disk."""

    try:
        payload = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise WorkbenchError(f"could not read case file {path}: {error}") from error
    try:
        raw = json.loads(payload)
    except json.JSONDecodeError as error:
        raise WorkbenchError(f"case file is not valid JSON: {error}") from error
    if isinstance(raw, Mapping):
        supplied = raw.get("schema_version")
        if supplied != CASE_SCHEMA_VERSION:
            raise WorkbenchError(
                f"case schema {supplied!r} is not supported; expected {CASE_SCHEMA_VERSION!r}"
            )
    try:
        return WorkbenchCaseDocument.model_validate_json(payload)
    except ValidationError as error:
        raise WorkbenchError(f"invalid workbench case: {error}") from error


def load_source_text(path: Path) -> str:
    """Read one UTF-8 ``.grim`` source file."""

    if path.suffix.lower() != ".grim":
        raise WorkbenchError(f"source file must use the .grim extension: {path}")
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise WorkbenchError(f"could not read source file {path}: {error}") from error


def load_fixture_options(path: Path) -> dict[str, JsonValue]:
    """Load a JSON object whose interpretation belongs to the selected fixture."""

    try:
        raw: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise WorkbenchError(f"could not load fixture options from {path}: {error}") from error
    if not isinstance(raw, dict) or any(not isinstance(key, str) for key in raw):
        raise WorkbenchError("fixture options must be a JSON object with string keys")
    try:
        converted = to_json_value(raw)
    except TypeError as error:
        raise WorkbenchError(f"fixture options are invalid: {error}") from error
    if not isinstance(converted, dict):  # pragma: no cover - protected by the shape check.
        raise AssertionError("JSON object conversion changed its shape")
    return converted


def execute_case(
    case: WorkbenchCaseDocument,
    *,
    services: PipelineServices = default_pipeline_services,
    registry: FixtureRegistry | None = None,
    world: object = _MISSING,
) -> WorkbenchExecution:
    """Route a validated case through exactly one public pipeline entry point."""

    active_registry = registry or default_fixture_registry()
    world_before = active_registry.load(case.fixture_request()) if world is _MISSING else world
    if case.request == "perform":
        pipeline_report = services.perform_working(
            case.source,
            world_before,
            requirements=case.planning_requirements,
        )
        world_after = _required_world_after(pipeline_report)
    elif case.request == "prepare" and case.through is None:
        pipeline_report = services.prepare_working(
            case.source,
            world_before,
            requirements=case.planning_requirements,
        )
        world_after = world_before
    else:
        through: StageName | None = (
            case.through or "checked" if case.request == "open" else case.through
        )
        pipeline_report = services.inspect_working(case.source, world_before, through=through)
        world_after = world_before
    document = adapt_pipeline_report(case, pipeline_report)
    return WorkbenchExecution(
        case=case,
        world_before=world_before,
        world_after=world_after,
        pipeline_report=pipeline_report,
        report_document=document,
    )


def execute_source(
    source: str,
    *,
    fixture_request: FixtureRequest,
    request: RequestKind = "open",
    through: StageName | None = None,
    planning_requirements: tuple[str, ...] = (),
    services: PipelineServices = default_pipeline_services,
    registry: FixtureRegistry | None = None,
    world: object = _MISSING,
) -> WorkbenchExecution:
    """Validate source-route metadata and dispatch it through ``execute_case``."""

    options = to_json_value(fixture_request.fixture_options)
    if not isinstance(options, dict):
        raise WorkbenchError("fixture options must project to a JSON object")
    case = WorkbenchCaseDocument(
        schema_version=CASE_SCHEMA_VERSION,
        source=source,
        fixture=fixture_request.fixture,
        fixture_options=options,
        request=request,
        through=through,
        planning_requirements=planning_requirements,
    )
    return execute_case(case, services=services, registry=registry, world=world)


def execute_source_file(
    path: Path,
    *,
    fixture_request: FixtureRequest | None = None,
    request: RequestKind = "open",
    through: StageName | None = None,
    planning_requirements: tuple[str, ...] = (),
    services: PipelineServices = default_pipeline_services,
    registry: FixtureRegistry | None = None,
) -> WorkbenchExecution:
    """Read one source file and dispatch it through the selected safe or effectful route."""

    active_registry = registry or default_fixture_registry()
    selected = fixture_request or FixtureRequest(
        fixture=active_registry.default_fixture,
        fixture_options={},
    )
    return execute_source(
        load_source_text(path),
        fixture_request=selected,
        request=request,
        through=through,
        planning_requirements=planning_requirements,
        services=services,
        registry=active_registry,
    )


def execute_case_file(
    path: Path,
    *,
    services: PipelineServices = default_pipeline_services,
    registry: FixtureRegistry | None = None,
) -> WorkbenchExecution:
    """Read a strict case and dispatch its declared request."""

    return execute_case(load_case_document(path), services=services, registry=registry)


def adapt_pipeline_report(
    case: WorkbenchCaseDocument,
    pipeline_report: object,
) -> WorkbenchReportDocument:
    """Project a kernel report into the stable V1 JSON boundary."""

    serialized = to_json_value(pipeline_report)
    artifacts: dict[str, JsonValue] = (
        dict(serialized) if isinstance(serialized, dict) else {"pipeline_report": serialized}
    )
    raw_artifacts = artifacts.get("artifacts")
    if isinstance(raw_artifacts, list):
        for artifact in raw_artifacts:
            if not isinstance(artifact, dict):
                continue
            stage = artifact.get("stage")
            if isinstance(stage, str):
                artifacts[stage] = artifact
    fingerprint = _first_json_member(pipeline_report, ("preparation_fingerprint",))
    return WorkbenchReportDocument(
        schema_version=REPORT_SCHEMA_VERSION,
        source=case.source,
        fixture=case.fixture,
        fixture_options=case.fixture_options,
        request=case.request,
        through=case.through,
        planning_requirements=case.planning_requirements,
        completed_stages=_completed_stages(pipeline_report, artifacts),
        preparation_fingerprint=fingerprint,
        outcome=_first_json_member(
            pipeline_report,
            (
                "functional_outcome",
                "outcome",
                "expression_result",
                "execution_outcome",
                "result",
                "judgment",
            ),
        ),
        local_changes=_json_members(pipeline_report, "local_changes"),
        system_changes=_json_members(pipeline_report, "system_changes"),
        conformance_judgments=_first_available_members(
            pipeline_report,
            ("conformance_judgments", "conformance_violations"),
        ),
        resource_accounting=_combined_members(
            pipeline_report,
            (
                "resource_estimates",
                "resource_observations",
                "resource_judgments",
                "resource_discrepancies",
            ),
        ),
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
    normalized = focus.strip().lower().replace("-", "_")
    aliases = {
        "syntax": "parsed",
        "resolution": "resolved",
        "resolutions": "resolved",
        "contract": "checked",
        "contracts": "checked",
        "judgment": "appraised",
        "judgments": "appraised",
        "execution": "action_executed",
        "executions": "action_executed",
        "outcomes": "outcome",
        "result": "outcome",
        "results": "outcome",
        "resources": "resource_accounting",
    }
    normalized = aliases.get(normalized, normalized)
    if normalized == "summary":
        selected: object = {
            key: data[key]
            for key in (
                "schema_version",
                "source",
                "fixture",
                "request",
                "through",
                "completed_stages",
                "preparation_fingerprint",
                "outcome",
                "local_changes",
                "system_changes",
                "conformance_judgments",
            )
            if key in data
        }
    elif normalized == "provenance":
        selected = _provenance_view(document.artifacts)
    elif normalized == "changes":
        selected = {
            "local_changes": document.local_changes,
            "system_changes": document.system_changes,
        }
    elif normalized == "all":
        selected = data
    elif normalized in data:
        selected = data[normalized]
    elif normalized in document.artifacts:
        selected = document.artifacts[normalized]
    else:
        available = sorted({*data, *document.artifacts, "provenance"})
        raise WorkbenchError(
            f"report has no {focus!r} view; available views: {', '.join(available)}"
        )
    rendered = json.dumps(selected, ensure_ascii=False, indent=2, sort_keys=True)
    completed = ", ".join(document.completed_stages) or "none"
    console.print(
        Panel(
            Syntax(rendered, "json", word_wrap=True),
            title=f"Grimoire report: {normalized}",
            subtitle=f"Completed stages: {completed}",
            expand=False,
        )
    )


def render_state(world: object, *, console: Console) -> None:
    """Render the current world when it has a JSON-safe trusted shape."""

    try:
        rendered = json.dumps(to_json_value(world), ensure_ascii=False, indent=2, sort_keys=True)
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
    """Mutable terminal session around immutable world bases and reports."""

    services: PipelineServices = default_pipeline_services
    registry: FixtureRegistry | None = None
    console: Console = field(default_factory=Console)
    fixture_request: FixtureRequest | None = None
    through: StageName | None = None
    world: object = field(init=False)
    current_source: str | None = field(init=False, default=None)
    latest_analysis: WorkbenchExecution | None = field(init=False, default=None)
    preparation_fingerprint: JsonValue | None = field(init=False, default=None)
    _preparation_key: str | None = field(init=False, default=None)

    def __post_init__(self) -> None:
        if self.registry is None:
            self.registry = default_fixture_registry()
        if self.fixture_request is None:
            self.fixture_request = FixtureRequest(
                fixture=self.registry.default_fixture,
                fixture_options={},
            )
        self.world = self.registry.load(self.fixture_request)

    def set_source(self, source: str) -> None:
        """Select source and invalidate any displayed preparation."""

        if not source:
            raise WorkbenchError("source must not be empty")
        self.current_source = source
        self._clear_preparation()

    def load(self, path: Path) -> WorkbenchExecution:
        """Select a source file and open it safely through checking."""

        self.set_source(load_source_text(path))
        return self.open()

    def open(self) -> WorkbenchExecution:
        """Analyze current source through checking without effects."""

        return self._run("open", through="checked")

    def inspect(self) -> WorkbenchExecution:
        """Analyze current source through the selected non-committing stage."""

        return self._run("inspect", through=self.through)

    def prepare(self, *, requirements: tuple[str, ...] = ()) -> WorkbenchExecution:
        """Prepare current source, retain only its report and fingerprint."""

        execution = self._run(
            "prepare",
            through=self.through,
            planning_requirements=requirements,
        )
        fingerprint = _member(execution.pipeline_report, "preparation_fingerprint")
        if fingerprint is _MISSING or fingerprint is None:
            self._clear_preparation()
        else:
            self._remember_preparation(execution)
        return execution

    def perform_interactively(
        self,
        *,
        requirements: tuple[str, ...] = (),
    ) -> tuple[WorkbenchExecution, bool]:
        """Require an unchanged displayed preparation before performance."""

        prepared = self._run("prepare", planning_requirements=requirements)
        fingerprint, key = _preparation_identity(prepared.pipeline_report)
        if self._preparation_key != key:
            self.preparation_fingerprint = fingerprint
            self._preparation_key = key
            self.latest_analysis = prepared
            return prepared, False
        performed = self._run("perform", planning_requirements=requirements)
        self.world = performed.world_after
        self.latest_analysis = performed
        self._clear_preparation()
        return performed, True

    def choose_fixture(self, name: str) -> None:
        """Select a fixture by registry name and clear its options."""

        self.fixture_request = FixtureRequest(fixture=name, fixture_options={})
        self.reset()

    def configure_fixture(self, options: Mapping[str, object]) -> None:
        """Replace opaque fixture options and rebuild the world."""

        request = self._fixture_request()
        self.fixture_request = FixtureRequest(
            fixture=request.fixture,
            fixture_options=options,
        )
        self.reset()

    def choose_stage(self, stage: str) -> None:
        """Choose a non-committing inspection stage."""

        self.through = normalize_stage(stage)
        self._clear_preparation()

    def reset(self) -> None:
        """Reconstruct the selected fixture and discard accumulated reports."""

        self.world = self._registry().load(self._fixture_request())
        self.latest_analysis = None
        self._clear_preparation()

    def show(self, focus: str = "all") -> None:
        """Render the latest analysis or explain that none exists."""

        if self.latest_analysis is None:
            raise WorkbenchError("there is no workbench report to show")
        render_report(self.latest_analysis.report_document, console=self.console, focus=focus)

    def show_state(self) -> None:
        """Render the current world basis."""

        render_state(self.world, console=self.console)

    def export(self, path: Path) -> None:
        """Write the latest strict report document as UTF-8 JSON."""

        if self.latest_analysis is None:
            raise WorkbenchError("there is no workbench report to export")
        try:
            path.write_text(
                report_json(self.latest_analysis.report_document) + "\n",
                encoding="utf-8",
            )
        except OSError as error:
            raise WorkbenchError(f"could not export report to {path}: {error}") from error

    def _run(
        self,
        request: RequestKind,
        *,
        through: StageName | None = None,
        planning_requirements: tuple[str, ...] = (),
    ) -> WorkbenchExecution:
        if self.current_source is None:
            raise WorkbenchError("there is no current source; enter source or use :load")
        execution = execute_source(
            self.current_source,
            fixture_request=self._fixture_request(),
            request=request,
            through=through,
            planning_requirements=planning_requirements,
            services=self.services,
            registry=self._registry(),
            world=self.world,
        )
        self.latest_analysis = execution
        if request != "prepare":
            self._clear_preparation()
        return execution

    def _remember_preparation(self, execution: WorkbenchExecution) -> None:
        fingerprint, key = _preparation_identity(execution.pipeline_report)
        self.preparation_fingerprint = fingerprint
        self._preparation_key = key

    def _clear_preparation(self) -> None:
        self.preparation_fingerprint = None
        self._preparation_key = None

    def _fixture_request(self) -> FixtureRequest:
        if self.fixture_request is None:  # pragma: no cover - established in __post_init__.
            raise AssertionError("fixture request was not initialized")
        return self.fixture_request

    def _registry(self) -> FixtureRegistry:
        if self.registry is None:  # pragma: no cover - established in __post_init__.
            raise AssertionError("fixture registry was not initialized")
        return self.registry


def process_interactive_line(line: str, *, session: WorkbenchSession) -> bool:
    """Process one source form or colon command; return whether to continue."""

    stripped = line.strip()
    if not stripped:
        return True
    if not stripped.startswith(":"):
        session.set_source(line)
        execution = session.inspect()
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
    elif command == "fixture":
        _require_argument(command, argument)
        session.choose_fixture(argument)
        render_notice(f"fixture is now {argument}; world reset", console=session.console)
    elif command == "configure":
        _require_argument(command, argument)
        session.configure_fixture(_interactive_options(argument))
        render_notice("fixture options updated; world reset", console=session.console)
    elif command == "inspect":
        _reject_argument(command, argument)
        render_report(session.inspect().report_document, console=session.console)
    elif command == "prepare":
        requirements = _requirement_arguments(command, argument)
        render_report(
            session.prepare(requirements=requirements).report_document,
            console=session.console,
        )
    elif command == "perform":
        requirements = _requirement_arguments(command, argument)
        execution, performed = session.perform_interactively(requirements=requirements)
        render_report(execution.report_document, console=session.console)
        if not performed:
            render_notice(
                "preparation changed or was not displayed; repeat :perform unchanged to authorize",
                console=session.console,
            )
    elif command == "through":
        _require_argument(command, argument)
        session.choose_stage(argument)
        render_notice(
            f"safe inspection will run through {session.through or 'all'}",
            console=session.console,
        )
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
    services: PipelineServices = default_pipeline_services,
    registry: FixtureRegistry | None = None,
    console: Console | None = None,
    prompt: Prompt | None = None,
    fixture_request: FixtureRequest | None = None,
    through: StageName | None = None,
) -> int:
    """Run the prompt-toolkit terminal workbench."""

    active_console = console or Console()
    session = WorkbenchSession(
        services=services,
        registry=registry,
        console=active_console,
        fixture_request=fixture_request,
        through=through,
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
        except Exception as error:  # The prompt must survive invalid input.
            render_error(str(error), console=active_console)


def _pipeline_function(name: str) -> Callable[..., object]:
    module = import_module("grimoire.pipeline")
    function = getattr(module, name, None)
    if not callable(function):
        raise WorkbenchError(f"grimoire.pipeline.{name} is not available")
    return cast(Callable[..., object], function)


def _prompt_toolkit_prompt() -> Prompt:
    from prompt_toolkit import PromptSession
    from prompt_toolkit.history import InMemoryHistory

    prompt_session: PromptSession[str] = PromptSession(history=InMemoryHistory())
    return prompt_session.prompt


def _required_world_after(report: object) -> object:
    candidate = _member(report, "world_after")
    if candidate is _MISSING:
        raise WorkbenchError("performance report did not provide its accounted world_after")
    return candidate


def _preparation_identity(report: object) -> tuple[JsonValue, str]:
    value = _member(report, "preparation_fingerprint")
    if value is _MISSING or value is None:
        raise WorkbenchError("preparation report did not provide a preparation fingerprint")
    projected = to_json_value(value)
    key = json.dumps(
        projected,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    return projected, key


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
        stage = normalize_stage(_stage_value(item))
        if stage is not None and stage not in normalized:
            normalized.append(stage)
    return tuple(normalized)


def _stage_value(stage: object) -> str:
    if isinstance(stage, Enum):
        return str(stage.value)
    if isinstance(stage, str):
        return stage
    kind = _member(stage, "stage")
    if kind is _MISSING:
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


def _first_available_members(value: object, names: Sequence[str]) -> tuple[JsonValue, ...]:
    for name in names:
        members = _json_members(value, name)
        if members:
            return members
    return ()


def _combined_members(value: object, names: Sequence[str]) -> tuple[JsonValue, ...]:
    combined: list[JsonValue] = []
    for name in names:
        combined.extend(_json_members(value, name))
    return tuple(combined)


_PROVENANCE_RECORDS = frozenset(
    {
        "ResolutionAnchor",
        "ResolutionStep",
        "ResolvedInput",
        "RealizationSelection",
        "OperationInvocation",
        "ValueDerivation",
        "ActionReport",
        "ReplacementBasis",
    }
)


def _provenance_view(value: JsonValue) -> JsonValue:
    found: list[JsonValue] = []

    def visit(item: JsonValue) -> None:
        if isinstance(item, dict):
            record = item.get("$record")
            if isinstance(record, str) and record in _PROVENANCE_RECORDS:
                found.append(item)
                return
            for nested in item.values():
                visit(nested)
        elif isinstance(item, list):
            for nested in item:
                visit(nested)

    visit(value)
    return {"evidence": found}


def _member(value: object, name: str) -> object:
    if isinstance(value, Mapping):
        return value.get(name, _MISSING)
    return getattr(value, name, _MISSING)


def _interactive_options(argument: str) -> dict[str, JsonValue]:
    if argument.startswith("@"):
        return load_fixture_options(Path(argument[1:]))
    try:
        raw: object = json.loads(argument)
    except json.JSONDecodeError as error:
        raise WorkbenchError(f":configure requires a JSON object or @file: {error}") from error
    if not isinstance(raw, dict):
        raise WorkbenchError(":configure requires a JSON object or @file")
    projected = to_json_value(raw)
    if not isinstance(projected, dict):  # pragma: no cover - protected by the shape check.
        raise AssertionError("JSON object conversion changed its shape")
    return projected


def _path_argument(command: str, argument: str) -> Path:
    _require_argument(command, argument)
    try:
        parts = shlex.split(argument, posix=False)
    except ValueError as error:
        raise WorkbenchError(f":{command} has an invalid path: {error}") from error
    if len(parts) != 1:
        raise WorkbenchError(f":{command} expects exactly one path")
    return Path(parts[0].strip("\"'"))


def _requirement_arguments(command: str, argument: str) -> tuple[str, ...]:
    if not argument:
        return ()
    try:
        return tuple(shlex.split(argument))
    except ValueError as error:
        raise WorkbenchError(f":{command} has invalid requirement names: {error}") from error


def _require_argument(command: str, argument: str) -> None:
    if not argument:
        raise WorkbenchError(f":{command} requires an argument")


def _reject_argument(command: str, argument: str) -> None:
    if argument:
        raise WorkbenchError(f":{command} does not accept an argument")


__all__ = [
    "FixtureRegistry",
    "PipelineServices",
    "Prompt",
    "WorkbenchError",
    "WorkbenchExecution",
    "WorkbenchSession",
    "adapt_pipeline_report",
    "default_fixture_registry",
    "default_pipeline_services",
    "execute_case",
    "execute_case_file",
    "execute_source",
    "execute_source_file",
    "load_case_document",
    "load_fixture_options",
    "load_source_text",
    "normalize_stage",
    "process_interactive_line",
    "render_error",
    "render_notice",
    "render_report",
    "render_state",
    "run_interactive",
]
