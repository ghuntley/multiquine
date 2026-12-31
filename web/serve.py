#!/usr/bin/env python3
"""Local HTTP server for Multiquine (mqc) 3D Pentagram & Live Wasm Visualiser.

- Serves web/ on 0.0.0.0:8765 (never conflicts with Blood Ouroboros on 8764)
- Maps ./runtimes/<file> from web/runtimes/ with transparent fallback to ../runtimes/
- Sends COOP/COEP/CORP headers so SharedArrayBuffer works for wasixcc guests (lua.wasm)
- Supports ETag caching, HEAD requests, proper MIME types, and HTTP Range requests for MP4
"""
from __future__ import annotations

import hashlib
import http.server
import mimetypes
import os
import re
import sys
from pathlib import Path

WEB_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = WEB_DIR.parent
FALLBACK_RUNTIMES = PROJECT_ROOT / "runtimes"

mimetypes.add_type("application/wasm", ".wasm")
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/javascript", ".mjs")
mimetypes.add_type("video/mp4", ".mp4")
mimetypes.add_type("application/json", ".json")
mimetypes.add_type("image/png", ".png")
mimetypes.add_type("image/svg+xml", ".svg")


def make_etag(path: Path) -> str:
    st = path.stat()
    raw = f"{st.st_ino}:{st.st_size}:{st.st_mtime_ns}".encode("utf-8")
    return f'"{hashlib.sha256(raw).hexdigest()[:16]}"'


class MultiquineHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _add_common_headers(self, clean_path: str) -> None:
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Embedder-Policy", "require-corp")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        if "/runtimes/" in clean_path or clean_path.endswith(".wasm"):
            self.send_header("Cache-Control", "public, max-age=86400")
        elif clean_path.endswith((".mp4", ".png")):
            self.send_header("Cache-Control", "public, max-age=3600")
        else:
            self.send_header("Cache-Control", "no-cache")

    def _resolve_file(self, raw_path: str) -> tuple[Path | None, str]:
        clean = raw_path.split("?", 1)[0].split("#", 1)[0]
        # Allow local preview at both / and /art/multiquine/
        if clean.startswith("/art/multiquine/"):
            clean = clean[len("/art/multiquine") :]
        elif clean == "/art/multiquine":
            clean = "/"

        rel = clean.lstrip("/") or "index.html"
        web_root = WEB_DIR.resolve()
        candidate = (web_root / rel).resolve()
        if str(candidate).startswith(str(web_root)) and candidate.is_file():
            return candidate, clean

        # Fallback for ./runtimes/<name>.wasm -> ../runtimes/<name>.wasm
        if rel.startswith("runtimes/"):
            rt_rel = rel[len("runtimes/") :]
            rt_root = FALLBACK_RUNTIMES.resolve()
            rt_candidate = (rt_root / rt_rel).resolve()
            if str(rt_candidate).startswith(str(rt_root)) and rt_candidate.is_file():
                return rt_candidate, clean

        return None, clean

    def _serve(self, head_only: bool) -> None:
        target, clean = self._resolve_file(self.path)
        if target is None:
            self.send_response(404)
            self._add_common_headers(clean)
            body = b"404 Not Found\n"
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if not head_only:
                self.wfile.write(body)
            return

        file_size = target.stat().st_size
        etag = make_etag(target)
        ctype, _ = mimetypes.guess_type(str(target))
        if target.suffix == ".wasm":
            ctype = "application/wasm"
        elif target.suffix == ".js":
            ctype = "application/javascript; charset=utf-8"
        elif not ctype:
            ctype = "application/octet-stream"

        if_none_match = self.headers.get("If-None-Match")
        if if_none_match and if_none_match.strip() == etag and not self.headers.get("Range"):
            self.send_response(304)
            self._add_common_headers(clean)
            self.send_header("ETag", etag)
            self.end_headers()
            return

        rng = self.headers.get("Range")
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng.strip())
            if m:
                start = int(m.group(1)) if m.group(1) else 0
                end = int(m.group(2)) if m.group(2) else file_size - 1
                end = min(end, file_size - 1)
                if start > end or start >= file_size:
                    self.send_response(416)
                    self._add_common_headers(clean)
                    self.send_header("Content-Range", f"bytes */{file_size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                length = end - start + 1
                self.send_response(206)
                self._add_common_headers(clean)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("ETag", etag)
                self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
                self.send_header("Content-Length", str(length))
                self.end_headers()
                if not head_only:
                    self._stream_range(target, start, length)
                return

        self.send_response(200)
        self._add_common_headers(clean)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("ETag", etag)
        self.send_header("Content-Length", str(file_size))
        self.end_headers()
        if not head_only:
            self._stream_range(target, 0, file_size)

    def _stream_range(self, path: Path, start: int, length: int) -> None:
        with path.open("rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                chunk = f.read(min(65536, remaining))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    break
                remaining -= len(chunk)

    def do_GET(self) -> None:
        self._serve(head_only=False)

    def do_HEAD(self) -> None:
        self._serve(head_only=True)

    def log_message(self, fmt: str, *args) -> None:
        if os.environ.get("MQ_VERBOSE_LOG"):
            sys.stderr.write(f"[mq-web] {self.address_string()} - {fmt % args}\n")


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    host = os.environ.get("MQ_HOST", "0.0.0.0")
    server = http.server.ThreadingHTTPServer((host, port), MultiquineHandler)
    print(f"Multiquine (mqc) server listening on http://{host}:{port}/", flush=True)
    print(f"  web dir:           {WEB_DIR}", flush=True)
    print(f"  runtimes fallback: {FALLBACK_RUNTIMES}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
