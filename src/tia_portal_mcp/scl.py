"""Lightweight SCL sanity checks used by the mock compiler.

This is deliberately NOT a full SCL parser. It catches the structural
mistakes an LLM most often makes when generating blocks (missing block
terminator, unbalanced BEGIN/END, unterminated comments/strings) so the
mock compile step gives realistic, actionable feedback. The real compiler
is TIA Portal itself, reached through the Openness backend.
"""

from __future__ import annotations

import re

TERMINATORS = {
    "FB": "END_FUNCTION_BLOCK",
    "FC": "END_FUNCTION",
    "OB": "END_ORGANIZATION_BLOCK",
    "DB": "END_DATA_BLOCK",
}
OPENERS = {
    "FB": "FUNCTION_BLOCK",
    "FC": "FUNCTION",
    "OB": "ORGANIZATION_BLOCK",
    "DB": "DATA_BLOCK",
}


def _strip_comments_and_strings(source: str) -> str:
    source = re.sub(r"\(\*.*?\*\)", "", source, flags=re.S)
    source = re.sub(r"//[^\n]*", "", source)
    source = re.sub(r"'[^'\n]*'", "''", source)
    return source


def check_scl(name: str, block_type: str, source: str) -> list[dict]:
    """Return compile messages: [{severity, block, message, line?}]."""
    messages: list[dict] = []
    block_type = block_type.upper()

    def err(msg: str, line: int | None = None) -> None:
        m = {"severity": "error", "block": name, "message": msg}
        if line:
            m["line"] = line
        messages.append(m)

    def warn(msg: str) -> None:
        messages.append({"severity": "warning", "block": name, "message": msg})

    if not source.strip():
        err("Block source is empty.")
        return messages

    if source.count("(*") != source.count("*)"):
        err("Unterminated block comment (* ... *).")

    code = _strip_comments_and_strings(source)
    upper = code.upper()

    opener = OPENERS.get(block_type)
    terminator = TERMINATORS.get(block_type)
    if opener and not re.search(rf"\b{opener}\b", upper):
        err(f"Missing {opener} header for {block_type} block.")
    if terminator and terminator not in upper:
        err(f"Missing {terminator} at end of {block_type} block.")

    # BEGIN ... END balance (END_IF / END_FOR etc. contain END_ and are
    # counted separately so they do not mask a missing plain END).
    begins = len(re.findall(r"\bBEGIN\b", upper))
    # In SCL the block terminator (END_FUNCTION_BLOCK etc.) closes BEGIN;
    # a plain END; appears only in nested constructs.
    plain_ends = len(re.findall(r"\bEND\s*;", upper))
    if terminator and terminator in upper:
        plain_ends += 1
    if begins > plain_ends:
        err(f"Unbalanced BEGIN/END: {begins} BEGIN vs {plain_ends} END;.")
    elif plain_ends > begins and block_type in ("FB", "FC", "OB"):
        warn("More END; than BEGIN; check for a stray END;.")

    for kw in ("IF", "FOR", "WHILE", "CASE", "REPEAT"):
        opens = len(re.findall(rf"\b{kw}\b", upper))
        closes = len(re.findall(rf"\bEND_{kw}\b", upper))
        if kw == "REPEAT":
            closes = len(re.findall(r"\bUNTIL\b", upper))
        if opens > closes:
            err(f"{opens - closes} unclosed {kw} statement(s), missing END_{kw}.")

    if block_type in ("FB", "FC", "OB") and "BEGIN" not in upper:
        warn("No BEGIN section; block has no executable code.")

    # Lines that look like assignments but lack a semicolon (heuristic).
    for i, line in enumerate(code.splitlines(), start=1):
        s = line.strip()
        if (":=" in s and not s.endswith(";") and not s.endswith(":=")
                and not s.startswith("{")):  # block attribute line
            err(f"Assignment missing ';' at end of line: {s[:60]}", line=i)

    return messages
