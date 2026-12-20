"""Loopback-only release QA feed. Never use to serve production updates."""
import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


def run(args):
    if not re.fullmatch(r"[a-f0-9]{32}", args.fixture_id):
        raise ValueError("Invalid release gate fixture id")
    installer = args.installer.resolve(strict=True)
    meta = json.loads(args.manifest.read_bytes())
    version = meta["version"]
    if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("Invalid pinned target version")
    if installer.name != f"Sunday_{version}_x64-setup.exe":
        raise ValueError("Installer name does not match pinned version")
    with installer.open("rb") as src:
        digest = hashlib.file_digest(src, "sha256").hexdigest()
    if digest != meta["sha256"] or installer.stat().st_size != meta["size"]:
        raise ValueError("Local installer does not match the staged manifest")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, _format, *_args):
            pass

        def do_CONNECT(self):
            # An explicit test-profile proxy. No DNS, tunnelling, or TLS impersonation.
            self.send_error(403)

        def do_HEAD(self):
            self.serve_content(False)

        def do_GET(self):
            self.serve_content(True)

        def serve_content(self, send_body):
            path = urlsplit(self.path).path
            if self.path != path or self.headers.get("Host") != f"127.0.0.1:{server.server_port}":
                self.send_error(403)
                return
            if path == "/desktop-update.json":
                body = json.dumps(feed).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if send_body:
                    self.wfile.write(body)
                print("manifest " + version, flush=True)
                return
            if path != f"/{installer.name}":
                self.send_error(404)
                return
            start, end = 0, meta["size"] - 1
            interval = self.headers.get("Range")
            if interval:
                m = re.fullmatch(r"bytes=(\d+)-(\d*)", interval)
                if not m:
                    self.send_error(416)
                    return
                start = int(m[1])
                if m[2]:
                    end = min(end, int(m[2]))
                if start > end:
                    self.send_error(416)
                    return
            self.send_response(206 if interval else 200)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Type", "application/octet-stream")
            total = end - start + 1
            self.send_header("Content-Length", str(total))
            if interval:
                self.send_header("Content-Range", f"bytes {start}-{end}/{meta['size']}")
            self.end_headers()
            if send_body:
                try:
                    with installer.open("rb") as f:
                        f.seek(start)
                        remaining = total
                        while remaining:
                            chunk = f.read(min(256 * 1024, remaining))
                            if not chunk:
                                raise RuntimeError("Pinned installer changed during transfer")
                            self.wfile.write(chunk)
                            remaining -= len(chunk)
                    print(f"sent {start}-{end}", flush=True)
                except (BrokenPipeError, ConnectionResetError):
                    print(f"client interrupted {start}-{end}", flush=True)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        url = f"http://127.0.0.1:{server.server_port}"
        feed = {**meta, "download_url": f"{url}/{installer.name}",
                "release_url": f"{url}/desktop-update.json",
                "release_notes": f"Sunday release fixture {args.fixture_id}"}
        ready = args.port.with_suffix(".ready")
        ready.write_text(str(server.server_port), encoding="ascii")
        ready.replace(args.port)
        server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--installer", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--port", type=Path, required=True)
    parser.add_argument("--fixture-id", required=True)
    run(parser.parse_args())
