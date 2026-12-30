#!/usr/bin/env python3

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
SOLVER = ROOT / "solver" / "challenge"
MACHINE = os.environ.get("MACHINE", "")

PORT = int(os.environ.get("PORT", 6767))
BIND = os.environ.get("BIND", "0.0.0.0")
MAX_ACTIVE = int(os.environ.get("MAX_ACTIVE", 8))
QUEUE_WAIT = float(os.environ.get("QUEUE_WAIT", 30))
SOLVE_TIMEOUT = 60
MAX_BATCH = 32
POOL_SIZE = int(os.environ.get("POOL_SIZE", 4))
POOL_TTL = float(os.environ.get("POOL_TTL", 240))
POOL_MAX_KEYS = int(os.environ.get("POOL_MAX_KEYS", 32))
POOL_WORKERS = int(os.environ.get("POOL_WORKERS", 2))
V8_FLAGS = os.environ.get("V8_FLAGS", "--no-lazy --initial-old-space-size=256")

_active = 0
_active_lock = threading.Lock()
_request_active = 0
_background_active = 0
_request_lock = threading.Lock()
_slots = threading.BoundedSemaphore(MAX_ACTIVE)
_executor = ThreadPoolExecutor(max_workers=MAX_ACTIVE)
_pool = {}
_pool_lock = threading.Lock()
_pool_filling = {}
_pool_executor = ThreadPoolExecutor(max_workers=max(1, min(POOL_WORKERS, MAX_ACTIVE)))


def _pool_key(url: str, sitekey: str, params: dict) -> tuple:
    parsed = urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else url
    return (origin, sitekey, params["proxy"], params["action"], params["cdata"],
            params["country"], params["synthetic"])


def _pool_take(key: tuple, n: int = 1) -> list:
    if POOL_SIZE <= 0:
        return []
    now = time.time()
    out = []
    with _pool_lock:
        items = _pool.get(key)
        if not items:
            return []
        fresh = [(token, at) for token, at in items if now - at <= POOL_TTL]
        while fresh and len(out) < n:
            out.append(fresh.pop(0)[0])
        if fresh:
            _pool[key] = fresh
        else:
            _pool.pop(key, None)
    return out


def _pool_put(key: tuple, token: str):
    now = time.time()
    with _pool_lock:
        if key not in _pool and len(_pool) >= POOL_MAX_KEYS:
            return
        items = _pool.setdefault(key, [])
        items[:] = [(item, at) for item, at in items if now - at <= POOL_TTL]
        items.append((token, now))


def _pool_refill(key: tuple, url: str, sitekey: str, params: dict):
    if POOL_SIZE <= 0:
        return
    now = time.time()
    with _pool_lock:
        items = _pool.get(key, [])
        count = sum(1 for _, at in items if now - at <= POOL_TTL)
        inflight = _pool_filling.get(key, 0)
        want = POOL_SIZE - count - inflight
        if want <= 0:
            return
        _pool_filling[key] = inflight + want

    def work():
        global _background_active
        try:
            while True:
                with _request_lock:
                    if _request_active + _background_active < MAX_ACTIVE - 1:
                        _background_active += 1
                        break
                time.sleep(0.1)
            try:
                result = _solve(url, sitekey, background=True, batch=True, **params)
                if result.get("success"):
                    _pool_put(key, result["token"])
            finally:
                with _request_lock:
                    _background_active -= 1
        finally:
            with _pool_lock:
                left = _pool_filling.get(key, 1) - 1
                if left > 0:
                    _pool_filling[key] = left
                else:
                    _pool_filling.pop(key, None)

    for _ in range(want):
        _pool_executor.submit(work)


def _truthy(value) -> bool:
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _solve(url: str, sitekey: str, proxy: str = "", action: str = "",
           cdata: str = "", timeout: int = 0, seed: str = "",
           country: str = "", synthetic: bool = False,
           background: bool = False, batch: bool = False) -> dict:
    global _active, _request_active
    if background:
        if not _slots.acquire(blocking=False):
            return {"success": False, "err": "server busy", "retry": True}
    else:
        with _request_lock:
            _request_active += 1
        if not _slots.acquire(timeout=QUEUE_WAIT):
            with _request_lock:
                _request_active -= 1
            return {"success": False, "err": "server busy", "retry": True}
    with _active_lock:
        _active += 1
    t0 = time.time()
    log_id = f"{int(t0 * 1000) % 100000:05d}"
    tail: list[str] = []
    try:
        cmd = [str(SOLVER), url, "--sitekey", sitekey, "--json"]
        if background:
            cmd = ["nice", "-n", "10"] + cmd
        if batch:
            cmd += ["--v8-flags", V8_FLAGS]
        if action:
            cmd += ["--action", action]
        if cdata:
            cmd += ["--cdata", cdata]
        if proxy:
            cmd += ["--proxy", proxy]
        if seed:
            cmd += ["--seed", str(seed)]
        if country:
            cmd += ["--country", country]
        if synthetic:
            cmd += ["--synthetic"]
        if MACHINE:
            cmd += ["--machine", MACHINE]
        if timeout:
            cmd += ["--wait", str(timeout)]
        proc_timeout = timeout + 15 if timeout else SOLVE_TIMEOUT
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            last = [t0]

            def follow(pipe):
                try:
                    for line in pipe:
                        now = time.time()
                        if line.strip():
                            text = line.strip()
                            print(f"[{log_id}] +{now - last[0]:5.2f}s  {text[:200]}", flush=True)
                            tail.append(text)
                            del tail[:-12]
                        last[0] = now
                except ValueError:
                    pass
            reader = threading.Thread(target=follow, args=(proc.stderr,), daemon=True)
            reader.start()
            out, _ = proc.communicate(timeout=proc_timeout)
            reader.join(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            print(f"[{log_id}] timeout", flush=True)
            return {"success": False, "err": "timeout"}
        data = {}
        raw = (out or "").strip()
        if raw:
            try:
                data = json.loads(raw.splitlines()[-1])
            except json.JSONDecodeError:
                data = {}
        token = data.get("turnstile")
        if data.get("cleared") and isinstance(token, str) and token.startswith("1."):
            print(f"[{log_id}] done in {time.time() - t0:.2f}s", flush=True)
            return {"success": True, "token": token, "time": round(time.time() - t0, 2)}
        err = (data.get("error") or data.get("verdict_text")
               or (tail[-1] if tail else "")
               or (raw.splitlines()[-1] if raw else "no output"))
        print(f"[{log_id}] FAILED in {time.time() - t0:.2f}s: {err[:200]}", flush=True)
        return {"success": False, "err": err[:200]}
    finally:
        with _active_lock:
            _active -= 1
        _slots.release()
        if not background:
            with _request_lock:
                _request_active -= 1


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _send(self, code: int, body: dict):
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _params(self, body: dict) -> dict:
        return {
            "proxy": str(body.get("proxy") or "").strip(),
            "action": str(body.get("action") or "").strip(),
            "cdata": str(body.get("cdata") or "").strip(),
            "seed": str(body.get("seed") or "").strip(),
            "country": str(body.get("country") or "").strip(),
            "synthetic": _truthy(body.get("synthetic")),
        }

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/solve":
            url, sitekey = q.get("url", ""), q.get("sitekey", "")
            if not url or not sitekey:
                self._send(400, {"success": False, "err": "url and sitekey are required"})
                return
            timeout = int(q["timeout"]) if q.get("timeout", "").isdigit() else 0
            params = self._params(q)
            key = _pool_key(url, sitekey, params)
            pooled = _pool_take(key, 1)
            if pooled:
                _pool_refill(key, url, sitekey, params)
                self._send(200, {"success": True, "token": pooled[0], "time": 0.0})
                return
            r = _solve(url, sitekey, timeout=timeout, batch=True, **params)
            if r.get("success"):
                _pool_refill(key, url, sitekey, params)
            self._send(429 if r.get("retry") else 200, r)
        elif u.path == "/health":
            with _active_lock:
                active = _active
            self._send(200, {"ok": True, "active": active, "maxActive": MAX_ACTIVE})
        else:
            self._send(404, {"ok": False, "err": "not found"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            self._send(400, {"success": False, "err": "bad json"})
            return
        url = (body.get("url") or "").strip()
        sitekey = (body.get("sitekey") or "").strip()
        if not url or not sitekey:
            self._send(400, {"success": False, "err": "url and sitekey are required"})
            return
        params = self._params(body)
        key = _pool_key(url, sitekey, params)
        if self.path == "/token":
            timeout = int(body["timeout"]) if str(body.get("timeout", "")).isdigit() else 0
            pooled = _pool_take(key, 1)
            if pooled:
                _pool_refill(key, url, sitekey, params)
                self._send(200, {"success": True, "token": pooled[0], "time": 0.0})
                return
            r = _solve(url, sitekey, timeout=timeout, batch=True, **params)
            if r.get("success"):
                _pool_refill(key, url, sitekey, params)
            self._send(200, r)
        elif self.path == "/tokens":
            try:
                n_req = max(1, min(int(body.get("n", 1)), MAX_BATCH))
            except (TypeError, ValueError):
                n_req = 1
            timeout = int(body["timeout"]) if str(body.get("timeout", "")).isdigit() else 0
            t0 = time.time()
            pooled = _pool_take(key, n_req)
            remaining = n_req - len(pooled)
            futs = [_executor.submit(_solve, url, sitekey, timeout=timeout,
                                     batch=True, **params)
                    for _ in range(remaining)]
            results = [f.result() for f in futs]
            ok = pooled + [r["token"] for r in results if r.get("success")]
            if pooled or ok:
                _pool_refill(key, url, sitekey, params)
            self._send(200, {"success": bool(ok), "tokens": ok, "count": len(ok),
                             "requested": n_req,
                             "seconds": round(time.time() - t0, 2),
                             "failures": [r for r in results if not r.get("success")]})
        else:
            self._send(404, {"ok": False, "err": "not found"})

    def log_message(self, *a):
        pass


def main():
    if not SOLVER.exists():
        print(f"solver missing: {SOLVER}", file=__import__("sys").stderr)
        raise SystemExit(1)
    print(f"turnstile solver API (browserless): http://{BIND}:{PORT}", flush=True)
    print("  GET /solve?url=...&sitekey=...  |  GET /health  |  POST /token, /tokens", flush=True)
    ThreadingHTTPServer((BIND, PORT), H).serve_forever()

if __name__ == "__main__":
    main()
