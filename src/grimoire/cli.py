"""Command-line entry point for the Grimoire V0 semantic workbench."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from rich.console import Console

from .boundary import REQUEST_KINDS, FixtureRequest, RequestKind, StageName
from .workbench import (
    FixtureRegistry,
    PipelineServices,
    Prompt,
    default_fixture_registry,
    default_pipeline_services,
    execute_case_file,
    execute_source_file,
    load_fixture_options,
    normalize_stage,
    render_error,
    render_report,
    run_interactive,
)


def build_parser() -> argparse.ArgumentParser:
    """Build the source-first CLI without defining language semantics."""

    parser = argparse.ArgumentParser(
        prog="grimoire",
        description="Inspect, prepare, or explicitly perform one Grimoire V0 form.",
    )
    parser.add_argument(
        "route",
        nargs="?",
        help="a UTF-8 .grim file, or one of: inspect, prepare, perform",
    )
    parser.add_argument("source", nargs="?", help="a UTF-8 .grim source file")
    parser.add_argument("--case", type=Path, help="a strict versioned JSON workbench case")
    parser.add_argument("--fixture", help="fixture registry name")
    parser.add_argument(
        "--fixture-options",
        type=Path,
        help="JSON object file interpreted by the selected fixture",
    )
    parser.add_argument("--through", help="non-committing analysis stage; use 'all' for all")
    parser.add_argument(
        "--planning-requirement",
        action="append",
        default=[],
        help="named caller requirement (repeatable; used by prepare or perform)",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="disable decorative terminal color (all meaning remains textual)",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    services: PipelineServices = default_pipeline_services,
    registry: FixtureRegistry | None = None,
    console: Console | None = None,
    prompt: Prompt | None = None,
) -> int:
    """Run interactive, source-file, or strict case mode."""

    parser = build_parser()
    arguments = parser.parse_args(argv)
    active_console = console or Console(no_color=arguments.no_color)

    if arguments.case is not None and (arguments.route is not None or arguments.source is not None):
        parser.error("a positional route and --case are mutually exclusive")
    if arguments.case is not None and (
        arguments.fixture is not None
        or arguments.fixture_options is not None
        or arguments.through is not None
        or arguments.planning_requirement
    ):
        parser.error("--case owns its fixture, request, through stage, and requirements")

    request, source_path = _route(parser, arguments.route, arguments.source)
    if request == "perform" and arguments.through is not None:
        parser.error("perform cannot be combined with --through")
    if arguments.planning_requirement and request not in {"prepare", "perform"}:
        parser.error("--planning-requirement is only valid with prepare or perform")

    try:
        active_registry = registry or default_fixture_registry()
        through: StageName | None = (
            normalize_stage(arguments.through) if arguments.through is not None else None
        )
        if arguments.case is not None:
            execution = execute_case_file(
                arguments.case,
                services=services,
                registry=active_registry,
            )
            render_report(execution.report_document, console=active_console)
            return 0

        options = (
            load_fixture_options(arguments.fixture_options)
            if arguments.fixture_options is not None
            else {}
        )
        fixture_request = FixtureRequest(
            fixture=arguments.fixture or active_registry.default_fixture,
            fixture_options=options,
        )
        if source_path is not None:
            execution = execute_source_file(
                source_path,
                fixture_request=fixture_request,
                request=request,
                through=through,
                planning_requirements=tuple(arguments.planning_requirement),
                services=services,
                registry=active_registry,
            )
            render_report(execution.report_document, console=active_console)
            return 0
        return run_interactive(
            services=services,
            registry=active_registry,
            console=active_console,
            prompt=prompt,
            fixture_request=fixture_request,
            through=through,
        )
    except Exception as error:  # CLI boundary: deterministic diagnostics, no traceback.
        render_error(str(error), console=active_console)
        return 1


def _route(
    parser: argparse.ArgumentParser,
    first: str | None,
    second: str | None,
) -> tuple[RequestKind, Path | None]:
    if first is None:
        return "open", None
    if first in REQUEST_KINDS:
        request: RequestKind = first
        if request == "open":
            parser.error("open is implicit; use grimoire FILE")
        if second is None:
            parser.error(f"{request} requires a source file")
        return request, Path(second)
    if second is not None:
        parser.error(f"unknown command {first!r}; expected inspect, prepare, or perform")
    return "open", Path(first)


__all__ = ["build_parser", "main"]
