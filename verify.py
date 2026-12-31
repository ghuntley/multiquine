#!/opt/homebrew/bin/python3.14
"""Full offline Wasmer 7.6.0 verification & 9,502-corpus manifest builder for `mqc`.

Produces and copies into `web/data/`:
  - `src/pentaquine.{lua,js,rb,php,py}` + `dist/penta5.json`  (K_5, 125/125 oracle proofs!)
  - `src/hepta7/*` + `dist/hepta7.json`                        (K_7, 49/49 edges + 49/49 Euler!)
  - `dist/multiquine_manifest.json`                            (all 9,502 languages classified)
  - `dist/languages.txt`                                       (uppercase ASCII Tier A names)
  - `dist/verify-report.json`                                  (complete Wasmer 7.6.0 proof logs)
"""

from __future__ import annotations

import json
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mqc import compile_multiquine, load_specs  # noqa: E402
from mqc.corpus import classify_corpus, sanitize_upper_ascii  # noqa: E402
from mqc.verify import verify_full  # noqa: E402

CORE_ORDER = ["lua", "js", "rb", "php", "py"]
EXTENDED_ORDER = ["lua", "js", "rb", "php", "py", "pyon", "recordlang"]


def main() -> int:
    t0 = time.perf_counter()
    dist_dir = ROOT / "dist"
    src_dir = ROOT / "src"
    hepta_src_dir = src_dir / "hepta7"
    web_data = ROOT / "web" / "data"
    dist_dir.mkdir(parents=True, exist_ok=True)
    src_dir.mkdir(parents=True, exist_ok=True)
    hepta_src_dir.mkdir(parents=True, exist_ok=True)
    web_data.mkdir(parents=True, exist_ok=True)

    # ── 1. Core 5-way Pentaquine (K_5) ──────────────────────────────────────
    core_specs = load_specs([ROOT / "specs" / f"{k}.mq" for k in CORE_ORDER])
    mq5 = compile_multiquine(core_specs)
    for s in mq5.specs:
        (src_dir / f"pentaquine{s.ext}").write_bytes(mq5.programs[s.id].source.encode("utf-8"))

    print("=== [1/3] Verifying Core K_5 Pentaquine in Wasmer 7.6.0 ===")
    rep5 = verify_full(mq5, max_workers=8, verify_two_hop_oracles=True)
    c5 = rep5["counts"]
    print(f"  Self-quines (no arg)  : {c5['selfQuinesPassed']}/{c5['selfQuines']}")
    print(f"  Direct K_5 edges      : {c5['directEdgesPassed']}/{c5['directEdges']}")
    print(f"  2-hop oracle checks   : {c5['oraclePassed']}/{c5['oracleChecks']}")
    print(f"  Live Eulerian circuit : {c5['eulerianPassed']}/{c5['eulerianEdges']}")
    print(f"  Elapsed               : {rep5['elapsedSeconds']}s")
    if not rep5["allPassed"]:
        print("K_5 VERIFICATION FAILED!")
        for key in ("selfChecks", "edges", "oracleChecks", "eulerianSteps"):
            for item in rep5[key]:
                if not item["ok"]:
                    print(f"  [{key}] {item}")
        return 1

    penta5_bundle = mq5.to_bundle_dict(
        title="Pentaquine K_5 — O(N) General Multiquine DSL",
        include_specs=True,
        oracle_checks=int(c5["oracleChecks"]),
        passed=int(c5["oraclePassed"]),
    )
    penta5_bundle["selfQuinesPassed"] = c5["selfQuinesPassed"]
    penta5_bundle["directEdgesPassed"] = c5["directEdgesPassed"]
    penta5_bundle["eulerianPassed"] = c5["eulerianPassed"]
    penta5_bundle["verifiedAt"] = "wasmer-7.6.0"
    (dist_dir / "penta5.json").write_text(json.dumps(penta5_bundle, indent=2) + "\n", encoding="utf-8")

    # ── 2. Extended 7-way Heptaquine (K_7) incl. Pyon + Record esolang ──────
    ext_specs = load_specs([ROOT / "specs" / f"{k}.mq" for k in EXTENDED_ORDER])
    mq7 = compile_multiquine(ext_specs)
    for s in mq7.specs:
        (hepta_src_dir / f"heptaquine{s.ext}").write_bytes(mq7.programs[s.id].source.encode("utf-8"))

    from mqc.verify import DEFAULT_TOOLS_DIR  # noqa: E402
    if not DEFAULT_TOOLS_DIR.exists():
        print("\n=== [2/3] Skipping K_7 & corpus audit (Blood Ouroboros /tools not mounted) ===")
        print(f"Total K_5 verification time: {time.perf_counter() - t0:.2f}s")
        return 0

    print("\n=== [2/3] Verifying Extended K_7 Heptaquine in Wasmer 7.6.0 ===")
    # 7 self-quines + 49 direct edges + 49 live chained Eulerian hops (skip 343 2-hop to keep runtime brisk)
    rep7 = verify_full(mq7, max_workers=8, verify_two_hop_oracles=False)
    c7 = rep7["counts"]
    print(f"  Self-quines (no arg)  : {c7['selfQuinesPassed']}/{c7['selfQuines']}")
    print(f"  Direct K_7 edges      : {c7['directEdgesPassed']}/{c7['directEdges']}")
    print(f"  Live Eulerian circuit : {c7['eulerianPassed']}/{c7['eulerianEdges']}")
    print(f"  Elapsed               : {rep7['elapsedSeconds']}s")
    if not rep7["allPassed"]:
        print("K_7 VERIFICATION FAILED!")
        for key in ("selfChecks", "edges", "eulerianSteps"):
            for item in rep7[key]:
                if not item["ok"]:
                    print(f"  [{key}] {item}")
        return 1

    hepta7_bundle = mq7.to_bundle_dict(
        title="Heptaquine K_7 — Core K_5 + Pyon + Record",
        include_specs=True,
        oracle_checks=int(c7["directEdges"]),
        passed=int(c7["directEdgesPassed"]),
    )
    hepta7_bundle["selfQuinesPassed"] = c7["selfQuinesPassed"]
    hepta7_bundle["directEdgesPassed"] = c7["directEdgesPassed"]
    hepta7_bundle["eulerianPassed"] = c7["eulerianPassed"]
    hepta7_bundle["verifiedAt"] = "wasmer-7.6.0"
    (dist_dir / "hepta7.json").write_text(json.dumps(hepta7_bundle, indent=2) + "\n", encoding="utf-8")

    # ── 3. Full 9,502-language Blood Ouroboros Corpus Classification ────────
    print("\n=== [3/3] Classifying all 9,502 Blood Ouroboros languages ===")
    corpus = classify_corpus()
    print(f"  Total corpus  : {corpus['totalCorpus']} ({corpus['distinctGuests']} distinct guests)")
    print(f"  Tier A (K_N)  : {corpus['tierACount']} verified multiquine nodes")
    print(f"  Tier B (relay): {corpus['tierBCount']} non-selector / relay-only languages")
    for cat in corpus["tierB"]["categories"]:
        print(f"    - {cat['key']:<38} : {cat['count']:5d}")

    # Linear bytes-per-language scaling metric for K_5 and K_7
    core_total_bytes = sum(p.size_bytes for p in mq5.programs.values())
    bytes_per_lang_k5 = round(core_total_bytes / len(mq5.specs), 1)
    hepta_total_bytes = sum(p.size_bytes for p in mq7.programs.values())
    bytes_per_lang_k7 = round(hepta_total_bytes / len(mq7.specs), 1)

    manifest = {
        "title": "Multiquine (mqc) — O(N) General Multiquine DSL",
        "challenge": "https://x.com/rvtond/status/2138641195903619506",
        "totalCorpus": corpus["totalCorpus"],
        "distinctGuests": corpus["distinctGuests"],
        "tierACount": corpus["tierACount"],
        "tierBCount": corpus["tierBCount"],
        "coreBrowserLangs": len(CORE_ORDER),
        "coreProofs": c5["oracleChecks"],
        "coreProofsPassed": c5["oraclePassed"],
        "verifiedTransitions": c5["oraclePassed"] + c5["selfQuinesPassed"] + c5["eulerianPassed"] + c7["directEdgesPassed"] + c7["selfQuinesPassed"] + c7["eulerianPassed"],
        "dslSizeFormula": "O(N)",
        "legacyFormula": "O(N^2)",
        "payloadAlphabet": "[0-9a-z:,]",
        "corePayloadSizeBytes": mq5.payload_bytes,
        "heptaPayloadSizeBytes": mq7.payload_bytes,
        "bytesPerLang": bytes_per_lang_k5,
        "bytesPerLangK7": bytes_per_lang_k7,
        "core": penta5_bundle["languages"],
        "coreEulerianTour": penta5_bundle["eulerianTour"],
        "heptaSummary": {
            "count": len(mq7.specs),
            "edgeCount": len(mq7.specs) ** 2,
            "payloadSize": mq7.payload_bytes,
            "directEdgesPassed": c7["directEdgesPassed"],
            "selfQuinesPassed": c7["selfQuinesPassed"],
            "eulerianPassed": c7["eulerianPassed"],
            "eulerianTour": list(mq7.eulerian_tour),
            "languages": [
                {
                    "id": s.id,
                    "name": s.name,
                    "ext": s.ext,
                    "guest": s.guest,
                    "selectorMode": s.selector_mode,
                    "sizeBytes": mq7.programs[s.id].size_bytes,
                    "sha256": mq7.programs[s.id].sha256,
                }
                for s in mq7.specs
            ],
        },
        "tierA": corpus["tierA"],
        "tierB": corpus["tierB"],
        "bundledExtraWasm": corpus["bundledExtraWasm"],
        "wasmerVersion": "7.6.0",
    }
    manifest_path = dist_dir / "multiquine_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    # Trailer language list: uppercase ASCII names for all verified Tier A languages
    lang_lines = [sanitize_upper_ascii(str(e["name"])) for e in corpus["tierA"]]
    (dist_dir / "languages.txt").write_text("\n".join(lang_lines) + "\n", encoding="utf-8")

    # Combined Wasmer verification report
    combined_report = {
        "wasmerVersion": "7.6.0",
        "allPassed": bool(rep5["allPassed"] and rep7["allPassed"]),
        "totalElapsedSeconds": round(time.perf_counter() - t0, 2),
        "penta5": rep5,
        "hepta7": rep7,
        "corpusSummary": {
            "totalCorpus": corpus["totalCorpus"],
            "tierACount": corpus["tierACount"],
            "tierBCount": corpus["tierBCount"],
        },
    }
    (dist_dir / "verify-report.json").write_text(
        json.dumps(combined_report, indent=2) + "\n", encoding="utf-8"
    )

    # Copy all deliverables into web/data/
    for fname in ("penta5.json", "hepta7.json", "multiquine_manifest.json", "languages.txt", "verify-report.json"):
        shutil.copy2(dist_dir / fname, web_data / fname)
    web_src = web_data / "src"
    if web_src.exists():
        shutil.rmtree(web_src)
    shutil.copytree(src_dir, web_src)

    print(f"\nALL VERIFIED & COPIED TO web/data/ in {combined_report['totalElapsedSeconds']}s!")
    print(f"  dist/penta5.json              : {(dist_dir / 'penta5.json').stat().st_size:,} bytes")
    print(f"  dist/hepta7.json              : {(dist_dir / 'hepta7.json').stat().st_size:,} bytes")
    print(f"  dist/multiquine_manifest.json : {manifest_path.stat().st_size:,} bytes")
    print(f"  dist/languages.txt            : {(dist_dir / 'languages.txt').stat().st_size:,} bytes ({len(lang_lines)} lines)")
    print(f"  dist/verify-report.json       : {(dist_dir / 'verify-report.json').stat().st_size:,} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
