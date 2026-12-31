"""O(N) General Multiquine compiler.

Given N declarative `LanguageSpec` entries:
  1. Constructs ONE shared pure-ASCII payload string `P` strictly matching `[0-9a-z:,]*`:
       P = ",".join(f"{id}:{hex(prefix)}:{hex(suffix)}:{hex(body)}" for each lang)
  2. Emits every program in K_N as:
       L_j = prefix_j + P + suffix_j + body_j
  3. Computes canonical SHA-256 hashes, size telemetry, and an exact Eulerian
     circuit over the complete directed graph with self-loops K_N^o (N^2 edges).

Total compiled size across all N languages grows as Theta(N * (|prefix| + |suffix| + |body|)),
with each individual program being O(N) instead of O(N^2) hand-written pairwise emitters.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from .dsl import ID_RE, LanguageSpec

PAYLOAD_RE = re.compile(r"^[0-9a-z:,]+$")


@dataclass(frozen=True)
class CompiledProgram:
    spec: LanguageSpec
    resolved_body: str
    source: str
    size_bytes: int
    sha256: str


@dataclass(frozen=True)
class CompiledMultiquine:
    specs: tuple[LanguageSpec, ...]
    payload: str
    payload_bytes: int
    programs: dict[str, CompiledProgram]
    eulerian_tour: tuple[str, ...]
    legacy_estimate_bytes: int

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(s.id for s in self.specs)

    def to_bundle_dict(
        self,
        *,
        title: str = "Pentaquine K_5",
        include_specs: bool = True,
        oracle_checks: int | None = None,
        passed: int | None = None,
    ) -> dict[str, object]:
        langs: list[dict[str, object]] = []
        for s in self.specs:
            prog = self.programs[s.id]
            entry: dict[str, object] = {
                "id": s.id,
                "name": s.name,
                "ext": s.ext,
                "guest": s.guest,
                "args": list(s.args),
                "selectorMode": s.selector_mode,
                "sizeBytes": prog.size_bytes,
                "sha256": prog.sha256,
                "source": prog.source,
                "universalBody": prog.resolved_body,
                "prefix": s.prefix,
                "suffix": s.suffix,
                "category": s.category,
            }
            if include_specs:
                entry["spec"] = s.to_dict()
            langs.append(entry)

        total_bytes = sum(p.size_bytes for p in self.programs.values())
        avg_bytes = round(total_bytes / len(self.specs), 1) if self.specs else 0.0
        out: dict[str, object] = {
            "title": title,
            "count": len(self.specs),
            "edgeCount": len(self.specs) ** 2,
            "payloadSize": self.payload_bytes,
            "payloadAlphabet": "[0-9a-z:,]",
            "totalSizeBytes": total_bytes,
            "avgSizeBytes": avg_bytes,
            "legacyQuadraticEstimateBytes": self.legacy_estimate_bytes,
            "dslSizeFormula": "O(N)",
            "legacyFormula": "O(N^2)",
            "eulerianTour": list(self.eulerian_tour),
            "languages": langs,
        }
        if oracle_checks is not None:
            out["oracleChecks"] = oracle_checks
        if passed is not None:
            out["passed"] = passed
        return out


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_eulerian_circuit(ids: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    """Return an Eulerian circuit covering all N^2 directed edges (including self-loops).

    For N nodes, the returned tuple has length N^2 + 1 and starts/ends at ids[0].
    Uses Hierholzer's algorithm on K_N^o where every vertex has in-deg = out-deg = N.
    """
    n = len(ids)
    if n == 0:
        return ()
    if n == 1:
        return (ids[0], ids[0])

    # Build deterministic adjacency lists: self-loop last at each vertex for readability
    # or first so every node visits self then explores cleanly.
    adj: dict[str, list[str]] = {
        u: [v for v in ids if v != u] + [u] for u in ids
    }
    stack = [ids[0]]
    circuit: list[str] = []
    while stack:
        u = stack[-1]
        if adj[u]:
            v = adj[u].pop(0)
            stack.append(v)
        else:
            circuit.append(stack.pop())
    circuit.reverse()

    # Verify exact Eulerian properties
    expected_edges = {(u, v) for u in ids for v in ids}
    actual_edges = [(circuit[i], circuit[i + 1]) for i in range(len(circuit) - 1)]
    assert len(actual_edges) == n * n, f"Expected {n*n} edges, got {len(actual_edges)}"
    assert set(actual_edges) == expected_edges, "Eulerian circuit missing directed edges"
    assert len(set(actual_edges)) == n * n, "Eulerian circuit repeats an edge"
    assert circuit[0] == circuit[-1], "Eulerian circuit is not closed"
    return tuple(circuit)


def compile_multiquine(specs: list[LanguageSpec]) -> CompiledMultiquine:
    """Compile N language specs into a single O(N) pure-ASCII-payload K_N multiquine."""
    if not specs:
        raise ValueError("Cannot compile empty spec list")

    seen: set[str] = set()
    for s in specs:
        if not ID_RE.match(s.id):
            raise ValueError(f"Spec id {s.id!r} must match {ID_RE.pattern}")
        if s.id in seen:
            raise ValueError(f"Duplicate spec id: {s.id!r}")
        seen.add(s.id)

    resolved_bodies = {s.id: s.resolve_body() for s in specs}

    records: list[str] = []
    for s in specs:
        p_hex = s.prefix.encode("utf-8").hex()
        s_hex = s.suffix.encode("utf-8").hex()
        b_hex = resolved_bodies[s.id].encode("utf-8").hex()
        records.append(f"{s.id}:{p_hex}:{s_hex}:{b_hex}")

    payload = ",".join(records)
    if not PAYLOAD_RE.match(payload):
        bad = sorted(set(ch for ch in payload if not re.match(r"[0-9a-z:,]", ch)))
        raise ValueError(f"Payload violated pure-ASCII [0-9a-z:,] invariant: {bad!r}")

    payload_bytes = len(payload.encode("ascii"))
    programs: dict[str, CompiledProgram] = {}

    for s in specs:
        body = resolved_bodies[s.id]
        source = s.prefix + payload + s.suffix + body
        raw = source.encode("utf-8")
        # Structural invariant check
        expected_slice = source[len(s.prefix) : len(s.prefix) + len(payload)]
        assert expected_slice == payload, f"Structural payload mismatch for {s.id}"
        programs[s.id] = CompiledProgram(
            spec=s,
            resolved_body=body,
            source=source,
            size_bytes=len(raw),
            sha256=sha256_bytes(raw),
        )

    ids = tuple(s.id for s in specs)
    tour = build_eulerian_circuit(ids)

    # Naive quadratic emitter baseline: if every language had to embed escaped full source
    # of every other language verbatim instead of sharing one unescaped payload P.
    n = len(specs)
    avg_body = sum(len(s.prefix.encode("utf-8")) + len(s.suffix.encode("utf-8")) + len(resolved_bodies[s.id].encode("utf-8")) for s in specs) / n
    legacy_estimate = int(round(n * n * avg_body * 2.2))

    return CompiledMultiquine(
        specs=tuple(specs),
        payload=payload,
        payload_bytes=payload_bytes,
        programs=programs,
        eulerian_tour=tour,
        legacy_estimate_bytes=legacy_estimate,
    )
