from __future__ import annotations

import string
from contextlib import suppress

import pytest
from grimoire.model import ActionSyntax, ApplicationSyntax, IntegerSyntax, UpdateSyntax
from hypothesis import given, settings
from hypothesis import strategies as st

from grimoire.syntax import ReaderError, parse, render_syntax


@pytest.mark.parametrize(
    ("source", "expected_type", "canonical"),
    [
        (
            "player.inventory.contains(key)",
            ApplicationSyntax,
            "player.inventory.contains(key)",
        ),
        (
            "player.health <- player.health.subtract(10)",
            UpdateSyntax,
            "player.health <- player.health.subtract(10)",
        ),
        ("record.at(key)", ApplicationSyntax, "record.at(key)"),
        (
            "receipt <- do messenger.send(message)",
            UpdateSyntax,
            "receipt <- do messenger.send(message)",
        ),
        ("do messenger.send(message)", ActionSyntax, "do messenger.send(message)"),
    ],
)
def test_parse_canonical_forms(source: str, expected_type: type[object], canonical: str) -> None:
    syntax = parse(source)

    assert isinstance(syntax, expected_type)
    assert render_syntax(syntax) == canonical


def test_reader_is_context_free_for_unknown_names() -> None:
    syntax = parse("unknown_context.unpublished_relation(mystery)")

    assert isinstance(syntax, ApplicationSyntax)
    assert tuple(segment.name.text for segment in syntax.path.segments) == (
        "unknown_context",
        "unpublished_relation",
    )
    assert render_syntax(syntax) == "unknown_context.unpublished_relation(mystery)"


def test_canonical_printer_normalizes_only_v0_notation() -> None:
    syntax = parse("  receipt\n.  slot <-  do\n messenger . send ( message , 0007 )  ")

    assert render_syntax(syntax) == "receipt.slot <- do messenger.send(message, 7)"


def test_source_spans_are_half_open_and_line_aware() -> None:
    source = "\n  alpha.beta(\n gamma, 007\n )  "
    syntax = parse(source, uri="span.grim")

    assert isinstance(syntax, ApplicationSyntax)
    assert syntax.span.source_id == "span.grim"
    assert syntax.span.start.offset == source.index("alpha")
    assert (syntax.span.start.line, syntax.span.start.column) == (2, 3)
    assert syntax.span.end.offset == source.rindex(")") + 1
    assert (syntax.span.end.line, syntax.span.end.column) == (4, 3)
    assert source[syntax.span.start.offset : syntax.span.end.offset] == (
        "alpha.beta(\n gamma, 007\n )"
    )

    alpha, beta = syntax.path.segments
    assert source[alpha.span.start.offset : alpha.span.end.offset] == "alpha"
    assert (alpha.span.start.line, alpha.span.start.column) == (2, 3)
    assert source[beta.span.start.offset : beta.span.end.offset] == "beta"
    assert (beta.span.start.line, beta.span.start.column) == (2, 9)

    integer = syntax.arguments[1]
    assert isinstance(integer, IntegerSyntax)
    assert integer.value == 7
    assert source[integer.span.start.offset : integer.span.end.offset] == "007"
    assert (integer.span.start.line, integer.span.start.column) == (3, 9)


def test_single_name_update_location_is_valid() -> None:
    syntax = parse("answer <- arithmetic.value.compute()")

    assert isinstance(syntax, UpdateSyntax)
    assert tuple(segment.name.text for segment in syntax.location.segments) == ("answer",)


@pytest.mark.parametrize(
    "source",
    [
        "",
        "player()",
        "player.inventory",
        "player.health <- 10",
        "player.health <- value",
        "player.health <- player.subtract(other.call())",
        "player.subtract(-1)",
        'player.subtract("1")',
        "pláyer.health.read()",
        "player.health.read() # comment",
        "player.health.read() player.health.read()",
        "player.health.read();",
        "player..health()",
        "player.health(1,)",
    ],
)
def test_reader_rejects_forms_outside_the_v0_grammar(source: str) -> None:
    with pytest.raises(ReaderError):
        parse(source)


@pytest.mark.parametrize(
    "source",
    [
        "do.value()",
        "value.do()",
        "value.call(do)",
        "do <- value.call()",
    ],
)
def test_lowercase_do_is_reserved_everywhere(source: str) -> None:
    with pytest.raises(ReaderError):
        parse(source)


@pytest.mark.parametrize("source", ["Do.value()", "doer.value()", "value.call(Do)"])
def test_names_are_case_sensitive(source: str) -> None:
    assert isinstance(parse(source), ApplicationSyntax)


def test_reader_error_reports_the_source_location() -> None:
    source = "alpha.beta(\n  ?)"

    with pytest.raises(ReaderError) as caught:
        parse(source, uri="broken.grim")

    error = caught.value
    assert error.document.source_id == "broken.grim"
    assert error.offset == source.index("?")
    assert (error.line, error.column) == (2, 3)
    assert str(error).startswith("broken.grim:2:3:")


_FIRST_IDENTIFIER_CHARACTER = string.ascii_letters + "_"
_LATER_IDENTIFIER_CHARACTER = _FIRST_IDENTIFIER_CHARACTER + string.digits
_NAME = st.builds(
    lambda first, rest: first + rest,
    st.sampled_from(tuple(_FIRST_IDENTIFIER_CHARACTER)),
    st.text(alphabet=_LATER_IDENTIFIER_CHARACTER, max_size=8),
).filter(lambda name: name != "do")


@st.composite
def _application_text(draw: st.DrawFn) -> str:
    path = draw(st.lists(_NAME, min_size=2, max_size=4))
    arguments = draw(
        st.lists(
            st.one_of(_NAME, st.integers(min_value=0, max_value=10**12).map(str)),
            max_size=4,
        )
    )
    return f"{'.'.join(path)}({', '.join(arguments)})"


@st.composite
def _form_text(draw: st.DrawFn) -> str:
    application = draw(_application_text())
    form_kind = draw(st.sampled_from(("application", "action", "update", "action_update")))
    if form_kind == "application":
        return application
    if form_kind == "action":
        return f"do {application}"

    location = ".".join(draw(st.lists(_NAME, min_size=1, max_size=4)))
    if form_kind == "update":
        return f"{location} <- {application}"
    return f"{location} <- do {application}"


@given(_form_text())
@settings(max_examples=100)
def test_valid_forms_survive_parse_render_parse(source: str) -> None:
    canonical = render_syntax(parse(source))

    assert render_syntax(parse(canonical)) == canonical


@given(st.text(max_size=100))
@settings(max_examples=100)
def test_arbitrary_text_never_crashes_the_reader(source: str) -> None:
    with suppress(ReaderError):
        parse(source)
