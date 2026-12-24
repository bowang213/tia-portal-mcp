"""Lightweight SCL sanity checks used by the mock compiler.

This is deliberately NOT a full SCL parser. It catches the structural
mistakes an LLM most often makes when generating blocks (missing block
terminator, unbalanced BEGIN/END, unterminated comments/strings) so the
mock compile step gives realistic, actionable feedback. The real compiler
is TIA Portal itself, reached through the Openness backend.

The source is lexed in a single pass first: line comments, *nested* block
comments, and string literals (with '' as an escaped quote) are blanked
out while preserving newlines, so keywords inside comments/strings never
count and line numbers stay accurate.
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

# Lines starting with these are control headers, not assignments, even
# though FOR/WHILE headers contain ':='.
_CONTROL_HEADER = re.compile(
    r"^(FOR|WHILE|IF|ELSIF|UNTIL|CASE|REPEAT)\b", re.IGNORECASE)
# A line ending in one of these continues on the next line.
_CONTINUATION_END = (
    ":=", "+", "-", "*", "/", "=", "<", ">", ",", "(", "[", "AND", "OR",
    "XOR", "MOD", "DIV", "NOT",
)
# A following line starting with one of these continues the previous line.
_CONTINUATION_START = (":=", "+", "-", "*", "/", ",", ")", "]", ".",
                       "AND", "OR", "XOR")


def _lex(source: str) -> tuple[str, list[str]]:
    """Blank comments/strings, preserving newlines. Return (code, problems)."""
    out: list[str] = []
    problems: list[str] = []
    i, n = 0, len(source)
    while i < n:
        two = source[i:i + 2]
        if two == "//":  # line comment
            while i < n and source[i] != "\n":
                out.append(" ")
                i += 1
        elif two == "(*":  # block comment, may nest in SCL
            depth = 0
            start_line = source.count("\n", 0, i) + 1
            while i < n:
                if source[i:i + 2] == "(*":
                    depth += 1
                    out.append("  ")
                    i += 2
                elif source[i:i + 2] == "*)":
                    depth -= 1
                    out.append("  ")
                    i += 2
                    if depth == 0:
                        break
                else:
                    out.append("\n" if source[i] == "\n" else " ")
                    i += 1
            if depth > 0:
                problems.append(
                    f"Unterminated block comment (* ... *) from line {start_line}.")
        elif source[i] == "'":  # string literal; '' is an escaped quote
            start_line = source.count("\n", 0, i) + 1
            out.append("''")
            i += 1
            closed = False
            while i < n:
                if source[i] == "'":
                    if source[i:i + 2] == "''":
                        i += 2
                        continue
                    i += 1
                    closed = True
                    break
                if source[i] == "\n":
                    break
                i += 1
            if not closed:
                problems.append(f"Unterminated string literal on line {start_line}.")
        else:
            out.append(source[i])
            i += 1
    return "".join(out), problems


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

    code, problems = _lex(source)
    for problem in problems:
        err(problem)
    upper = code.upper()

    opener = OPENERS.get(block_type)
    terminator = TERMINATORS.get(block_type)
    if opener and not re.search(rf"\b{opener}\b", upper):
        err(f"Missing {opener} header for {block_type} block.")
    has_terminator = bool(terminator and terminator in upper)
    if terminator and not has_terminator:
        err(f"Missing {terminator} at end of {block_type} block.")

    # BEGIN ... terminator balance. In SCL the block terminator closes the
    # BEGIN section; a plain END; is not expected at block level.
    begins = len(re.findall(r"\bBEGIN\b", upper))
    plain_ends = len(re.findall(r"\bEND\s*;", upper))
    if begins and not has_terminator and plain_ends < begins:
        err(f"Unbalanced BEGIN/END: {begins} BEGIN vs {plain_ends} END;.")
    if plain_ends and block_type in ("FB", "FC", "OB"):
        warn("Plain END; at block level; SCL closes BEGIN with the block "
             "terminator (END_FUNCTION_BLOCK etc.), check for a stray END;.")
    if block_type in ("FB", "FC", "OB") and not begins:
        warn("No BEGIN section; block has no executable code.")

    for kw in ("IF", "FOR", "WHILE", "CASE", "REPEAT"):
        opens = len(re.findall(rf"\b{kw}\b", upper))
        closes = len(re.findall(rf"\bEND_{kw}\b", upper))
        if opens > closes:
            err(f"{opens - closes} unclosed {kw} statement(s), missing END_{kw}.")
        elif closes > opens:
            err(f"{closes - opens} stray END_{kw} without matching {kw}.")

    _check_assignment_semicolons(code, err)
    return messages


def _check_assignment_semicolons(code: str, err) -> None:
    """Flag assignment lines missing ';', tolerating multi-line statements.

    A line is a continuation (not flagged) when brackets are still open,
    it ends with an operator/comma/keyword, the next line starts with a
    continuation token, or it is a control-flow header (FOR ... := ...).
    """
    lines = code.splitlines()
    depth = 0  # ()/[] nesting at end of previous line
    for i, line in enumerate(lines):
        s = line.strip()
        line_depth = depth
        depth += s.count("(") + s.count("[") - s.count(")") - s.count("]")
        depth = max(depth, 0)
        if ":=" not in s or s.endswith(";") or s.startswith("{"):
            continue  # no assignment, terminated, or block attribute line
        if _CONTROL_HEADER.match(s):
            continue
        if line_depth > 0 or depth > 0:
            continue  # inside a multi-line call / array literal
        upper_s = s.upper()
        if any(upper_s.endswith(tok) for tok in _CONTINUATION_END
               if not tok.isalpha()):
            continue
        if re.search(r"\b(AND|OR|XOR|MOD|DIV|NOT)$", upper_s):
            continue
        nxt = ""
        for following in lines[i + 1:]:
            if following.strip():
                nxt = following.strip()
                break
        if nxt.startswith(tuple(t for t in _CONTINUATION_START
                                if not t.isalpha())):
            continue
        if re.match(r"(AND|OR|XOR)\b", nxt.upper()):
            continue
        err(f"Assignment missing ';' at end of line: {s[:60]}", line=i + 1)
