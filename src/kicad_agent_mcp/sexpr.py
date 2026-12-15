"""Minimal, lossless-enough S-expression engine for KiCad files.

KiCad schematic / PCB / symbol / footprint files are S-expressions.
This module parses them into nested Python lists (strings for atoms,
``Q`` wrapper for quoted strings) and serializes them back in KiCad's
own pretty-printed style, so files we edit stay diff-friendly and open
cleanly in KiCad 8/9/10.

No third-party dependencies.
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Iterator, Optional


class Q(str):
    """A quoted string atom, e.g. ``"Device:R"``. Serialized with quotes."""


class SexprError(ValueError):
    pass


_TOKEN_RE = re.compile(r'\s*(?:(\()|(\))|("(?:[^"\\]|\\.)*")|([^\s()]+))')


def parse(text: str) -> list:
    """Parse the first top-level S-expression in *text*."""
    pos, n = 0, len(text)
    stack: list[list] = []
    root: Optional[list] = None
    while pos < n:
        m = _TOKEN_RE.match(text, pos)
        if not m:
            break
        pos = m.end()
        lparen, rparen, quoted, atom = m.groups()
        if lparen:
            node: list = []
            if stack:
                stack[-1].append(node)
            elif root is None:
                root = node
            else:
                raise SexprError("multiple top-level expressions")
            stack.append(node)
        elif rparen:
            if not stack:
                raise SexprError(f"unbalanced ')' at offset {pos}")
            stack.pop()
        else:
            if quoted is not None:
                value: Any = Q(_unescape(quoted[1:-1]))
            else:
                value = atom
            if stack:
                stack[-1].append(value)
            elif root is None:
                raise SexprError("atom outside any list")
    if stack:
        raise SexprError("unbalanced '(' — file is truncated or corrupt")
    if root is None:
        raise SexprError("empty file: no S-expression found")
    return root


def _unescape(s: str) -> str:
    return s.replace('\\"', '"').replace("\\\\", "\\").replace("\\n", "\n")


def _escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _atom(v: Any) -> str:
    if isinstance(v, Q):
        return f'"{_escape(str(v))}"'
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        # KiCad writes trimmed decimals: 1.27, 0, -2.54
        s = f"{v:.6f}".rstrip("0").rstrip(".")
        return s if s not in ("-0", "") else "0"
    return str(v)


# Nodes KiCad keeps on one line when short.
_INLINE_LIMIT = 110


def dumps(node: Any, indent: int = 0) -> str:
    """Serialize *node* in KiCad style (tab-indented, short nodes inline)."""
    if not isinstance(node, list):
        return _atom(node)
    flat = _flatten(node)
    if len(flat) <= _INLINE_LIMIT and not _has_deep(node):
        return flat
    pad = "\t" * indent
    child_pad = "\t" * (indent + 1)
    head, rest = node[0], node[1:]
    lines = [f"({_atom(head)}"]
    # Keep leading atoms on the head line, e.g. (property "Reference" "R1"
    while rest and not isinstance(rest[0], list):
        lines[0] += f" {_atom(rest[0])}"
        rest = rest[1:]
    for child in rest:
        lines.append(child_pad + dumps(child, indent + 1).replace("\n", "\n"))
    lines.append(pad + ")")
    return "\n".join(lines)


def _flatten(node: Any) -> str:
    if not isinstance(node, list):
        return _atom(node)
    return "(" + " ".join(_flatten(c) for c in node) + ")"


def _has_deep(node: list, depth: int = 0) -> bool:
    if depth > 2:
        return True
    return any(isinstance(c, list) and _has_deep(c, depth + 1) for c in node)


def dump_file(root: list) -> str:
    return dumps(root) + "\n"


# ---------------------------------------------------------------- helpers

def head(node: Any) -> Optional[str]:
    if isinstance(node, list) and node and isinstance(node[0], str):
        return str(node[0])
    return None


def children(node: list, name: str) -> list[list]:
    """Direct child lists of *node* whose head is *name*."""
    return [c for c in node if isinstance(c, list) and head(c) == name]


def child(node: list, name: str) -> Optional[list]:
    found = children(node, name)
    return found[0] if found else None


def walk(node: Any) -> Iterator[list]:
    """Yield every list node in the tree, depth-first."""
    if isinstance(node, list):
        yield node
        for c in node:
            yield from walk(c)


def find_all(node: Any, name: str) -> list[list]:
    return [n for n in walk(node) if head(n) == name]


def atoms(node: list) -> list:
    return [c for c in node[1:] if not isinstance(c, list)]


def num(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def at_xy(node: list) -> tuple[float, float, float]:
    """(at x y [angle]) of a node, zeros when absent."""
    at = child(node, "at")
    if not at or len(at) < 3:
        return (0.0, 0.0, 0.0)
    return (num(at[1]), num(at[2]), num(at[3]) if len(at) > 3 else 0.0)


def set_at(node: list, x: float, y: float, angle: Optional[float] = None) -> None:
    at = child(node, "at")
    if at is None:
        at = ["at", x, y]
        node.insert(1, at)
    else:
        at[1], at[2] = x, y
    if angle is not None:
        if len(at) > 3:
            at[3] = angle
        elif angle:
            at.append(angle)


def properties(node: list) -> dict[str, str]:
    """{name: value} from (property "Name" "Value" ...) children."""
    out: dict[str, str] = {}
    for p in children(node, "property"):
        if len(p) >= 3:
            out[str(p[1])] = str(p[2])
    return out


def set_property(node: list, name: str, value: str) -> bool:
    for p in children(node, "property"):
        if len(p) >= 3 and str(p[1]) == name:
            p[2] = Q(value)
            return True
    return False


def uuid_of(node: list) -> Optional[str]:
    u = child(node, "uuid")
    return str(u[1]) if u and len(u) > 1 else None


def validate(text: str) -> dict:
    try:
        root = parse(text)
    except SexprError as e:
        return {"valid": False, "error": str(e)}
    return {
        "valid": True,
        "root": head(root),
        "version": _version_of(root),
        "node_count": sum(1 for _ in walk(root)),
    }


def _version_of(root: list) -> Optional[str]:
    v = child(root, "version")
    return str(v[1]) if v and len(v) > 1 else None


def q(v: Any) -> Q:
    return Q(str(v))


def node(name: str, *items: Any) -> list:
    return [name, *items]
