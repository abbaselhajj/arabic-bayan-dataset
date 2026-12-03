#!/usr/bin/env python3
"""Lightweight read-only local HTTP server for the Arabic Bayan BGRG Reviewer.

Serves ``tools/reviewer/bayan_bgrg_reviewer.html`` and exposes read-only JSON
endpoints for current repository stores (``data/*``), ``lexicons/frozen_urfiyya_lexicon.json``,
and optional compiler output files (``--passages``, ``--annotations``,
``--sidecars``, ``--quarantined``). Never mutates any dataset file.
"""

from __future__ import annotations

import argparse
import functools
import http.server
import json
from pathlib import Path
import socketserver
from typing import Any
from urllib.parse import urlparse


REPO_ROOT = Path(__file__).resolve().parent.parent
REVIEWER_HTML = REPO_ROOT / "tools" / "reviewer" / "bayan_bgrg_reviewer.html"
LEXICON_PATH = REPO_ROOT / "lexicons" / "frozen_urfiyya_lexicon.json"
REPO_STORES = (
    "gold_batch_03",
    "pilot_50",
    "wild_batch_01",
    "wild_batch_02",
    "samples",
)


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def load_store_payload(store_name: str) -> dict[str, Any]:
    if store_name not in REPO_STORES:
        raise KeyError(f"Unknown store: {store_name}")
    store_dir = REPO_ROOT / "data" / store_name
    passages = _read_jsonl(store_dir / "passages.jsonl")
    annotations = _read_jsonl(store_dir / "annotations.jsonl")
    return {
        "origin": f"repo:data/{store_name}",
        "store_name": store_name,
        "passages": passages,
        "annotations": annotations,
        "sidecars": [],
        "quarantined": [],
    }


def list_stores_metadata() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for name in REPO_STORES:
        store_dir = REPO_ROOT / "data" / name
        p_path = store_dir / "passages.jsonl"
        a_path = store_dir / "annotations.jsonl"
        p_count = len(_read_jsonl(p_path)) if p_path.exists() else 0
        a_count = len(_read_jsonl(a_path)) if a_path.exists() else 0
        out.append(
            {
                "name": name,
                "origin": f"repo:data/{name}",
                "passage_count": p_count,
                "annotation_count": a_count,
            }
        )
    return out


class ReviewerRequestHandler(http.server.BaseHTTPRequestHandler):
    """Read-only HTTP handler for the BGRG Arabic Reviewer."""

    def __init__(
        self,
        *args: Any,
        default_store: str = "gold_batch_03",
        custom_payload: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        self.default_store = default_store
        self.custom_payload = custom_payload
        super().__init__(*args, **kwargs)

    def log_message(self, format: str, *args: Any) -> None:
        # Keep console output clean unless debugging
        pass

    def _send_bytes(self, status: int, content_type: str, data: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, status: int, payload: Any) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, "application/json; charset=utf-8", raw)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path

        if path in ("/", "/index.html", "/bayan_bgrg_reviewer.html"):
            if not REVIEWER_HTML.exists():
                self._send_json(404, {"error": "Reviewer HTML not found"})
                return
            self._send_bytes(
                200,
                "text/html; charset=utf-8",
                REVIEWER_HTML.read_bytes(),
            )
            return

        if path == "/api/config":
            self._send_json(
                200,
                {
                    "default_store": self.default_store,
                    "has_custom": self.custom_payload is not None,
                    "stores": list_stores_metadata(),
                },
            )
            return

        if path == "/api/stores":
            self._send_json(200, {"stores": list_stores_metadata()})
            return

        if path == "/api/lexicon":
            if not LEXICON_PATH.exists():
                self._send_json(404, {"error": "Lexicon not found"})
                return
            self._send_bytes(
                200,
                "application/json; charset=utf-8",
                LEXICON_PATH.read_bytes(),
            )
            return

        if path == "/api/custom":
            if self.custom_payload is None:
                self._send_json(404, {"error": "No custom dataset configured"})
                return
            self._send_json(200, self.custom_payload)
            return

        if path.startswith("/api/store/"):
            store_name = path[len("/api/store/") :].strip("/")
            try:
                payload = load_store_payload(store_name)
            except KeyError:
                self._send_json(404, {"error": f"Unknown store '{store_name}'"})
                return
            self._send_json(200, payload)
            return

        self._send_json(404, {"error": f"Not found: {path}"})


class ReusableTCPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def build_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    default_store: str = "gold_batch_03",
    passages_path: Path | None = None,
    annotations_path: Path | None = None,
    sidecars_path: Path | None = None,
    quarantined_path: Path | None = None,
) -> ReusableTCPServer:
    custom_payload: dict[str, Any] | None = None
    if any(p is not None for p in (passages_path, annotations_path, sidecars_path, quarantined_path)):
        custom_payload = {
            "origin": "cli:custom_files",
            "store_name": "custom_cli",
            "passages": _read_jsonl(passages_path) if passages_path else [],
            "annotations": _read_jsonl(annotations_path) if annotations_path else [],
            "sidecars": _read_jsonl(sidecars_path) if sidecars_path else [],
            "quarantined": _read_jsonl(quarantined_path) if quarantined_path else [],
        }

    handler = functools.partial(
        ReviewerRequestHandler,
        default_store=default_store,
        custom_payload=custom_payload,
    )
    return ReusableTCPServer((host, port), handler)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Launch the read-only local Arabic Bayan BGRG Reviewer server."
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    parser.add_argument(
        "--store",
        default="gold_batch_03",
        choices=REPO_STORES,
        help="Default repository store to load (default: gold_batch_03)",
    )
    parser.add_argument("--passages", type=Path, default=None, help="Optional passages.jsonl")
    parser.add_argument("--annotations", type=Path, default=None, help="Optional annotations.jsonl")
    parser.add_argument("--sidecars", type=Path, default=None, help="Optional evidence_sidecars.jsonl")
    parser.add_argument("--quarantined", type=Path, default=None, help="Optional quarantined.jsonl")
    args = parser.parse_args()

    server = build_server(
        host=args.host,
        port=args.port,
        default_store=args.store,
        passages_path=args.passages,
        annotations_path=args.annotations,
        sidecars_path=args.sidecars,
        quarantined_path=args.quarantined,
    )
    actual_port = server.server_address[1]
    print(f"Arabic Bayan BGRG Reviewer running at http://{args.host}:{actual_port}/")
    print(f"Default store: {args.store} (read-only)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down reviewer server.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
