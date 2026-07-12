"""Context-free reader and canonical printer for the Grimoire V0 grammar."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, cast

import pyparsing as pp

from grimoire.model import (
    ActionSyntax,
    ApplicationSyntax,
    FormSyntax,
    IntegerSyntax,
    Name,
    NameSyntax,
    PathSyntax,
    SourceDocument,
    SourcePosition,
    SourceSpan,
    UpdateSyntax,
)

_IDENTIFIER_PATTERN: Final = r"[A-Za-z_][A-Za-z0-9_]*"
_UNSIGNED_INTEGER_PATTERN: Final = r"[0-9]+"
_DEFAULT_URI: Final = "<input>"


class ReaderError(ValueError):
    """A source-located failure to read one V0 form."""

    __slots__ = ("column", "document", "line", "message", "offset")

    document: SourceDocument
    offset: int
    line: int
    column: int
    message: str

    def __init__(self, *, document: SourceDocument, offset: int, message: str) -> None:
        bounded_offset = max(0, min(offset, len(document.text)))
        position = _source_position(document.text, bounded_offset)
        self.document = document
        self.offset = bounded_offset
        self.line = position.line
        self.column = position.column
        self.message = message
        super().__init__(f"{document.source_id}:{self.line}:{self.column}: {message}")


@dataclass(frozen=True, slots=True)
class _NameNode:
    text: str
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class _IntegerNode:
    value: int
    text: str
    start: int
    end: int


type _ArgumentNode = _NameNode | _IntegerNode


@dataclass(frozen=True, slots=True)
class _PathNode:
    root: _NameNode
    segments: tuple[_NameNode, ...]
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class _ApplicationNode:
    path: _PathNode
    arguments: tuple[_ArgumentNode, ...]
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class _ActionNode:
    application: _ApplicationNode
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class _UpdateNode:
    target: _PathNode
    value: _ApplicationNode | _ActionNode
    start: int
    end: int


type _FormNode = _ApplicationNode | _ActionNode | _UpdateNode


def _located_parts(tokens: pp.ParseResults) -> tuple[int, pp.ParseResults, int]:
    """Unpack the stable positional shape produced by ``pyparsing.Located``."""

    return (
        cast(int, tokens[0]),
        cast(pp.ParseResults, tokens[1]),
        cast(int, tokens[2]),
    )


def _decimal_value(text: str) -> int:
    """Convert an unsigned decimal without Python's string-to-int digit cap."""

    value = 0
    for character in text:
        value = value * 10 + (ord(character) - ord("0"))
    return value


def _build_parser() -> pp.ParserElement:
    reserved_do = pp.Keyword("do")

    identifier_text = ~reserved_do + pp.Regex(_IDENTIFIER_PATTERN)
    located_identifier = pp.Located(identifier_text)

    def make_name(_source: str, _location: int, tokens: pp.ParseResults) -> _NameNode:
        start, values, end = _located_parts(tokens)
        return _NameNode(text=cast(str, values[0]), start=start, end=end)

    identifier = located_identifier.set_parse_action(make_name)

    located_integer = pp.Located(pp.Regex(_UNSIGNED_INTEGER_PATTERN))

    def make_integer(_source: str, _location: int, tokens: pp.ParseResults) -> _IntegerNode:
        start, values, end = _located_parts(tokens)
        text = cast(str, values[0])
        return _IntegerNode(
            value=_decimal_value(text),
            text=text,
            start=start,
            end=end,
        )

    unsigned_integer = located_integer.set_parse_action(make_integer)
    argument = unsigned_integer | identifier

    dot = pp.Suppress(".")
    located_call_path = pp.Located(identifier + pp.OneOrMore(dot + identifier))

    def make_path(_source: str, _location: int, tokens: pp.ParseResults) -> _PathNode:
        start, values, end = _located_parts(tokens)
        names = tuple(cast(_NameNode, value) for value in values)
        return _PathNode(root=names[0], segments=names[1:], start=start, end=end)

    call_path = located_call_path.set_parse_action(make_path)

    located_location = pp.Located(identifier + pp.ZeroOrMore(dot + identifier))
    location = located_location.set_parse_action(make_path)

    left_parenthesis = pp.Suppress("(")
    right_parenthesis = pp.Suppress(")")
    arguments = pp.Optional(pp.DelimitedList(argument))
    located_application = pp.Located(call_path + left_parenthesis + arguments + right_parenthesis)

    def make_application(_source: str, _location: int, tokens: pp.ParseResults) -> _ApplicationNode:
        start, values, end = _located_parts(tokens)
        return _ApplicationNode(
            path=cast(_PathNode, values[0]),
            arguments=tuple(cast(_ArgumentNode, value) for value in values[1:]),
            start=start,
            end=end,
        )

    application = located_application.set_parse_action(make_application)

    located_action = pp.Located(pp.Suppress(reserved_do) + application)

    def make_action(_source: str, _location: int, tokens: pp.ParseResults) -> _ActionNode:
        start, values, end = _located_parts(tokens)
        return _ActionNode(
            application=cast(_ApplicationNode, values[0]),
            start=start,
            end=end,
        )

    action = located_action.set_parse_action(make_action)

    located_update = pp.Located(location + pp.Suppress("<-") + (action | application))

    def make_update(_source: str, _location: int, tokens: pp.ParseResults) -> _UpdateNode:
        start, values, end = _located_parts(tokens)
        return _UpdateNode(
            target=cast(_PathNode, values[0]),
            value=cast(_ApplicationNode | _ActionNode, values[1]),
            start=start,
            end=end,
        )

    update = located_update.set_parse_action(make_update)
    form = update | action | application
    return pp.StringStart() + form + pp.StringEnd()


_FORM_PARSER: Final = _build_parser()


def _source_position(text: str, offset: int) -> SourcePosition:
    line = text.count("\n", 0, offset) + 1
    line_start = text.rfind("\n", 0, offset) + 1
    return SourcePosition(offset=offset, line=line, column=offset - line_start + 1)


def _source_span(document: SourceDocument, start: int, end: int) -> SourceSpan:
    return SourceSpan(
        source_id=document.source_id,
        start=_source_position(document.text, start),
        end=_source_position(document.text, end),
    )


def _name_syntax(node: _NameNode, document: SourceDocument) -> NameSyntax:
    return NameSyntax(
        name=Name(text=node.text),
        span=_source_span(document, node.start, node.end),
    )


def _integer_syntax(node: _IntegerNode, document: SourceDocument) -> IntegerSyntax:
    return IntegerSyntax(
        value=node.value,
        text=node.text,
        span=_source_span(document, node.start, node.end),
    )


def _path_syntax(node: _PathNode, document: SourceDocument) -> PathSyntax:
    return PathSyntax(
        segments=(
            _name_syntax(node.root, document),
            *(_name_syntax(segment, document) for segment in node.segments),
        ),
        span=_source_span(document, node.start, node.end),
    )


def _application_syntax(node: _ApplicationNode, document: SourceDocument) -> ApplicationSyntax:
    arguments = tuple(
        _name_syntax(argument, document)
        if isinstance(argument, _NameNode)
        else _integer_syntax(argument, document)
        for argument in node.arguments
    )
    return ApplicationSyntax(
        path=_path_syntax(node.path, document),
        arguments=arguments,
        span=_source_span(document, node.start, node.end),
    )


def _form_syntax(node: _FormNode, document: SourceDocument) -> FormSyntax:
    if isinstance(node, _ApplicationNode):
        return _application_syntax(node, document)
    if isinstance(node, _ActionNode):
        return ActionSyntax(
            application=_application_syntax(node.application, document),
            span=_source_span(document, node.start, node.end),
        )
    return UpdateSyntax(
        location=_path_syntax(node.target, document),
        value=(
            ActionSyntax(
                application=_application_syntax(node.value.application, document),
                span=_source_span(document, node.value.start, node.value.end),
            )
            if isinstance(node.value, _ActionNode)
            else _application_syntax(node.value, document)
        ),
        span=_source_span(document, node.start, node.end),
    )


def parse_source(document: SourceDocument) -> FormSyntax:
    """Parse exactly one V0 form from ``document`` without consulting a context."""

    try:
        results = _FORM_PARSER.parse_string(document.text, parse_all=True)
    except pp.ParseBaseException as error:
        raise ReaderError(
            document=document,
            offset=error.loc,
            message=error.msg,
        ) from None

    return _form_syntax(cast(_FormNode, results[0]), document)


def parse(text: str, *, uri: str = _DEFAULT_URI) -> FormSyntax:
    """Convenience wrapper that constructs a source document before parsing."""

    return parse_source(SourceDocument(source_id=uri, text=text))


def render_name(syntax: NameSyntax) -> str:
    """Render a V0 name canonically."""

    return syntax.name.text


def render_path(syntax: PathSyntax) -> str:
    """Render a V0 path canonically."""

    return ".".join(render_name(segment) for segment in syntax.segments)


def render_application(syntax: ApplicationSyntax) -> str:
    """Render a V0 application canonically."""

    rendered_arguments = ", ".join(
        render_name(argument) if isinstance(argument, NameSyntax) else str(argument.value)
        for argument in syntax.arguments
    )
    return f"{render_path(syntax.path)}({rendered_arguments})"


def render_syntax(syntax: FormSyntax) -> str:
    """Render one syntax form using the unique V0 spacing convention."""

    if isinstance(syntax, ApplicationSyntax):
        return render_application(syntax)
    if isinstance(syntax, ActionSyntax):
        return f"do {render_application(syntax.application)}"
    rendered_value = (
        f"do {render_application(syntax.value.application)}"
        if isinstance(syntax.value, ActionSyntax)
        else render_application(syntax.value)
    )
    return f"{render_path(syntax.location)} <- {rendered_value}"


# A short spelling is useful at call sites; ``render_syntax`` remains the explicit API.
render = render_syntax

__all__ = [
    "ReaderError",
    "parse",
    "parse_source",
    "render",
    "render_application",
    "render_name",
    "render_path",
    "render_syntax",
]
