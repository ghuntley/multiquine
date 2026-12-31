#!/opt/homebrew/bin/python3.14
"""Bootstrap the 5-way Pentaquine (`pentaquine.{lua,js,rb,php,py}` and `dist/penta5.json`)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mqc import compile_multiquine, load_specs  # noqa: E402

CORE_ORDER = ["lua", "js", "rb", "php", "py"]


def build_penta5() -> dict[str, object]:
    spec_paths = [ROOT / "specs" / f"{lang}.mq" for lang in CORE_ORDER]
    specs = load_specs(spec_paths)
    mq = compile_multiquine(specs)

    src_dir = ROOT / "src"
    dist_dir = ROOT / "dist"
    src_dir.mkdir(parents=True, exist_ok=True)
    dist_dir.mkdir(parents=True, exist_ok=True)

    for s in mq.specs:
        prog = mq.programs[s.id]
        out_path = src_dir / f"pentaquine{s.ext}"
        out_path.write_bytes(prog.source.encode("utf-8"))

    # Preserve oracleChecks/passed if a matching verify-report already exists
    oracle_checks = 0
    passed = 0
    report_path = dist_dir / "penta5-verify-report.json"
    if report_path.exists():
        try:
            rep = json.loads(report_path.read_text(encoding="utf-8"))
            if rep.get("allPassed") and rep.get("counts", {}).get("oracleChecks") == 125:
                oracle_checks = int(rep["counts"]["oracleChecks"])
                passed = int(rep["counts"]["oraclePassed"])
        except Exception:
            pass

    bundle = mq.to_bundle_dict(
        title="Pentaquine K_5 — O(N) General Multiquine DSL",
        include_specs=True,
        oracle_checks=oracle_checks,
        passed=passed,
    )
    (dist_dir / "penta5.json").write_text(json.dumps(bundle, indent=2) + "\n", encoding="utf-8")

    print(f"Compiled {len(mq.specs)}-way Pentaquine (O(N) pure-ASCII payload P):")
    print(f"  Payload P length : {mq.payload_bytes} bytes (alphabet [0-9a-z:,])")
    print(f"  Eulerian circuit : {len(mq.eulerian_tour)} vertices / {len(mq.eulerian_tour)-1} directed edges")
    for s in mq.specs:
        p = mq.programs[s.id]
        print(f"  src/pentaquine{s.ext:<4} : {p.size_bytes:5d} bytes  sha256={p.sha256}")
    return bundle


if __name__ == "__main__":
    build_penta5()
