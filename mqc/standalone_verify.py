"""Offline Wasmer 7.6.0 verifier helper for standalone Wasm multiquines.

Supports both:
  1. Direct WASI interpreters (`lua`, `js`, `rb`, `php`, `py`, `janet`) via `mqc.verify.run_program`.
  2. Two-stage offline WASI compilers (`c`, `cpp`) compiled inside Wasmer via
     `clang.wasm` + `wasm-ld.wasm` + bundled WASI sysroot, caching the compiled
     `.wasm` per `(lang_id, source_sha256)` so verifying many selectors is fast.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import time
from pathlib import Path

from .compiler import CompiledMultiquine, compile_multiquine, sha256_bytes
from .dsl import LanguageSpec, load_spec
from .verify import DEFAULT_RUNTIMES_DIR, DEFAULT_WASMER, RunResult, run_program

REPO_ROOT = Path(__file__).resolve().parent.parent
SPECS_DIR = REPO_ROOT / "specs"
DIST_DIR = REPO_ROOT / "dist"
SURGE_ROOT = Path(
    "/Users/ghuntley/Documents/Codex/2026-12-27/goal-continue-blood-ouroboros-retrieve-blood/work/surge/plus"
)
CLANG_WASM = SURGE_ROOT / "guests" / "clang.wasm"
WASMLD_WASM = SURGE_ROOT / "guests" / "wasm-ld.wasm"
SYSROOT_DIR = SURGE_ROOT / "sys"

CORE_IDS = ("lua", "js", "rb", "php", "py")
STANDALONE_NEW_IDS = ("janet", "c", "cpp")

SKIPPED_GUESTS: dict[str, str] = {
    "bloodc": (
        "Blood subset compiler (60,879 B) imports only fd_read/fd_write; compiled blood.wasm "
        "(188 B) imports only fd_write (no fd_read, args_get, or environ_get) — no selector channel."
    ),
    "wren": (
        "wren.wasm (193,105 B) imports only fd_read/fd_write (no args_get, environ_get, or path_open). "
        "Exposes only System.print with no os/Process/getenv/argv; consumes all stdin as program source."
    ),
    "berry": (
        "berry.wasm (287,652 B) imports environ_get at WASI libc level but does not expose getenv or argv "
        "(os members: listdir, mkdir, chdir, exit, system, remove, path, getcwd; sys members: path). "
        "File argument exits silently (rc=0, empty stdout); consumes stdin as source."
    ),
    "squirrel": (
        "squirrel.wasm (263,111 B) imports only fd_read/fd_write (no args_get, environ_get, or path_open). "
        "`argv` is undefined at runtime (rc=1); consumes all stdin as program source."
    ),
    "tcl": (
        "tcl.wasm (50,210 B) imports only fd_read/fd_write (no args_get, environ_get, or path_open). "
        "Minimal Tcl subset lacks env, argc, argv, and info; consumes all stdin as program source."
    ),
    "basic": (
        "basic.wasm (289,817 B) imports fd_read/fd_write/path_open (no args_get or environ_get). "
        "ENV$(\"TARGET\") returns NIL (rc=3); file args exit silently (rc=0, empty stdout); consumes stdin as source."
    ),
    "bracmat": (
        "runtimes/bracmat.wasm (328,066 B) has no args_get and 0 occurrences of getenv/argv; "
        "surge/bracmat.wasm (313,787 B) imports args_get but arg$0 is '/bracmat', arg$1 is the stdin source text, "
        "arg$2 is unevaluated, and sys$ is disabled. No separate selector channel."
    ),
    "bc": (
        "bc.wasm (345,521 B, Gavin Howard bc 7.2.0) imports args_get/environ_get/path_open and supports "
        "file + numeric read(), but the bc language has no getenv(), no string indexing (s[0]==0), no substr(), "
        "and no ord() (asciify(s) emits only the first char) — cannot scan or hex-decode P (^[0-9a-z:,]+$)."
    ),
    "brainfuck": (
        "brainfuck.wasm (30,119 B) imports only fd_read/fd_write (no args_get, environ_get, or path_open); "
        "consumes all stdin as program source with no separate selector channel."
    ),
}


def compile_cc_to_wasm(
    spec: LanguageSpec,
    program_bytes: bytes,
    out_wasm: Path,
    *,
    wasmer_bin: Path = DEFAULT_WASMER,
    timeout_sec: float = 60.0,
) -> tuple[bool, str, float]:
    """Compile C11 (`c`) or C++17 (`cpp`) source to WASI `.wasm` offline inside Wasmer."""
    if spec.id == "c":
        extra = ["-std=c11"]
        libs: list[str] = []
    elif spec.id == "cpp":
        extra = ["-internal-isystem", "/sys/include/c++/v1", "-std=c++17"]
        libs = ["-lc++", "-lc++abi"]
    else:
        raise ValueError(f"Unsupported clang guest spec: {spec.id!r}")

    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="mqc_cc_") as td:
        src_path = Path(td) / f"main{spec.ext}"
        src_path.write_bytes(program_bytes)

        r1 = subprocess.run(
            [
                str(wasmer_bin),
                "run",
                "--volume", f"{SYSROOT_DIR}:/sys",
                "--volume", f"{td}:/work",
                str(CLANG_WASM),
                "--",
                "-cc1", "-triple", "wasm32-unknown-wasi", "-isysroot", "/sys",
                *extra,
                "-internal-isystem", "/sys/include",
                "-internal-isystem", "/sys/lib/clang/8.0.1/include",
                "-O1", "-emit-obj", "-o", "/work/main.o", f"/work/main{spec.ext}",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout_sec,
            check=False,
        )
        if r1.returncode != 0:
            elapsed = (time.perf_counter() - t0) * 1000.0
            return False, r1.stderr.decode("utf-8", errors="replace")[:400], round(elapsed, 2)

        r2 = subprocess.run(
            [
                str(wasmer_bin),
                "run",
                "--volume", f"{SYSROOT_DIR}:/sys",
                "--volume", f"{td}:/work",
                str(WASMLD_WASM),
                "--",
                "--no-threads", "-z", "stack-size=1048576",
                "-L/sys/lib/wasm32-wasi", "/sys/lib/wasm32-wasi/crt1.o",
                "/work/main.o", *libs, "-lc", "-o", "/work/main.wasm",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout_sec,
            check=False,
        )
        elapsed = (time.perf_counter() - t0) * 1000.0
        if r2.returncode != 0:
            return False, r2.stderr.decode("utf-8", errors="replace")[:400], round(elapsed, 2)

        out_wasm.write_bytes((Path(td) / "main.wasm").read_bytes())
        return True, "", round(elapsed, 2)


def run_standalone(
    spec: LanguageSpec,
    program_bytes: bytes,
    selector: str | None,
    *,
    compiled_cache: dict[str, Path] | None = None,
    cache_dir: Path | None = None,
    wasmer_bin: Path = DEFAULT_WASMER,
    runtimes_dir: Path = DEFAULT_RUNTIMES_DIR,
    timeout_sec: float = 30.0,
) -> RunResult:
    """Run any standalone spec (direct interpreter or compiled C/C++ WASI module)."""
    if spec.guest != "clang":
        return run_program(
            spec,
            program_bytes,
            selector,
            wasmer_bin=wasmer_bin,
            runtimes_dir=runtimes_dir,
            timeout_sec=timeout_sec,
        )

    src_sha = sha256_bytes(program_bytes)
    cache_key = f"{spec.id}:{src_sha}"
    if compiled_cache is not None and cache_key in compiled_cache:
        wasm_path = compiled_cache[cache_key]
        compile_ms = 0.0
    else:
        if cache_dir is None:
            raise ValueError("cache_dir required for clang specs")
        wasm_path = cache_dir / f"{spec.id}_{src_sha[:16]}.wasm"
        if not wasm_path.exists():
            ok, err, compile_ms = compile_cc_to_wasm(spec, program_bytes, wasm_path, wasmer_bin=wasmer_bin)
            if not ok:
                return RunResult(
                    ok=False,
                    returncode=1,
                    stdout=b"",
                    stderr=err.encode("utf-8", errors="replace"),
                    elapsed_ms=compile_ms,
                )
        else:
            compile_ms = 0.0
        if compiled_cache is not None:
            compiled_cache[cache_key] = wasm_path

    cmd = [str(wasmer_bin), "run", str(wasm_path)]
    if selector is not None:
        cmd.extend(["--", selector])
    t0 = time.perf_counter()
    proc = subprocess.run(
        cmd,
        input=b"",
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout_sec,
        check=False,
    )
    elapsed_ms = round(compile_ms + (time.perf_counter() - t0) * 1000.0, 2)
    return RunResult(
        ok=proc.returncode == 0,
        returncode=proc.returncode,
        stdout=proc.stdout,
        stderr=proc.stderr,
        elapsed_ms=elapsed_ms,
    )


def verify_standalone_suite(
    ids: tuple[str, ...] = CORE_IDS + STANDALONE_NEW_IDS,
    *,
    report_path: Path = DIST_DIR / "standalone_report.json",
) -> dict[str, object]:
    t_start = time.perf_counter()
    specs = [load_spec(SPECS_DIR / f"{i}.mq") for i in ids]
    mq: CompiledMultiquine = compile_multiquine(specs)
    spec_map = {s.id: s for s in mq.specs}
    canonical_bytes = {k: v.source.encode("utf-8") for k, v in mq.programs.items()}
    canonical_sha = {k: v.sha256 for k, v in mq.programs.items()}
    new_ids = [i for i in ids if i not in CORE_IDS]

    compiled_cache: dict[str, Path] = {}
    compile_timings: dict[str, float] = {}

    with tempfile.TemporaryDirectory(prefix="mqc_wasm_cache_") as cache_td:
        cache_dir = Path(cache_td)

        # Pre-compile clang-based programs once so timings clearly separate compile vs run
        for u in new_ids:
            if spec_map[u].guest == "clang":
                wasm_path = cache_dir / f"{u}_{canonical_sha[u][:16]}.wasm"
                ok, err, cms = compile_cc_to_wasm(spec_map[u], canonical_bytes[u], wasm_path)
                compile_timings[u] = cms
                if not ok:
                    raise RuntimeError(f"Failed to compile {u}: {err}")
                compiled_cache[f"{u}:{canonical_sha[u]}"] = wasm_path

        # 1. Self-quines (no selector) for ALL languages in the combined multiquine
        self_checks: list[dict[str, object]] = []
        for u in ids:
            r = run_standalone(spec_map[u], canonical_bytes[u], None, compiled_cache=compiled_cache, cache_dir=cache_dir)
            got = sha256_bytes(r.stdout)
            ok = r.ok and got == canonical_sha[u]
            self_checks.append({
                "lang": u,
                "ok": ok,
                "bytes": len(r.stdout),
                "expectedSha256": canonical_sha[u],
                "actualSha256": got,
                "elapsedMs": r.elapsed_ms,
                "stderr": r.stderr.decode("utf-8", errors="replace")[:300] if not ok else "",
            })

        # 2. L_i -> lua and lua -> L_i for all newly unlocked standalone languages
        to_lua: list[dict[str, object]] = []
        from_lua: list[dict[str, object]] = []
        for u in new_ids:
            r_to = run_standalone(spec_map[u], canonical_bytes[u], "lua", compiled_cache=compiled_cache, cache_dir=cache_dir)
            got_to = sha256_bytes(r_to.stdout)
            ok_to = r_to.ok and got_to == canonical_sha["lua"]
            to_lua.append({
                "from": u,
                "to": "lua",
                "ok": ok_to,
                "bytes": len(r_to.stdout),
                "expectedSha256": canonical_sha["lua"],
                "actualSha256": got_to,
                "elapsedMs": r_to.elapsed_ms,
                "stderr": r_to.stderr.decode("utf-8", errors="replace")[:300] if not ok_to else "",
            })

            r_fr = run_standalone(spec_map["lua"], canonical_bytes["lua"], u, compiled_cache=compiled_cache, cache_dir=cache_dir)
            got_fr = sha256_bytes(r_fr.stdout)
            ok_fr = r_fr.ok and got_fr == canonical_sha[u]
            from_lua.append({
                "from": "lua",
                "to": u,
                "ok": ok_fr,
                "bytes": len(r_fr.stdout),
                "expectedSha256": canonical_sha[u],
                "actualSha256": got_fr,
                "elapsedMs": r_fr.elapsed_ms,
                "stderr": r_fr.stderr.decode("utf-8", errors="replace")[:300] if not ok_fr else "",
            })

        # 3. Direct K_M transitions across all newly unlocked standalone specs
        km_edges: list[dict[str, object]] = []
        for u in new_ids:
            for v in new_ids:
                r = run_standalone(spec_map[u], canonical_bytes[u], v, compiled_cache=compiled_cache, cache_dir=cache_dir)
                got = sha256_bytes(r.stdout)
                ok = r.ok and got == canonical_sha[v]
                km_edges.append({
                    "from": u,
                    "to": v,
                    "ok": ok,
                    "bytes": len(r.stdout),
                    "expectedSha256": canonical_sha[v],
                    "actualSha256": got,
                    "elapsedMs": r.elapsed_ms,
                    "stderr": r.stderr.decode("utf-8", errors="replace")[:300] if not ok else "",
                })

    total_elapsed = round(time.perf_counter() - t_start, 2)
    self_passed = sum(1 for x in self_checks if x["ok"])
    to_lua_passed = sum(1 for x in to_lua if x["ok"])
    from_lua_passed = sum(1 for x in from_lua if x["ok"])
    km_passed = sum(1 for x in km_edges if x["ok"])
    all_ok = (
        self_passed == len(self_checks)
        and to_lua_passed == len(to_lua)
        and from_lua_passed == len(from_lua)
        and km_passed == len(km_edges)
    )

    report: dict[str, object] = {
        "allPassed": all_ok,
        "wasmerVersion": "7.6.0",
        "combinedLanguages": list(ids),
        "verifiedIds": new_ids,
        "skipped": SKIPPED_GUESTS,
        "payloadBytes": mq.payload_bytes,
        "payloadAlphabet": "[0-9a-z:,]",
        "totalSourceBytes": sum(p.size_bytes for p in mq.programs.values()),
        "compileTimingsMs": compile_timings,
        "elapsedSeconds": total_elapsed,
        "counts": {
            "languages": len(ids),
            "newStandalone": len(new_ids),
            "selfQuines": len(self_checks),
            "selfQuinesPassed": self_passed,
            "toLua": len(to_lua),
            "toLuaPassed": to_lua_passed,
            "fromLua": len(from_lua),
            "fromLuaPassed": from_lua_passed,
            "kmEdges": len(km_edges),
            "kmEdgesPassed": km_passed,
        },
        "canonicalSha256": canonical_sha,
        "selfChecks": self_checks,
        "toLua": to_lua,
        "fromLua": from_lua,
        "kmEdges": km_edges,
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    rep = verify_standalone_suite()
    print(json.dumps({
        "allPassed": rep["allPassed"],
        "verifiedIds": rep["verifiedIds"],
        "counts": rep["counts"],
        "payloadBytes": rep["payloadBytes"],
        "compileTimingsMs": rep["compileTimingsMs"],
        "elapsedSeconds": rep["elapsedSeconds"],
    }, indent=2))
    if not rep["allPassed"]:
        raise SystemExit(1)
