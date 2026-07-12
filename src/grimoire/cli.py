"""Command-line entry point for the Grimoire V0 semantic workbench."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from rich.console import Console

from .boundary import ScenarioName, StageName
from .workbench import (
    PipelineRunner,
    Prompt,
    WorldLoader,
    default_pipeline_runner,
    default_world_loader,
    execute_case_file,
    execute_source_file,
    normalize_scenario,
    normalize_stage,
    render_error,
    render_report,
    run_interactive,
)


def build_parser() -> argparse.ArgumentParser:
    """Build the small source-first CLI without defining language semantics."""

    parser = argparse.ArgumentParser(
        prog="grimoire",
        description="Inspect and run one Grimoire V0 source form.",
    )
    parser.add_argument("source", nargs="?", type=Path, help="a UTF-8 .grim source file")
    parser.add_argument("--case", type=Path, help="a strict versioned JSON workbench case")
    parser.add_argument("--scenario", help="canonical Messenger scenario")
    parser.add_argument("--through", help="stop after a named pipeline stage; use 'all' for all")
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="disable decorative terminal color (all meaning remains textual)",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    runner: PipelineRunner = default_pipeline_runner,
    world_loader: WorldLoader = default_world_loader,
    console: Console | None = None,
    prompt: Prompt | None = None,
) -> int:
    """Run interactive, source-file, or JSON-case mode."""

    parser = build_parser()
    arguments = parser.parse_args(argv)
    active_console = console or Console(no_color=arguments.no_color)

    if arguments.source is not None and arguments.case is not None:
        parser.error("source and --case are mutually exclusive")
    if arguments.case is not None and (
        arguments.scenario is not None or arguments.through is not None
    ):
        parser.error("--case owns its scenario and stop_after; do not override them")

    try:
        scenario: ScenarioName = (
            normalize_scenario(arguments.scenario) if arguments.scenario is not None else "success"
        )
        stop_after: StageName | None = (
            normalize_stage(arguments.through) if arguments.through is not None else None
        )

        if arguments.case is not None:
            execution = execute_case_file(
                arguments.case,
                runner=runner,
                world_loader=world_loader,
            )
            render_report(execution.report_document, console=active_console)
            return 0
        if arguments.source is not None:
            execution = execute_source_file(
                arguments.source,
                scenario=scenario,
                stop_after=stop_after,
                runner=runner,
                world_loader=world_loader,
            )
            render_report(execution.report_document, console=active_console)
            return 0
        return run_interactive(
            runner=runner,
            world_loader=world_loader,
            console=active_console,
            prompt=prompt,
            scenario=scenario,
            stop_after=stop_after,
        )
    except Exception as error:  # CLI boundary: deterministic diagnostics, no traceback.
        render_error(str(error), console=active_console)
        return 1


__all__ = ["build_parser", "main"]
