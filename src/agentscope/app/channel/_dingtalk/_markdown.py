# -*- coding: utf-8 -*-
"""DingTalk Markdown helpers.

DingTalk robot Markdown reliably renders lists, but tables are a poor
fit for the narrow IM bubble. Outbound replies therefore rewrite GitHub
tables into field lists, put field values on their own line, and shorten
bare URLs before they are sent.
"""
from __future__ import annotations

import re

_SEPARATOR_CELL = re.compile(r"^:?-{3,}:?$")
_INDEX_HEADERS = frozenset({"序号", "#", "no", "no.", "index"})
_BARE_URL = re.compile(r"(?<!\]\()https?://[^\s<>\]]+")
_MARKDOWN_URL = re.compile(r"\[[^\]]*\]\((https?://[^)\s]+)\)")
_TRAILING_URL_PUNCT = ".,;:!?。，；：！？、"
_FIELD_LINE = re.compile(
    r"^(?P<indent>\s*)"
    r"(?P<marker>(?:[-*]|\d+\.)\s+)?"
    r"(?P<prefix>(?:[^\s*]{1,4}\s+)?)"
    r"\*\*(?P<label>[^*]+)\*\*"
    r"[：:]"
    r"(?P<value>.*)$",
)


def first_http_url(text: str) -> str | None:
    """Return the first HTTP(S) URL in Markdown or plain text."""
    if not text:
        return None
    markdown = _MARKDOWN_URL.search(text)
    if markdown:
        return markdown.group(1)
    bare = _BARE_URL.search(text)
    if bare:
        return bare.group(0).rstrip(_TRAILING_URL_PUNCT) or None
    return None


def format_dingtalk_markdown(text: str) -> str:
    """Rewrite Markdown so DingTalk cards and bubbles stay readable.

    Complete tables become lists. Field values move onto the next line,
    and bare URLs become short links. Incomplete trailing tables are
    left unchanged.

    Args:
        text (`str`):
            The Markdown body about to be sent to DingTalk.

    Returns:
        `str`:
            The rewritten Markdown.
    """
    if not text:
        return text

    lines = text.splitlines()
    output: list[str] = []
    index = 0
    while index < len(lines):
        table, next_index = _read_table(lines, index)
        if table is None:
            output.append(lines[index])
            index += 1
            continue
        output.extend(_table_to_list(table))
        index = next_index
    rewritten = _reflow_fields("\n".join(output))
    if text.endswith("\n"):
        rewritten += "\n"
    return rewritten


def _read_table(
    lines: list[str],
    start: int,
) -> tuple[list[list[str]] | None, int]:
    """Return a complete table starting at ``start``, if one exists."""
    if start + 2 >= len(lines):
        return None, start
    header = _split_row(lines[start])
    separator = _split_row(lines[start + 1])
    if not header or not _is_separator(separator, len(header)):
        return None, start

    rows = [header]
    index = start + 2
    while index < len(lines):
        row = _split_row(lines[index])
        if not row:
            break
        rows.append(_pad_row(row, len(header)))
        index += 1
    if len(rows) < 2:
        return None, start
    return rows, index


def _split_row(line: str) -> list[str]:
    """Split a Markdown table row into cells.

    Returns an empty list when ``line`` is not a table row.
    """
    stripped = line.strip()
    if "|" not in stripped:
        return []
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    cells: list[str] = []
    current: list[str] = []
    escaped = False
    for char in stripped:
        if escaped:
            current.append(char)
            escaped = False
            continue
        if char == "\\":
            escaped = True
            continue
        if char == "|":
            cells.append("".join(current).strip())
            current = []
            continue
        current.append(char)
    if escaped:
        current.append("\\")
    cells.append("".join(current).strip())
    return cells if len(cells) >= 2 else []


def _is_separator(cells: list[str], width: int) -> bool:
    """Return whether ``cells`` is a Markdown table separator row."""
    if len(cells) != width:
        return False
    return all(_SEPARATOR_CELL.match(cell.replace(" ", "")) for cell in cells)


def _pad_row(row: list[str], width: int) -> list[str]:
    """Pad or trim ``row`` to the header width."""
    if len(row) < width:
        return row + [""] * (width - len(row))
    return row[:width]


def _table_to_list(rows: list[list[str]]) -> list[str]:
    """Convert a parsed table into a Markdown list."""
    header, *body = rows
    if len(header) == 2:
        return [
            f"- **{row[0] or header[0]}**：{row[1]}"
            for row in body
        ]
    return _multi_column_list(header, body)


def _multi_column_list(
    header: list[str],
    body: list[list[str]],
) -> list[str]:
    """Convert a wide table into numbered items with field bullets."""
    index_first = header[0].strip().lower() in _INDEX_HEADERS
    title_index = 1 if index_first and len(header) > 1 else 0
    lines: list[str] = []
    for offset, row in enumerate(body, start=1):
        number = row[0] if index_first and row[0] else str(offset)
        title = row[title_index] or header[title_index]
        lines.append(f"{number}. **{title}**")
        for column, heading in enumerate(header):
            if column in {0, title_index} and (index_first or column == 0):
                continue
            value = row[column]
            if not heading and not value:
                continue
            lines.append(f"    - **{heading}**：{value}")
    return lines


def _reflow_fields(text: str) -> str:
    """Put field values on the next line and shorten bare URLs."""
    output: list[str] = []
    previous_field = False
    for line in text.splitlines():
        field = _FIELD_LINE.match(line)
        if field is None:
            if previous_field and line.strip() and output and output[-1] != "":
                output.append("")
            output.append(_link_bare_urls(line))
            previous_field = False
            continue
        if previous_field and output and output[-1] != "":
            output.append("")
        indent = field.group("indent")
        marker = field.group("marker") or ""
        prefix = field.group("prefix") or ""
        label = field.group("label")
        value = _link_bare_urls(field.group("value").strip())
        output.append(f"{indent}{marker}{prefix}**{label}**")
        if value:
            output.append(f"{indent}{'  ' if marker else ''}{value}")
        previous_field = True
    rewritten = "\n".join(output)
    return rewritten


def _link_bare_urls(text: str) -> str:
    """Replace bare URLs with a short Markdown link."""

    def _replace(match: re.Match[str]) -> str:
        raw = match.group(0)
        url = raw.rstrip(_TRAILING_URL_PUNCT)
        trailing = raw[len(url) :]
        if not url:
            return raw
        return f"[打开链接]({url}){trailing}"

    return _BARE_URL.sub(_replace, text)
