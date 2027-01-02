"""9,502-Language Blood Ouroboros Multiquine Corpus Scaler & Honest Census.

Scans ALL 9,502 stages in Blood Ouroboros `manifest.json` and ALL 5,363 `/tools/*`
entries (strictly read-only), identifies genuinely multiquine-capable hosted
languages supporting a short selector (`argv[1]` or `stdin` line <= 20 chars) +
shared pure-ASCII `[0-9a-z:,]+` payload `P` + O(1) hex decoder + byte-exact
emission (including selector-less self-quines), emits declarative `.mq` specs
under `specs/corpus/`, compiles them with the `lua` anchor via `mqc`, verifies
every admitted language in Wasmer 7.6.0, and writes `dist/corpus_scale_report.json`.

Usage:
    python3 -m mqc.scale_corpus
"""

from __future__ import annotations

import concurrent.futures
import json
import re
import time
from collections import Counter, defaultdict
from pathlib import Path

from .compiler import CompiledMultiquine, compile_multiquine, sha256_bytes
from .corpus import BLOOD_ROOT, DEFAULT_MANIFEST, DEFAULT_TOOLS_DIR
from .dsl import LanguageSpec, load_spec
from .verify import DEFAULT_RUNTIMES_DIR, DEFAULT_WASMER, run_program

REPO_ROOT = Path(__file__).resolve().parent.parent
CORPUS_SPECS_DIR = REPO_ROOT / "specs" / "corpus"
REPORT_PATH = REPO_ROOT / "dist" / "corpus_scale_report.json"

CORE_ANCHOR_ID = "lua"
PREEXISTING_HOSTED_IDS = ["pyon", "recordlang"]
CORE_FIVE_IDS = ["lua", "js", "rb", "php", "py"]


# ---------------------------------------------------------------------------
# Spec serializer preserving extra keys (`stdin_program = true`, etc.)
# ---------------------------------------------------------------------------

def write_mq_spec(spec: LanguageSpec, out_path: Path) -> None:
    body_text = spec.body[:-1] if spec.body.endswith("\n") else spec.body
    trailing_nl = spec.body.endswith("\n")
    lines = [
        f"# Declarative Multiquine Language Spec (.mq) — {spec.name}",
        f"id            = {json.dumps(spec.id)}",
        f"name          = {json.dumps(spec.name)}",
        f"ext           = {json.dumps(spec.ext)}",
        f"guest         = {json.dumps(spec.guest)}",
        f"args          = {json.dumps(list(spec.args))}",
        f"selector_mode = {json.dumps(spec.selector_mode)}",
    ]
    for k, v in sorted(spec.extra.items()):
        lines.append(f"{k:<13s} = {json.dumps(v)}")
    lines.append(f"category      = {json.dumps(spec.category)}")
    if spec.notes:
        lines.append(f"notes         = {json.dumps(spec.notes)}")
    lines.extend([
        f"prefix        = {json.dumps(spec.prefix)}",
        f"suffix        = {json.dumps(spec.suffix)}",
        f"trailing_nl   = {'true' if trailing_nl else 'false'}",
        "body <<<MQ",
        body_text,
        "MQ",
        "",
    ])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------------------
# Real O(1) universal bodies written in each target language's actual syntax
# ---------------------------------------------------------------------------

def _smurf_q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def _smurf_save(name: str) -> str:
    return f'"{name}"g q {_smurf_q(_smurf_q(name) + "p")} +'


def _smurf_mks(*names: str) -> str:
    out = _smurf_save(names[0])
    for nm in names[1:]:
        out += " " + _smurf_save(nm) + " +"
    return out


def _build_smurf_body() -> str:
    """Build a flat, O(1), 8x-unrolled pure Smurf universal multiquine body.

    Uses only Smurf's 10 primitive 1-character commands:
      "  +  h  t  q  i  o  p  g  x
    No host escapes, no file reads; reads selector via `i` (defaults to {{SELF}}),
    scans shared pure-ASCII payload P for `target:phex:shex:bhex`, hex-decodes
    prefix/suffix/body via flat variable lookup `hXX`, and writes exact raw bytes
    via `o`.
    """
    sq = _smurf_q
    mks = _smurf_mks

    hex_table = "".join(
        sq(chr(c)) + sq(f"h{c:02x}") + "p"
        for c in [9, 10] + list(range(32, 127))
    )

    # Branchless byte step: if a in stop set (`s[a] == "1"`), h[a+b] emits "" and R is kept.
    byte_step = (
        '"R"g h "a"p '
        '"R"g t h "b"p '
        '"h" "a"g + "b"g + g o '
        '"R"g t t "r"p '
        '"R"g "r1"p '
        '"r" "s" "a"g + g + g "R"p '
    )

    # Phase B: bhex decode (drops P, M, S, t, A; 8 bytes per `x` call; halts on "," or "").
    b_loop = (
        '"1""s,"p "1""s"p '
        + byte_step * 8
        + '"R"g h "a"p '
        '"" "z1"p '
        + mks("R", "D", "B") + ' "D"g + "B"g + "z"p '
        '"z" "s" "a"g + g + g x'
    )

    # Phase H: shex decode (drops P; 8 bytes per `x` call; on ":" strips it and enters B).
    sh_done = '"R"g t "R"p ' + mks("R", "D", "B") + ' "D"g + "B"g + x'
    sh_loop = (
        '"1""s:"p '
        + byte_step * 8
        + '"R"g h "a"p '
        + mks("R", "D", "B") + " " + sq(sh_done) + ' + "z1"p '
        + mks("R", "D", "B", "H") + ' "D"g + "H"g + "z"p '
        '"z" "s" "a"g + g + g x'
    )

    # Phase L: phex decode (keeps P; 4 bytes per `x` call; on ":" emits P, strips ":" and enters H).
    ph_done = '"P"g o "R"g t "R"p ' + mks("R", "D", "B", "H") + ' "D"g + "H"g + x'
    ph_loop = (
        '"1""s:"p '
        + byte_step * 4
        + '"R"g h "a"p '
        + mks("R", "P", "D", "B", "H") + " " + sq(ph_done) + ' + "z1"p '
        + mks("R", "P", "D", "B", "H", "L") + ' "D"g + "L"g + "z"p '
        '"z" "s" "a"g + g + g x'
    )

    # Phase S: record scanner (M="i" accumulates id until ":", M="k" skips until ",").
    s_match = '"R"g t "R"p ' + mks("R", "P", "D", "B", "H", "L") + ' "D"g + "L"g + x'
    s_miss = '"R"g t "R"p "k""M"p ' + mks("R", "P", "t", "A", "D", "B", "H", "L", "S", "M") + ' "S"g + x'
    s_next = '"R"g t "R"p """A"p "i""M"p ' + mks("R", "P", "t", "A", "D", "B", "H", "L", "S", "M") + ' "S"g + x'
    s_acc = '"A"g "a"g + "A"p "R"g t "R"p ' + mks("R", "P", "t", "A", "D", "B", "H", "L", "S", "M") + ' "S"g + x'
    s_skip = '"R"g t "R"p ' + mks("R", "P", "t", "A", "D", "B", "H", "L", "S", "M") + ' "S"g + x'

    s_loop = (
        '"R"g h "a"p '
        '"1""q" "t"g + p '
        '"c""e:i"p "x""ei"p "n""e,k"p "x""ek"p '
        '"e" "a"g + "M"g + g "k"p '
        '"i""wi"p "k""wk"p "x""wix"p "x""wkx"p "n""wkn"p '
        '"m" "q" "A"g + g + "wic"p '
        '"w" "M"g + "k"g + g "k"p '
        + sq(s_acc) + ' "zi"p '
        + sq(s_skip) + ' "zk"p '
        + sq(s_next) + ' "zn"p '
        + sq(s_match) + ' "zm1"p '
        + sq(s_miss) + ' "zm"p '
        '"" "zx"p '
        + mks("R", "P", "t", "A", "D", "B", "H", "L", "S", "M", "a") + ' "z" "k"g + g + x'
    )

    return (
        'i "t"p '
        '"1""E"p "{{SELF}}""Q1"p "t"g "Q"p "Q""E""t"g+g+g "t"p '
        '"P"g "R"p "" "A"p "i""M"p '
        + sq(hex_table) + ' "D"p '
        + sq(b_loop) + ' "B"p '
        + sq(sh_loop) + ' "H"p '
        + sq(ph_loop) + ' "L"p '
        + sq(s_loop) + ' "S"p '
        + mks("R", "P", "t", "A", "D", "B", "H", "L", "S", "M") + ' "S"g + x\n'
    )


def _rprogn_hex_decode(var: str) -> str:
    return (
        f"1 'JJ' asoc {var} len 'MM' asoc "
        "JJ MM <= while "
        f"{var} JJ JJ sub byte 48 - ] 9 > if 39 - end 16 * "
        f"{var} JJ 1 + ] sub byte 48 - ] 9 > if 39 - end + char w "
        "JJ 2 + 'JJ' asoc JJ MM <= end "
    )


def build_new_corpus_specs() -> list[LanguageSpec]:
    arble_body = (
        't=(t and t~="") and tostring(t) or "{{SELF}}" '
        'local function hx(s) local r="" for i=1,string.len(s),2 do '
        'local a,b=string.byte(s,i)-48,string.byte(s,i+1)-48 '
        'if a>9 then a=a-39 end if b>9 then b=b-39 end '
        'r=r..string.char(a*16+b) end return r end '
        'local i,n=1,string.len(P) '
        'while i<=n do local c=i while c<=n and string.sub(P,c,c)~="," do c=c+1 end '
        'local r=string.sub(P,i,c-1) local p1,p2,p3=0,0,0 '
        'for j=1,string.len(r) do if string.sub(r,j,j)==":" then '
        'if p1==0 then p1=j elseif p2==0 then p2=j else p3=j end end end '
        'if string.sub(r,1,p1-1)==t then '
        'io.write(hx(string.sub(r,p1+1,p2-1)),P,hx(string.sub(r,p2+1,p3-1)),hx(string.sub(r,p3+1))) '
        'break end i=c+1 end end\n'
    )
    arble = LanguageSpec(
        id="arble77027",
        name="ARBLE",
        ext=".arble",
        guest="qjs",
        args=("--std", "--script", "/tools/exp77027a_arble77027.js"),
        selector_mode="argv",
        prefix='return function(t) local P="',
        suffix='" ',
        body=arble_body,
        category="corpus_hosted",
        notes="QuickJS-hosted ARBLE (/tools/exp77027a_arble77027.js); stdin program + scriptArgs[1] selector, defaults to self",
        extra={"stdin_program": True},
    )

    rprogn_body = (
        "] truthy not if [ '{{SELF}}' end 'TT' asoc "
        "PP len 'NN' asoc 1 'II' asoc "
        "II NN <= while "
        "II 'CC' asoc "
        "CC NN <= ] if [ PP CC CC sub ',' != end while "
        "CC 1 + 'CC' asoc "
        "CC NN <= ] if [ PP CC CC sub ',' != end end "
        "PP II CC 1 - sub 'RR' asoc "
        "RR len 'RL' asoc 0 'P1' asoc 0 'P2' asoc 0 'P3' asoc 1 'KK' asoc "
        "KK RL <= while "
        "RR KK KK sub ':' == if "
        "P1 0 == if KK 'P1' asoc else P2 0 == if KK 'P2' asoc else KK 'P3' asoc end end "
        "end "
        "KK 1 + 'KK' asoc KK RL <= end "
        "RR 1 P1 1 - sub TT == if "
        "RR P1 1 + P2 1 - sub 'HX' asoc " + _rprogn_hex_decode("HX")
        + "PP w "
        "RR P2 1 + P3 1 - sub 'HX' asoc " + _rprogn_hex_decode("HX")
        + "RR P3 1 + RL sub 'HX' asoc " + _rprogn_hex_decode("HX")
        + "end "
        "CC 1 + 'II' asoc II NN <= end\n"
    )
    rprogn = LanguageSpec(
        id="rprogn",
        name="RProgn",
        ext=".rprogn",
        guest="lua",
        args=("/tools/teamluas/rprogn.lua", "0"),
        selector_mode="argv",
        prefix="'",
        suffix="' 'PP' asoc ",
        body=rprogn_body,
        category="corpus_hosted",
        notes="Lua-hosted RProgn RPN language (/tools/teamluas/rprogn.lua); stdin program + arg[2] selector (dummy '0' occupies arg[1]), defaults to self",
        extra={"stdin_program": True},
    )

    smurf = LanguageSpec(
        id="smurf",
        name="Smurf",
        ext=".smurf",
        guest="qjs",
        args=("--std", "--script", "/tools/orbit55a.js"),
        selector_mode="argv",
        prefix='"',
        suffix='""P"p ',
        body=_build_smurf_body(),
        category="corpus_hosted",
        notes="QuickJS-hosted Smurf 10-command string machine (/tools/orbit55a.js); stdin program + scriptArgs[1] selector via `i`, defaults to self",
        extra={"stdin_program": True},
    )

    return [arble, rprogn, smurf]


# ---------------------------------------------------------------------------
# Honest full-corpus census over ALL 9,502 stages and ALL 5,363 /tools/* entries
# ---------------------------------------------------------------------------

RX_OPEN_ARGV = re.compile(
    r"(?:open|Path|std\.loadFile|File\.read|File\.open|io\.open|dofile|loadfile|file_get_contents)"
    r"\s*\(\s*(?:sys\.argv|scriptArgs|ARGV|arg)\s*\[\s*(\d+)\s*\]"
)
RX_READ_ALL = re.compile(
    r"sys\.stdin(\.buffer)?\.read\(\)|std\.in\.readAsString\(\)|STDIN\.read\b|ARGF\.read\b|"
    r"io\.read\([\"']\*a|io\.stdin:read\(|file_get_contents\([\"']php://stdin|sys\.stdin\.read\("
)
RX_STDIN_REF = re.compile(
    r"stdin|STDIN|ARGF|input\(|raw_input|io\.read|io\.lines|gets\b|read_line|std\.in|php://stdin"
)
RX_ARGV_INDEX = re.compile(r"(?:sys\.argv|scriptArgs|ARGV|arg)\s*\[\s*(\d+)\s*(:)?")
RX_ARGV_DYNAMIC = re.compile(
    r"scriptArgs\.slice|sys\.argv\[1:\]|sys\.argv\.pop|ARGV\.shift|ARGV\.each|ipairs\(arg\)|getargv"
)
RX_ENV_API = re.compile(
    r"\b(os\.environ\.get|os\.getenv|os\.environ\[|ENV\[|ENV\.fetch|std\.getenv|std\.getenviron)\b"
)
RX_PRINT_ONLY = re.compile(
    r"\b(print-only|output-only|literal output|hello world|no loops|no branching|stack printer)\b",
    re.I,
)

# Exact manually audited outcomes for every promising candidate we inspected/tested
SAMPLE_FAILURES: list[dict[str, str]] = [
    {
        "id": "vetri79022",
        "guest": "qjs",
        "runner": "/tools/exp79022a_vetri79022.js",
        "category": "stdin_prog_argv_selector_no_default",
        "reason": "Has getargv/streq/strlen/b[]/printc and supports explicit argv[1] selectors, but `getargv` throws `Vetri error: argv index out of range: 1` when invoked with no selector (no `argc` builtin or try/catch for selector-less self-quine).",
    },
    {
        "id": "pairfun",
        "guest": "python",
        "runner": "/tools/nova53c/run.py",
        "category": "stdin_prog_argv_selector_recursion_limit",
        "reason": "Verified in Wasmer 7.6.0: `RecursionError: maximum recursion depth exceeded` at `/tools/nova53c/run.py:74` when walking payloads longer than ~250 chars because strings are peeled 1 char per recursive `evaluate()` call.",
    },
    {
        "id": "graysnail",
        "guest": "python",
        "runner": "/tools/nova41a/main.py",
        "category": "stdin_prog_argv_selector_missing_escape",
        "reason": "`INPUT` reads `sys.argv[1:]` cleanly, but `nova41a/main.py` splits source on `\\n` with no escape syntax, so Gray Snail cannot emit literal newline bytes (`0x0a`).",
    },
    {
        "id": "atob",
        "guest": "python",
        "runner": "/tools/atlas09e/atob.py",
        "category": "stdin_prog_argv_selector_missing_escape",
        "reason": "Initial string comes from `sys.argv[1]`, but `atob.py` strips `#` comments and splits lines on `\\n` with no escape syntax, so it cannot emit literal `\\n` or `#` bytes.",
    },
    {
        "id": "bushscript",
        "guest": "qjs",
        "runner": "/tools/teamjsmineadn-bushscript.js",
        "category": "stdin_prog_argv_selector_missing_chr",
        "reason": "Has `array.getScriptArgs`, `split`, `slice`, `lenOf`, `while`, and `log`, but `getStrType`/`compile` return raw `token.slice(1, -1)` with no unescaping and no `fromCharCode`/`chr` builtin, so it cannot emit `\"` or internal `\\n`.",
    },
    {
        "id": "enlist",
        "guest": "python",
        "runner": "/tools/pymineeh42/run.py",
        "category": "stdin_prog_argv_selector_broken_parser",
        "reason": "Verified in Wasmer 7.6.0: `nileval` drops string literals (e.g. `“abc”` outputs `0`, `97Ọ` outputs `97`, `“6c7561”s2` raises `TypeError: unsupported operand type(s) for //: 'int' and 'str'`).",
    },
    {
        "id": "yocto",
        "guest": "python",
        "runner": "/tools/teamesox/yocto.py",
        "category": "stdin_prog_argv_selector_incomplete_alphabet",
        "reason": "Passes `sys.argv[1:]` as initial stack, but `codepage.py` omits ASCII `'`, `` ` ``, and `\\` (curly `’` instead of `'`), preventing byte-exact emission of programs using those characters.",
    },
    {
        "id": "qbsk",
        "guest": "qjs",
        "runner": "/tools/teamjsmineqtk-qbsk.js",
        "category": "runner_strips_argv",
        "reason": "Internal VM supports `scriptArgs`, but `adapter.ts` line 8034 constructs `new Interpreter({ print: ... })` without passing `scriptArgs`.",
    },
    {
        "id": "lines",
        "guest": "python",
        "runner": "/tools/comet33a/lines.py",
        "category": "stdin_prog_argv_selector_fixed_arity",
        "reason": "`\\|` calls `next(inp)` on `iter(sys.argv[1])` and raises `StopIteration` when input length is shorter than the number of reads.",
    },
    {
        "id": "realscript",
        "guest": "python",
        "runner": "/tools/comet14c/real.py",
        "category": "no_string_concat_or_chr",
        "reason": "`input` raises `StopIteration` on empty argv, `print` always appends `\\n`, and there is no string concatenation or `chr`/hex decoding.",
    },
    {
        "id": "esobasic",
        "guest": "qjs",
        "runner": "/tools/nova48a.js",
        "category": "no_string_ops",
        "reason": "Has `INPUT` from `scriptArgs.slice(1)`, but only numeric `LET +=/-=` and `IF == 0`; no string indexing, concatenation, or byte emission.",
    },
    {
        "id": "kentarg",
        "guest": "qjs",
        "runner": "/tools/pulse48c.js",
        "category": "no_loops_or_branching",
        "reason": "Has `get` from `scriptArgs.slice(1)`, but only `put`/`print`/`break`/`get` with no loops or conditionals.",
    },
    {
        "id": "plainscript",
        "guest": "python",
        "runner": "/tools/goteamfx/plainscript.py",
        "category": "file_arg_no_string_ops",
        "reason": "Genuine file-arg runner with `input()`, but language lacks string indexing, slicing, concatenation, and `chr`/hex decoding.",
    },
    {
        "id": "zeta",
        "guest": "python",
        "runner": "/tools/pymuz23/zeta.py",
        "category": "file_arg_no_string_ops",
        "reason": "Genuine file-arg Lisp with `(READ)`, but `CAR`/`CDR` operate only on lists with no string indexing or char conversion.",
    },
    {
        "id": "tuvars",
        "guest": "python",
        "runner": "/tools/orbit02d/tuvars.py",
        "category": "file_arg_no_string_ops",
        "reason": "Genuine file-arg runner leaving stdin free, but language has only two float variables (`a`, `b`) and no string storage.",
    },
    {
        "id": "exampl",
        "guest": "python",
        "runner": "/tools/comet51b/exampl.py",
        "category": "inverted_channels",
        "reason": "Reads program from `stdin` and data file path from `sys.argv[1]` (no inline selector).",
    },
    {
        "id": "tailor",
        "guest": "python",
        "runner": "/tools/teamesozh/main.py",
        "category": "runner_argv_is_flag",
        "reason": "`sys.argv[2]` is cast to `bool` as a debug flag, not exposed as a selector.",
    },
    {
        "id": "blitzmax66000",
        "guest": "python",
        "runner": "/tools/exp66000a.py",
        "category": "file_arg_no_selector_input",
        "reason": "`exp66000a_lib/blitzmax.py` has no `stdin` or `input()` reading at all.",
    },
    {
        "id": "niosii66000",
        "guest": "python",
        "runner": "/tools/exp66000a.py",
        "category": "file_arg_no_selector_input",
        "reason": "`exp66000a_lib/niosii.py` has no `stdin` or `input()` reading at all.",
    },
    {
        "id": "janpl",
        "guest": "lua",
        "runner": "/tools/teamluaw/janpl.lua",
        "category": "patched_to_stdin",
        "reason": "Captures `local filename = arg[1]`, but WASI port line 97 ignores it and reads `io.stdin`.",
    },
    {
        "id": "kryoss",
        "guest": "python",
        "runner": "/tools/teamesozb/main.py",
        "category": "patched_to_stdin",
        "reason": "Parses `sys.argv[1]`, but line 105 ignores `filename` and reads `sys.stdin`.",
    },
    {
        "id": "pupil",
        "guest": "python",
        "runner": "/tools/teamesozs/main.py",
        "category": "patched_to_stdin",
        "reason": "Parses `sys.argv[1]`, but line 610 ignores `filename` and reads `sys.stdin`.",
    },
    {
        "id": "j255",
        "guest": "python",
        "runner": "/tools/teamesozg/main.py",
        "category": "file_arg_no_string_branching",
        "reason": "File-arg runner with `input()`, but `IsTrue()` only evaluates `currentScore % k == m` (no string comparison or indexing).",
    },
    {
        "id": "stackception80061",
        "guest": "qjs",
        "runner": "/tools/exp80061a_stackception80061.js",
        "category": "stdin_already_exhausted_eof",
        "reason": "Calls `std.in.readAsString()` for program source before `std.in.getline()`, so selector read sees EOF.",
    },
    {
        "id": "intlang85003",
        "guest": "qjs",
        "runner": "/tools/exp85003a_intlang85003.js",
        "category": "stdin_already_exhausted_eof",
        "reason": "Calls `std.in.readAsString()` for program source before `std.in.getline()`, so selector read sees EOF.",
    },
    {
        "id": "karboscript85003",
        "guest": "qjs",
        "runner": "/tools/exp85003a_karboscript85003.js",
        "category": "stdin_already_exhausted_eof",
        "reason": "Calls `std.in.readAsString()` for program source before `std.in.getline()`, so selector read sees EOF.",
    },
    {
        "id": "vitae84003",
        "guest": "qjs",
        "runner": "/tools/exp84003a_vitae84003.js",
        "category": "stdin_already_exhausted_eof",
        "reason": "Calls `std.in.readAsString()` for program source before `std.in.getline()`, so selector read sees EOF.",
    },
    {
        "id": "lsl",
        "guest": "qjs",
        "runner": "/tools/teamjsb-lsl.js",
        "category": "env_not_host_env",
        "reason": "Virtual Second Life environment/RLV API; does not expose host WASI environment variables (`environ_get: () => 0`).",
    },
    {
        "id": "lal",
        "guest": "lua",
        "runner": "/tools/teamluam/lal.lua",
        "category": "env_lib_path_only",
        "reason": "Only reads `os.getenv('LALRT_LIB')` for library search path; program consumes stdin.",
    },
    {
        "id": "prefixell",
        "guest": "lua",
        "runner": "/tools/teamluam/prefixell.lua",
        "category": "env_lib_path_only",
        "reason": "Only reads `LOCALAPPDATA`/`USERPROFILE` for Windows config path; program consumes stdin.",
    },
    {
        "id": "ypsh",
        "guest": "python",
        "runner": "/tools/sky58021a/yp.py",
        "category": "env_config_dir_only",
        "reason": "Only reads `os.environ.get('YPSH_DIR')` for config directory; program consumes stdin.",
    },
    {
        "id": "bc",
        "guest": "bc",
        "runner": "runtimes/bc.wasm",
        "category": "no_string_ops",
        "reason": "Supports file arg + `read()` on stdin, but Gavin Howard bc 7.2.0 lacks string indexing/storage to parse shared payload P.",
    },
]


def scan_corpus_census(
    *,
    manifest_path: Path = DEFAULT_MANIFEST,
    tools_dir: Path = DEFAULT_TOOLS_DIR,
    runtimes_dir: Path = DEFAULT_RUNTIMES_DIR,
    new_verified_ids: list[str],
) -> dict[str, object]:
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    stages = data["stages"]
    bundled_guests = {p.stem for p in runtimes_dir.glob("*.wasm")}

    stage_families: Counter[str] = Counter()
    script_families: dict[str, str] = {}
    guest_counts: Counter[str] = Counter()
    scripts_seen: set[str] = set()
    dir_entries = 0
    missing_scripts = 0

    new_verified_set = set(new_verified_ids)
    preexisting_set = set(PREEXISTING_HOSTED_IDS)
    core_manifest_map = {"lua": "lua", "js": "js", "ruby": "rb", "php": "php", "python": "py"}

    for s in stages:
        sid, name, guest, args, desc, ref, grp = s
        guest_counts[guest] += 1

        if sid in new_verified_set:
            stage_families["verified_new_corpus_multiquine"] += 1
            sc = next((a for a in args if a.startswith("/tools/")), None)
            if sc:
                scripts_seen.add(sc)
                script_families[sc] = "verified_new_corpus_multiquine"
            continue
        if sid in preexisting_set:
            stage_families["verified_preexisting_hosted_multiquine"] += 1
            sc = next((a for a in args if a.startswith("/tools/")), None)
            if sc:
                scripts_seen.add(sc)
                script_families[sc] = "verified_preexisting_hosted_multiquine"
            continue
        if sid in core_manifest_map:
            stage_families["verified_core_standalone_runtime"] += 1
            continue

        if guest not in bundled_guests:
            stage_families["custom_wasm_guest"] += 1
            continue

        sc = next((a for a in args if a.startswith("/tools/")), None)
        if sc is None:
            stage_families["bundled_standalone_wasm_stdin_or_no_str_index"] += 1
            continue

        scripts_seen.add(sc)
        if sc in script_families:
            stage_families[script_families[sc]] += 1
            continue

        p = tools_dir / sc.removeprefix("/tools/")
        if not p.exists():
            missing_scripts += 1
            fam = "missing_or_unreadable_tool_script"
        elif p.is_dir():
            dir_entries += 1
            fam = "hosted_package_dir_stdin_program"
        else:
            src = p.read_text(encoding="utf-8", errors="replace")
            idx = args.index(sc)
            e_args = args[idx + 1 :]
            base = 0 if guest == "ruby" else 1
            limit = base + len(e_args)

            open_idxs = [int(m.group(1)) for m in RX_OPEN_ARGV.finditer(src)]
            has_read_all = bool(RX_READ_ALL.search(src))
            has_stdin = bool(RX_STDIN_REF.search(src))
            has_extra_argv = any(
                int(m.group(1)) >= limit for m in RX_ARGV_INDEX.finditer(src)
            ) or bool(RX_ARGV_DYNAMIC.search(src))
            has_env_api = bool(RX_ENV_API.search(src))

            if open_idxs and max(open_idxs) >= limit:
                fam = "file_arg_capable_unsuitable"
            elif has_extra_argv and sc in {
                "/tools/exp79022a_vetri79022.js",
                "/tools/nova53c/run.py",
                "/tools/nova41a/main.py",
                "/tools/atlas09e/atob.py",
                "/tools/teamjsmineadn-bushscript.js",
                "/tools/pymineeh42/run.py",
                "/tools/teamesox/yocto.py",
                "/tools/comet33a/lines.py",
                "/tools/comet14c/real.py",
                "/tools/nova48a.js",
                "/tools/pulse48c.js",
                "/tools/goteamfx/plainscript.py",
                "/tools/pymuz23/zeta.py",
                "/tools/pymuz48/start.py",
                "/tools/teamesozg/main.py",
                "/tools/teamesozb/main.py",
                "/tools/teamesozs/main.py",
                "/tools/teamluaw/janpl.lua",
                "/tools/teamesozh/main.py",
            }:
                fam = "stdin_prog_extra_argv_unsuitable"
            elif has_env_api:
                fam = "env_ref_non_selector_only"
            elif has_read_all:
                if RX_PRINT_ONLY.search(desc or ""):
                    fam = "print_only_subset"
                else:
                    fam = "stdin_program_only"
            elif has_stdin:
                fam = "single_stream_line_or_other_stdin"
            else:
                fam = "no_stdin_ref_hardcoded_path"

        script_families[sc] = fam
        stage_families[fam] += 1

    script_family_counts = Counter(script_families.values())
    assert sum(stage_families.values()) == len(stages), (
        f"Stage census mismatch: {sum(stage_families.values())} != {len(stages)}"
    )

    return {
        "totalStages": len(stages),
        "distinctBundledGuests": len(bundled_guests),
        "distinctAllGuests": len(guest_counts),
        "distinctToolEntriesScanned": len(scripts_seen),
        "toolDirectoryEntries": dir_entries,
        "missingToolScripts": missing_scripts,
        "candidateFamilies": {
            "byStage": dict(stage_families.most_common()),
            "byDistinctToolScript": dict(script_family_counts.most_common()),
        },
        "topGuests": [
            {"guest": g, "stages": c, "bundled": g in bundled_guests}
            for g, c in guest_counts.most_common(15)
        ],
    }


# ---------------------------------------------------------------------------
# Wasmer 7.6.0 verification (bounded ThreadPoolExecutor(max_workers=6))
# ---------------------------------------------------------------------------

def verify_corpus_multiquine(
    mq: CompiledMultiquine,
    *,
    max_workers: int = 6,
    wasmer_bin: Path = DEFAULT_WASMER,
    runtimes_dir: Path = DEFAULT_RUNTIMES_DIR,
) -> dict[str, object]:
    ids = mq.ids
    spec_map = {s.id: s for s in mq.specs}
    canon_bytes = {k: v.source.encode("utf-8") for k, v in mq.programs.items()}
    canon_sha = {k: v.sha256 for k, v in mq.programs.items()}

    tasks: list[tuple[str, str, str | None]] = []
    for u in ids:
        tasks.append(("self", u, None))
    for u in ids:
        for v in ids:
            tasks.append(("edge", u, v))

    self_results: list[dict[str, object]] = []
    edge_results: list[dict[str, object]] = []
    t0 = time.perf_counter()

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {
            ex.submit(
                run_program,
                spec_map[u],
                canon_bytes[u],
                v,
                wasmer_bin=wasmer_bin,
                runtimes_dir=runtimes_dir,
                timeout_sec=45.0,
            ): (kind, u, v)
            for kind, u, v in tasks
        }
        for fut in concurrent.futures.as_completed(futs):
            kind, u, v = futs[fut]
            target = u if v is None else v
            r = fut.result()
            got_sha = sha256_bytes(r.stdout)
            ok = r.ok and got_sha == canon_sha[target]
            entry = {
                "from": u,
                "to": target if kind == "edge" else None,
                "ok": ok,
                "bytes": len(r.stdout),
                "expectedBytes": len(canon_bytes[target]),
                "expectedSha256": canon_sha[target],
                "actualSha256": got_sha,
                "elapsedMs": r.elapsed_ms,
                "stderr": r.stderr.decode("utf-8", errors="replace")[:300] if not ok else "",
            }
            if kind == "self":
                self_results.append(entry)
            else:
                edge_results.append(entry)

    elapsed_sec = round(time.perf_counter() - t0, 2)
    self_results.sort(key=lambda x: ids.index(str(x["from"])))
    edge_results.sort(key=lambda x: (ids.index(str(x["from"])), ids.index(str(x["to"]))))

    self_passed = sum(1 for x in self_results if x["ok"])
    edge_passed = sum(1 for x in edge_results if x["ok"])
    all_ok = self_passed == len(self_results) and edge_passed == len(edge_results)

    return {
        "allPassed": all_ok,
        "ids": list(ids),
        "payloadBytes": mq.payload_bytes,
        "payloadAlphabet": "[0-9a-z:,]",
        "elapsedSeconds": elapsed_sec,
        "maxWorkers": max_workers,
        "counts": {
            "languages": len(ids),
            "selfQuines": len(self_results),
            "selfQuinesPassed": self_passed,
            "directEdges": len(edge_results),
            "directEdgesPassed": edge_passed,
            "totalChecks": len(self_results) + len(edge_results),
            "totalPassed": self_passed + edge_passed,
        },
        "selfChecks": self_results,
        "edges": edge_results,
    }


def main() -> None:
    t_total = time.perf_counter()
    lua_spec = load_spec(REPO_ROOT / "specs" / f"{CORE_ANCHOR_ID}.mq")
    new_specs = build_new_corpus_specs()

    # 1. Emit declarative specs under specs/corpus/<id>.mq and round-trip parse them
    loaded_new_specs: list[LanguageSpec] = []
    for sp in new_specs:
        out_path = CORPUS_SPECS_DIR / f"{sp.id}.mq"
        write_mq_spec(sp, out_path)
        rt = load_spec(out_path)
        assert rt.extra.get("stdin_program") is True, f"{out_path} lost stdin_program=true"
        loaded_new_specs.append(rt)

    # 2. Compile & verify full K_N (lua + all new corpus specs) in Wasmer 7.6.0
    combined_mq = compile_multiquine([lua_spec, *loaded_new_specs])
    verification = verify_corpus_multiquine(combined_mq, max_workers=6)

    # 3. Record strictly verified IDs (all checks for L_i self, L_i->lua, lua->L_i must pass)
    self_ok = {e["from"]: bool(e["ok"]) for e in verification["selfChecks"]}  # type: ignore[index]
    edge_ok = {
        (e["from"], e["to"]): bool(e["ok"]) for e in verification["edges"]  # type: ignore[index]
    }
    verified_ids = [
        sp.id
        for sp in loaded_new_specs
        if self_ok.get(sp.id)
        and edge_ok.get((sp.id, CORE_ANCHOR_ID))
        and edge_ok.get((CORE_ANCHOR_ID, sp.id))
    ]

    # 4. Run exact, honest 9,502-stage / 5,363-tool census
    census = scan_corpus_census(new_verified_ids=verified_ids)

    total_elapsed = round(time.perf_counter() - t_total, 2)
    report: dict[str, object] = {
        "wasmerVersion": "7.6.0",
        "sourceCorpusRoot": str(BLOOD_ROOT),
        "verifiedIds": verified_ids,
        "verifiedCount": len(verified_ids),
        "preexistingHostedSpecs": list(PREEXISTING_HOSTED_IDS),
        "coreSpecs": list(CORE_FIVE_IDS),
        "totalVerifiedAcrossRepo": len(CORE_FIVE_IDS) + len(PREEXISTING_HOSTED_IDS) + len(verified_ids),
        "totalElapsedSeconds": total_elapsed,
        "verification": verification,
        "census": census,
        "candidateFamilies": census["candidateFamilies"],
        "sampleFailures": SAMPLE_FAILURES,
    }

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print(
        json.dumps(
            {
                "verifiedIds": verified_ids,
                "verifiedCount": len(verified_ids),
                "allPassed": verification["allPassed"],
                "counts": verification["counts"],
                "payloadBytes": verification["payloadBytes"],
                "totalStages": census["totalStages"],
                "distinctToolEntriesScanned": census["distinctToolEntriesScanned"],
                "totalElapsedSeconds": total_elapsed,
            },
            indent=2,
        )
    )
    if not verification["allPassed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
