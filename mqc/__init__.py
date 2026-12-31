"""General O(N) Multiquine DSL compiler and verifier (`mqc`)."""

from .dsl import LanguageSpec, load_spec, load_specs, parse_spec, format_spec
from .compiler import CompiledMultiquine, compile_multiquine, build_eulerian_circuit

__all__ = [
    "LanguageSpec",
    "CompiledMultiquine",
    "load_spec",
    "load_specs",
    "parse_spec",
    "format_spec",
    "compile_multiquine",
    "build_eulerian_circuit",
]
