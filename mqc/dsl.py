"""Declarative `.mq` language specification parser and serializer.

Format example:
    # Comment lines start with '#'
    id            = "lua"
    name          = "Lua 5.4.8"
    ext           = ".lua"
    guest         = "lua"
    args          = []
    selector_mode = "argv"   # "argv" | "stdin"
    category      = "core"
    prefix        = 'local P="'
    suffix        = "\"\n"
    body <<<MQ
    local t=(arg[1] and arg[1]~="") and arg[1] or "{{SELF}}"
    ...
    MQ

Double-quoted strings are parsed as JSON strings (supporting \\n, \\", \\\\).
Single-quoted strings are literal raw strings (no escape processing).
Fenced blocks `key <<<TAG ... TAG` preserve exact text; `body` defaults to
including a single trailing newline unless `trailing_nl = false` is set.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

ID_RE = re.compile(r"^[0-9a-z]+$")
VALID_SELECTOR_MODES = {"argv", "stdin", "env"}
BLOCK_START_RE = re.compile(r"^([a-z_][a-z0-9_]*)\s*<<<([A-Za-z0-9_]+)\s*$")
KV_RE = re.compile(r"^([a-z_][a-z0-9_]*)\s*=\s*(.*)$")


@dataclass(frozen=True)
class LanguageSpec:
    id: str
    name: str
    ext: str
    guest: str
    args: tuple[str, ...]
    selector_mode: str
    prefix: str
    suffix: str
    body: str
    category: str = "core"
    notes: str = ""
    source_path: str | None = None
    extra: dict[str, object] = field(default_factory=dict)

    def resolve_body(self) -> str:
        """Substitute `{{SELF}}` placeholder with this language's selector id."""
        return self.body.replace("{{SELF}}", self.id)

    def to_dict(self) -> dict[str, object]:
        d: dict[str, object] = {
            "id": self.id,
            "name": self.name,
            "ext": self.ext,
            "guest": self.guest,
            "args": list(self.args),
            "selector_mode": self.selector_mode,
            "prefix": self.prefix,
            "suffix": self.suffix,
            "body": self.body,
            "category": self.category,
        }
        if self.notes:
            d["notes"] = self.notes
        if self.extra:
            d["extra"] = dict(self.extra)
        return d


def _strip_inline_comment(value: str) -> str:
    """Strip trailing `# comment` outside quotes."""
    in_dq = False
    in_sq = False
    esc = False
    for i, ch in enumerate(value):
        if esc:
            esc = False
            continue
        if in_dq:
            if ch == "\\":
                esc = True
            elif ch == '"':
                in_dq = False
        elif in_sq:
            if ch == "'":
                in_sq = False
        else:
            if ch == '"':
                in_dq = True
            elif ch == "'":
                in_sq = True
            elif ch == "#":
                return value[:i].rstrip()
    return value.rstrip()


def _parse_value(raw: str, line_no: int) -> object:
    val = _strip_inline_comment(raw.strip())
    if not val:
        raise ValueError(f"Line {line_no}: empty value")
    if val.startswith("'"):
        if not val.endswith("'") or len(val) < 2:
            raise ValueError(f"Line {line_no}: unterminated single-quoted string")
        return val[1:-1]
    if val.startswith('"') or val.startswith("[") or val.startswith("{"):
        return json.loads(val)
    if val == "true":
        return True
    if val == "false":
        return False
    if re.fullmatch(r"-?\d+", val):
        return int(val)
    raise ValueError(f"Line {line_no}: invalid value syntax: {val!r}")


def parse_spec(text: str, source_path: str | None = None) -> LanguageSpec:
    """Parse `.mq` spec text into a validated `LanguageSpec`."""
    lines = text.splitlines()
    data: dict[str, object] = {}
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue

        bm = BLOCK_START_RE.match(stripped)
        if bm:
            key, tag = bm.group(1), bm.group(2)
            block_lines: list[str] = []
            i += 1
            found = False
            while i < len(lines):
                if lines[i].strip() == tag:
                    found = True
                    break
                block_lines.append(lines[i])
                i += 1
            if not found:
                raise ValueError(
                    f"{source_path or '<string>'}: unterminated block <<<{tag} for {key!r}"
                )
            data[key] = "\n".join(block_lines)
            i += 1
            continue

        km = KV_RE.match(stripped)
        if not km:
            raise ValueError(f"{source_path or '<string>'}:{i + 1}: cannot parse {line!r}")
        key, raw_val = km.group(1), km.group(2)
        data[key] = _parse_value(raw_val, i + 1)
        i += 1

    required = ("id", "name", "ext", "guest", "prefix", "suffix", "body")
    missing = [k for k in required if k not in data]
    if missing:
        raise ValueError(f"{source_path or '<string>'}: missing required fields: {missing}")

    spec_id = str(data["id"])
    if not ID_RE.match(spec_id):
        raise ValueError(
            f"{source_path or '<string>'}: id {spec_id!r} must match {ID_RE.pattern}"
        )

    selector_mode = str(data.get("selector_mode", "argv"))
    if selector_mode not in VALID_SELECTOR_MODES:
        raise ValueError(
            f"{source_path or '<string>'}: selector_mode {selector_mode!r} not in {VALID_SELECTOR_MODES}"
        )

    trailing_nl = bool(data.get("trailing_nl", True))
    body = str(data["body"])
    if trailing_nl and not body.endswith("\n"):
        body += "\n"

    raw_args = data.get("args", [])
    if not isinstance(raw_args, list):
        raise ValueError(f"{source_path or '<string>'}: args must be a list")

    known = {
        "id",
        "name",
        "ext",
        "guest",
        "args",
        "selector_mode",
        "prefix",
        "suffix",
        "body",
        "trailing_nl",
        "category",
        "notes",
    }
    extra = {k: v for k, v in data.items() if k not in known}

    return LanguageSpec(
        id=spec_id,
        name=str(data["name"]),
        ext=str(data["ext"]),
        guest=str(data["guest"]),
        args=tuple(str(a) for a in raw_args),
        selector_mode=selector_mode,
        prefix=str(data["prefix"]),
        suffix=str(data["suffix"]),
        body=body,
        category=str(data.get("category", "core")),
        notes=str(data.get("notes", "")),
        source_path=source_path,
        extra=extra,
    )


def format_spec(spec: LanguageSpec) -> str:
    """Serialize a `LanguageSpec` back to canonical `.mq` format."""
    body_text = spec.body[:-1] if spec.body.endswith("\n") else spec.body
    trailing_nl = spec.body.endswith("\n")
    lines = [
        f'id            = {json.dumps(spec.id)}',
        f'name          = {json.dumps(spec.name)}',
        f'ext           = {json.dumps(spec.ext)}',
        f'guest         = {json.dumps(spec.guest)}',
        f'args          = {json.dumps(list(spec.args))}',
        f'selector_mode = {json.dumps(spec.selector_mode)}',
        f'category      = {json.dumps(spec.category)}',
    ]
    if spec.notes:
        lines.append(f'notes         = {json.dumps(spec.notes)}')
    lines.extend([
        f'prefix        = {json.dumps(spec.prefix)}',
        f'suffix        = {json.dumps(spec.suffix)}',
        f'trailing_nl   = {"true" if trailing_nl else "false"}',
        'body <<<MQ',
        body_text,
        'MQ',
        '',
    ])
    return "\n".join(lines)


def load_spec(path: str | Path) -> LanguageSpec:
    p = Path(path)
    return parse_spec(p.read_text(encoding="utf-8"), source_path=str(p))


def load_specs(paths: list[str | Path]) -> list[LanguageSpec]:
    return [load_spec(p) for p in paths]
