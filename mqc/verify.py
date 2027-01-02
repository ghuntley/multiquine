"""Offline Wasmer 7.6.0 oracle verifier for compiled multiquines."""

from __future__ import annotations

import concurrent.futures
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from .compiler import CompiledMultiquine, sha256_bytes
from .dsl import LanguageSpec

_REPO_ROOT = Path(__file__).resolve().parent.parent
_LOCAL_WASMER = Path(
    "/Users/ghuntley/Documents/Codex/2026-12-27/goal-continue-blood-ouroboros-retrieve-blood/work/runtime/bin/wasmer"
)
DEFAULT_WASMER = _LOCAL_WASMER if _LOCAL_WASMER.exists() else Path(shutil.which("wasmer") or "wasmer")
DEFAULT_RUNTIMES_DIR = _REPO_ROOT / "runtimes"
DEFAULT_TOOLS_DIR = Path(
    "/Users/ghuntley/Documents/Codex/2026-12-27/goal-continue-blood-ouroboros-retrieve-blood/work/surge/plus/tools"
)


@dataclass(frozen=True)
class RunResult:
    ok: bool
    returncode: int
    stdout: bytes
    stderr: bytes
    elapsed_ms: float


def run_program(
    spec: LanguageSpec,
    program_bytes: bytes,
    selector: str | None,
    *,
    wasmer_bin: Path = DEFAULT_WASMER,
    runtimes_dir: Path = DEFAULT_RUNTIMES_DIR,
    tools_dir: Path = DEFAULT_TOOLS_DIR,
    timeout_sec: float = 30.0,
) -> RunResult:
    """Execute a compiled program inside its standalone Wasm runtime via Wasmer."""
    wasm_path = runtimes_dir / f"{spec.guest}.wasm"
    if not wasm_path.exists():
        raise FileNotFoundError(f"Missing Wasm runtime: {wasm_path}")

    with tempfile.TemporaryDirectory(prefix="mqc_") as td:
        prog_path = Path(td) / f"prog{spec.ext}"
        prog_path.write_bytes(program_bytes)

        stdin_program = bool(spec.extra.get("stdin_program", False))
        cmd = [
            str(wasmer_bin),
            "run",
        ]
        if selector is not None and spec.selector_mode == "env":
            if len(selector) > 20:
                raise ValueError(f"Selector too long ({len(selector)} > 20 chars): {selector!r}")
            env_key = str(spec.extra.get("env_var", "TARGET"))
            cmd.extend(["--env", f"{env_key}={selector}"])
        if not stdin_program:
            cmd.extend(["--volume", f"{td}:{td}"])
        if any("/tools/" in a for a in spec.args):
            cmd.extend(["--volume", f"{tools_dir}:/tools"])
        cmd.append(str(wasm_path))
        if spec.args or not stdin_program:
            cmd.append("--")
            cmd.extend(spec.args)
            if not stdin_program:
                cmd.append(str(prog_path))
        stdin_bytes = program_bytes if stdin_program else b""
        if selector is not None:
            if spec.selector_mode == "argv":
                cmd.append(selector)
            elif spec.selector_mode == "stdin":
                if stdin_program:
                    raise ValueError("Cannot use selector_mode='stdin' together with stdin_program=true")
                stdin_bytes = (selector + "\n").encode("utf-8")
            elif spec.selector_mode == "env":
                pass  # already passed via --env above
            else:
                raise ValueError(f"Unknown selector_mode: {spec.selector_mode!r}")
        elif spec.selector_mode == "stdin":
            # Empty selector line triggers self-quine default in stdin readers like record.py `input()`
            stdin_bytes = b"\n"

        t0 = time.perf_counter()
        proc = subprocess.run(
            cmd,
            input=stdin_bytes,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout_sec,
            check=False,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return RunResult(
            ok=proc.returncode == 0,
            returncode=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
            elapsed_ms=round(elapsed_ms, 2),
        )


def verify_full(
    mq: CompiledMultiquine,
    *,
    wasmer_bin: Path = DEFAULT_WASMER,
    runtimes_dir: Path = DEFAULT_RUNTIMES_DIR,
    max_workers: int = 8,
    verify_two_hop_oracles: bool = True,
) -> dict[str, object]:
    """Run full mathematical verification in Wasmer 7.6.0:

    1. Direct K_N transitions (N^2 edges): canonical[u](v) == canonical[v] (byte-exact SHA-256).
    2. Pure self-quines with NO selector (N checks): canonical[u]() == canonical[u].
    3. Two-hop oracle checks (N^3 checks when enabled): for every emitted G_{u->v},
       run G_{u->v}(w) across every target w in K_N and assert byte-exact SHA-256 match.
       For N=5 this is 25 * 5 = 125 oracle transitions!
    4. Live chained Eulerian circuit (N^2 hops): feed actual stdout of step i into
       step i+1 with no canonical substitution, verifying all N^2 edges close the loop.
    """
    t_start = time.perf_counter()
    ids = mq.ids
    spec_map = {s.id: s for s in mq.specs}
    canonical_bytes = {k: v.source.encode("utf-8") for k, v in mq.programs.items()}
    canonical_sha = {k: v.sha256 for k, v in mq.programs.items()}

    # 1. Pure self-quines (no selector)
    self_checks: list[dict[str, object]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {
            ex.submit(
                run_program,
                spec_map[u],
                canonical_bytes[u],
                None,
                wasmer_bin=wasmer_bin,
                runtimes_dir=runtimes_dir,
            ): u
            for u in ids
        }
        for fut in concurrent.futures.as_completed(futs):
            u = futs[fut]
            r = fut.result()
            got_sha = sha256_bytes(r.stdout)
            ok = r.ok and got_sha == canonical_sha[u]
            self_checks.append({
                "lang": u,
                "ok": ok,
                "bytes": len(r.stdout),
                "expectedSha256": canonical_sha[u],
                "actualSha256": got_sha,
                "elapsedMs": r.elapsed_ms,
                "stderr": r.stderr.decode("utf-8", errors="replace")[:300] if not ok else "",
            })
    self_checks.sort(key=lambda x: ids.index(str(x["lang"])))

    # 2. Direct N^2 transitions
    edge_results: dict[tuple[str, str], dict[str, object]] = {}
    emitted_outputs: dict[tuple[str, str], bytes] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {
            ex.submit(
                run_program,
                spec_map[u],
                canonical_bytes[u],
                v,
                wasmer_bin=wasmer_bin,
                runtimes_dir=runtimes_dir,
            ): (u, v)
            for u in ids
            for v in ids
        }
        for fut in concurrent.futures.as_completed(futs):
            u, v = futs[fut]
            r = fut.result()
            got_sha = sha256_bytes(r.stdout)
            ok = r.ok and got_sha == canonical_sha[v]
            emitted_outputs[(u, v)] = r.stdout
            edge_results[(u, v)] = {
                "from": u,
                "to": v,
                "ok": ok,
                "bytes": len(r.stdout),
                "expectedSha256": canonical_sha[v],
                "actualSha256": got_sha,
                "elapsedMs": r.elapsed_ms,
                "stderr": r.stderr.decode("utf-8", errors="replace")[:300] if not ok else "",
            }

    # 3. Two-hop oracle matrix (N^2 * N = 125 checks for N=5):
    #    Every emitted program G_{u->v} is executed in v's Wasm oracle against every w in K_N.
    oracle_checks: list[dict[str, object]] = []
    if verify_two_hop_oracles:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as ex:
            futs = {
                ex.submit(
                    run_program,
                    spec_map[v],
                    emitted_outputs[(u, v)],
                    w,
                    wasmer_bin=wasmer_bin,
                    runtimes_dir=runtimes_dir,
                ): (u, v, w)
                for u in ids
                for v in ids
                for w in ids
            }
            for fut in concurrent.futures.as_completed(futs):
                u, v, w = futs[fut]
                r = fut.result()
                got_sha = sha256_bytes(r.stdout)
                ok = r.ok and got_sha == canonical_sha[w]
                oracle_checks.append({
                    "origin": u,
                    "oracle": v,
                    "target": w,
                    "ok": ok,
                    "bytes": len(r.stdout),
                    "sha256": got_sha,
                    "elapsedMs": r.elapsed_ms,
                    "stderr": r.stderr.decode("utf-8", errors="replace")[:300] if not ok else "",
                })
        oracle_checks.sort(key=lambda x: (ids.index(str(x["origin"])), ids.index(str(x["oracle"])), ids.index(str(x["target"]))))

    # 4. Live chained Eulerian circuit (no canonical substitution between hops!)
    tour = mq.eulerian_tour
    euler_steps: list[dict[str, object]] = []
    current_bytes = canonical_bytes[tour[0]]
    for step_idx in range(len(tour) - 1):
        u = tour[step_idx]
        v = tour[step_idx + 1]
        r = run_program(
            spec_map[u],
            current_bytes,
            v,
            wasmer_bin=wasmer_bin,
            runtimes_dir=runtimes_dir,
        )
        got_sha = sha256_bytes(r.stdout)
        ok = r.ok and got_sha == canonical_sha[v]
        euler_steps.append({
            "step": step_idx + 1,
            "from": u,
            "to": v,
            "ok": ok,
            "bytes": len(r.stdout),
            "sha256": got_sha,
            "elapsedMs": r.elapsed_ms,
        })
        current_bytes = r.stdout
        if not ok:
            break

    edges_list = [edge_results[(u, v)] for u in ids for v in ids]
    direct_passed = sum(1 for e in edges_list if e["ok"])
    self_passed = sum(1 for s in self_checks if s["ok"])
    oracle_passed = sum(1 for o in oracle_checks if o["ok"])
    euler_passed = sum(1 for s in euler_steps if s["ok"])
    total_elapsed = round(time.perf_counter() - t_start, 2)

    all_ok = (
        direct_passed == len(edges_list)
        and self_passed == len(self_checks)
        and oracle_passed == len(oracle_checks)
        and euler_passed == len(tour) - 1
        and len(euler_steps) == len(tour) - 1
    )

    return {
        "allPassed": all_ok,
        "wasmerVersion": "7.6.0",
        "elapsedSeconds": total_elapsed,
        "counts": {
            "languages": len(ids),
            "selfQuines": len(self_checks),
            "selfQuinesPassed": self_passed,
            "directEdges": len(edges_list),
            "directEdgesPassed": direct_passed,
            "oracleChecks": len(oracle_checks),
            "oraclePassed": oracle_passed,
            "eulerianEdges": len(tour) - 1,
            "eulerianPassed": euler_passed,
        },
        "eulerianTour": list(tour),
        "selfChecks": self_checks,
        "edges": edges_list,
        "oracleChecks": oracle_checks,
        "eulerianSteps": euler_steps,
    }
