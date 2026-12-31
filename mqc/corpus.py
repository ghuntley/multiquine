"""Honest 9,502-language Blood Ouroboros corpus classifier for `mqc`.

Reads Blood Ouroboros `manifest.json` and `/tools/*` interpreters strictly read-only,
and classifies EVERY single one of the 9,502 languages into:

  - Tier A — Verified K_N Multiquine Nodes
      Compiled via `mqc`, using a single shared pure-ASCII `[0-9a-z:,]` payload `P`,
      branching on a short selector (`argv[1]` or short `stdin` line <= 20 chars),
      and verified byte-exact by SHA-256 in Wasmer 7.6.0.

  - Tier B — Relay-Only / Non-Selector Corpus Languages
      Honest breakdown of languages that cannot act as K_N selector-branched nodes
      under their runner (e.g. `/tools/*` runners consuming all of `stdin` as program
      source with no separate selector channel, standalone stdin-only Wasm builds,
      `bc` lacking string indexing for shared `P`, or custom/multi-language Wasm guests
      not bundled in `multiquine/runtimes/`). All remain reachable via the 9,502 Blood
      Ouroboros quine relay.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

BLOOD_ROOT = Path(
    "/Users/ghuntley/Documents/Codex/2026-12-27/goal-continue-blood-ouroboros-retrieve-blood"
)
DEFAULT_MANIFEST = BLOOD_ROOT / "web" / "dist" / "data" / "manifest.json"
DEFAULT_TOOLS_DIR = BLOOD_ROOT / "work" / "surge" / "plus" / "tools"

# Exact manifest.json ID -> mqc spec ID for verified Tier A nodes
TIER_A_MANIFEST_MAP: dict[str, str] = {
    "lua": "lua",
    "js": "js",
    "ruby": "rb",
    "php": "php",
    "python": "py",
    "pyon": "pyon",
    "recordlang": "recordlang",
}

CORE_BROWSER_IDS = {"lua", "js", "rb", "php", "py"}

# Included extra standalone Wasm runtimes in multiquine/runtimes/
EXTRA_BUNDLED_GUESTS = {
    "bc",
    "janet",
    "wren",
    "berry",
    "squirrel",
    "tcl",
    "basic",
    "bracmat",
    "bloodc",
}

FILE_ARG_PAT = re.compile(
    r"open\s*\(\s*sys\.argv\[|Path\s*\(\s*sys\.argv\[|std\.loadFile\s*\(\s*scriptArgs\[|"
    r"File\.read\s*\(\s*ARGV\[|io\.open\s*\(\s*arg\[|dofile\s*\(\s*arg\[|loadfile\s*\(\s*arg\["
)
READ_ALL_STDIN_PAT = re.compile(
    r"sys\.stdin(\.buffer)?\.read\(\)|std\.in\.readAsString\(\)|STDIN\.read|ARGF\.read|"
    r"io\.read\([\"\x27]\*a|io\.stdin:read\("
)
PRINT_ONLY_DESC_PAT = re.compile(
    r"\b(print-only|output-only|literal output|hello world|no loops|no branching|stack printer)\b",
    re.I,
)

# Concise human explanations for each Tier B subcategory
TIER_B_DESCRIPTIONS = {
    "hosted_stdin_program_only": (
        "Python / QuickJS / Ruby / Lua /tools/* runners that consume all of stdin as program source "
        "with no separate argv[1] or stdin selector channel."
    ),
    "hosted_stdin_line_or_other": (
        "Python / QuickJS / Ruby / Lua /tools/* runners using line-based stdin or non-file-arg CLI "
        "wrappers without a dual program+selector channel."
    ),
    "hosted_file_arg_unsuitable": (
        "File-arg runners inspected individually and excluded (e.g. tuvars has only 2 floats and no "
        "string variables; exampl reads program from stdin and data from argv[1]; tailor uses argv[2] "
        "as a debug flag; exp66000a lacks a selector input stream)."
    ),
    "standalone_wasm_stdin_or_no_str_index": (
        "Bundled standalone Wasm guests in runtimes/ where the Blood Ouroboros build reads program "
        "source from stdin without argv[1], or (bc 7.2.0) supports file+read() but lacks string "
        "indexing to parse the shared [0-9a-z:,] payload P without duplication."
    ),
    "custom_or_multi_wasm_guests": (
        "Other custom, compiled, or multi-language Wasm guest binaries (e.g. goteam*, teamrust*, "
        "govm, clang, morego, pascal, worldfortran) not bundled in multiquine/runtimes/."
    ),
    "hosted_print_only_or_unreadable": (
        "Hosted runners described as print-only / output-only subsets or whose tool script could not be read."
    ),
}


def sanitize_upper_ascii(text: str) -> str:
    out = re.sub(r"[^A-Za-z0-9 +\-_.()/]", "", text).strip().upper()
    return out or "UNKNOWN"


def classify_corpus(
    *,
    manifest_path: Path = DEFAULT_MANIFEST,
    tools_dir: Path = DEFAULT_TOOLS_DIR,
) -> dict[str, object]:
    """Classify all 9,502 Blood Ouroboros languages honestly into Tier A and Tier B."""
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    stages = data["stages"]

    tier_a_entries: list[dict[str, object]] = []
    tier_b_counts: Counter[str] = Counter()
    tier_b_by_guest: Counter[str] = Counter()
    tier_b_examples: dict[str, list[dict[str, str]]] = {}

    def record_b(cat: str, sid: str, name: str, guest: str, reason: str) -> None:
        tier_b_counts[cat] += 1
        tier_b_by_guest[guest] += 1
        ex = tier_b_examples.setdefault(cat, [])
        if len(ex) < 8:
            ex.append({"id": sid, "name": name, "guest": guest, "reason": reason})

    for s in stages:
        sid, name, guest, args, desc, ref, grp = s
        if sid in TIER_A_MANIFEST_MAP:
            mq_id = TIER_A_MANIFEST_MAP[sid]
            tier_a_entries.append({
                "manifestId": sid,
                "id": mq_id,
                "name": name,
                "guest": guest,
                "args": args,
                "tier": "A",
                "coreBrowser": mq_id in CORE_BROWSER_IDS,
                "selectorMode": "argv" if mq_id in CORE_BROWSER_IDS else "stdin",
                "description": desc,
                "ref": ref,
                "group": grp,
            })
            continue

        if guest in ("python", "qjs", "ruby", "lua", "php"):
            script = next((a for a in args if a.startswith("/tools/")), None)
            if script is None:
                # Unexpected direct stage not in Tier A map
                record_b("hosted_stdin_line_or_other", sid, name, guest, "direct runner not in Tier A")
                continue
            p = tools_dir / script.removeprefix("/tools/")
            if not p.exists():
                record_b("hosted_print_only_or_unreadable", sid, name, guest, f"missing tool script {script}")
                continue
            try:
                src = p.read_text(encoding="utf-8", errors="replace")
            except Exception as exc:
                record_b("hosted_print_only_or_unreadable", sid, name, guest, f"unreadable: {exc}")
                continue

            if FILE_ARG_PAT.search(src):
                reason = {
                    "tuvars": "2 float variables only; no string storage for shared payload P",
                    "exampl": "reads program from stdin and data from argv[1]",
                    "tailor": "argv[2] is a debug flag, not a selector input",
                    "blitzmax66000": "exp66000a.py reads source file but has no selector input stream",
                    "niosii66000": "exp66000a.py reads source file but has no selector input stream",
                }.get(sid, f"file-arg wrapper {script} unsuitable for clean selector branching")
                record_b("hosted_file_arg_unsuitable", sid, name, guest, reason)
            elif READ_ALL_STDIN_PAT.search(src):
                if PRINT_ONLY_DESC_PAT.search(desc or ""):
                    record_b("hosted_print_only_or_unreadable", sid, name, guest, "print/output-only subset")
                else:
                    record_b("hosted_stdin_program_only", sid, name, guest, f"{script} consumes entire stdin as program")
            else:
                record_b("hosted_stdin_line_or_other", sid, name, guest, f"{script} lacks verified dual program+selector channel")
        elif guest in EXTRA_BUNDLED_GUESTS:
            if guest == "bc":
                reason = "file+read() works in Wasmer, but Gavin Howard bc 7.2.0 lacks string indexing for shared payload P"
            else:
                reason = f"bundled {guest}.wasm reads program from stdin in Blood Ouroboros build (no argv[1])"
            record_b("standalone_wasm_stdin_or_no_str_index", sid, name, guest, reason)
        else:
            record_b("custom_or_multi_wasm_guests", sid, name, guest, f"external guest {guest}.wasm not bundled")

    tier_a_order = ["lua", "js", "rb", "php", "py", "pyon", "recordlang"]
    tier_a_entries.sort(key=lambda x: tier_a_order.index(str(x["id"])))

    tier_b_total = sum(tier_b_counts.values())
    assert len(tier_a_entries) + tier_b_total == len(stages), (
        f"Accounting mismatch: {len(tier_a_entries)} + {tier_b_total} != {len(stages)}"
    )

    categories = []
    for cat, count in tier_b_counts.most_common():
        categories.append({
            "key": cat,
            "count": count,
            "description": TIER_B_DESCRIPTIONS.get(cat, ""),
            "examples": tier_b_examples.get(cat, []),
        })

    return {
        "totalCorpus": len(stages),
        "distinctGuests": len({s[2] for s in stages}),
        "sourceManifestVersion": data.get("version", ""),
        "tierACount": len(tier_a_entries),
        "tierBCount": tier_b_total,
        "tierA": tier_a_entries,
        "tierB": {
            "total": tier_b_total,
            "categories": categories,
            "topGuests": [
                {"guest": g, "count": c} for g, c in tier_b_by_guest.most_common(20)
            ],
        },
        "bundledExtraWasm": sorted(EXTRA_BUNDLED_GUESTS),
    }
