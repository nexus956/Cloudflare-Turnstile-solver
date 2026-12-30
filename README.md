# turnstile-solver-full-reversed

Cloudflare Turnstile and Managed Challenge solver — tokens and `cf_clearance`
without a browser, without a solving service, and without a headless Chrome farm.
Pure HTTP + an embedded V8 isolate that runs the challenge itself. ~2–4 seconds
per token, zero cost per solve.

The solver is a Rust V8-sandbox engine: a patched BoringSSL/HTTP2 client
(`wreq` + `btls-sys`), Cloudflare's challenge JavaScript executed in an embedded
V8 isolate with browser API shims, and a recorded Chrome-on-macOS fingerprint
profile. It ships as `solver/challenge` (prebuilt Linux x86_64 binary) and
`solver/source/` (full Rust source). `api.py` wraps it in a stdlib-only HTTP API.

![how a token is minted](docs/solve-pipeline.svg)

Solves both shapes of Turnstile:

- **Widgets** — returns the `cf-turnstile` token (POST it with the login form)
- **Challenge pages** — returns the `cf_clearance` cookie

| | |
|---|---|
| One widget solve, idle | ~2.7–2.9s (measured on a Linux x86_64 box) |
| One challenge-page solve, idle | ~3.4s (same box) |
| Reference median (Apple M3) | 1.7s no proof of work, 2.6s checkbox |
| Cost per token | $0 |
| Footprint | one 60MB binary + stdlib Python |

## Quick start

```bash
git clone https://github.com/nexus956/turnstile-solver-full-reversed
cd turnstile-solver-full-reversed
python3 api.py        # zero dependencies, stdlib only
```

```bash
curl -s 'http://localhost:6767/solve?url=https://example.com/login&sitekey=0x4AAAAAAA...&action=login'
# {"success": true, "token": "1....", "time": 2.7}
```

Use the page URL and sitekey of the Turnstile widget you are solving.

The solver binary ships prebuilt (`solver/challenge`, Linux x86_64, built from
the pinned source in `solver/source/`). Tokens are single-use, live ~300s,
and are bound to the page's hostname.

## API

| Route | Params | Returns |
|---|---|---|
| `GET /solve` | `url`, `sitekey` (required); `action`, `cdata`, `proxy`, `timeout`, `seed`, `country`, `synthetic` (optional) | `{"success", "token", "time"}` |
| `POST /token` | JSON body: `url`, `sitekey`, `proxy`, `action`, `cdata`, `timeout`, `seed`, `country`, `synthetic` | single token |
| `POST /tokens` | JSON body: `url`, `sitekey`, `n` (≤32), plus the same optional knobs | batch, parallel |
| `GET /health` | — | active solves, capacity |

Busy (all solve slots taken and the wait queue timed out) → `429 {"success": false, "err": "server busy", "retry": true}`. Requests wait up to `QUEUE_WAIT` seconds (default 30) for a slot before returning 429.
Failures return the solver's real verdict line (invalid sitekey, WAF block,
rotated challenge build, timeout — each maps to a distinct message).

### curl examples

```bash
# GET /solve — widget token
curl -s 'http://localhost:6767/solve?url=https://example.com/login&sitekey=0x4AAAAAAA...&action=login'
# {"success": true, "token": "1....", "time": 2.7}

# GET /solve — with proxy and time limit
curl -s 'http://localhost:6767/solve?url=https://example.com/login&sitekey=0x4AAAAAAA...&proxy=socks5h://user:pass@host:1080&timeout=30'

# POST /token — single token
curl -s -X POST http://localhost:6767/token \
  -H 'Content-Type: application/json' \
  -d '{"url":"https://example.com/login","sitekey":"0x4AAAAAAA...","action":"login"}'

# POST /tokens — batch of 4, parallel
curl -s -X POST http://localhost:6767/tokens \
  -H 'Content-Type: application/json' \
  -d '{"url":"https://example.com/login","sitekey":"0x4AAAAAAA...","action":"login","n":4}'

# GET /health
curl -s http://localhost:6767/health
# {"ok": true, "active": 0, "maxActive": 8}
```

With `POOL_SIZE` > 0 (default 4), the API keeps up to `POOL_SIZE` pre-minted
single-use tokens per distinct `(origin, sitekey, action, cdata, proxy,
country, synthetic)` key in a background refill (`POOL_WORKERS` niced
background solves, paused while request-path solves are active so fresh
requests keep full CPU). A pooled `/solve`, `/token`, or `/tokens` response returns
immediately with `time: 0.0`; each token is handed out once and discarded after
`POOL_TTL` seconds (default 240, below Turnstile's ~300s TTL). Set
`POOL_SIZE=0` to disable pooling and solve every call fresh. API and CLI solves
both run V8 with `--no-turbofan --no-lazy --initial-old-space-size=256`
(API: `V8_FLAGS` env; CLI: `--v8-flags`). On the 4-core test box this cut JS
busy time from ~3.9s to ~3.0s and single-solve wall from ~4.8s to ~4.0s;
concurrent n=4 dropped from 14.1s to 10.6s wall. The old Turbofan launcher
flags were slower for this challenge script on 4 cores.

Optional params:

- `action`, `cdata` — Turnstile widget `data-action` / `data-cdata`, must match the site's widget config.
- `proxy` — `http://`, `https://`, `socks5://`, `socks5h://`, credentials in the URL.
- `timeout` — solver time limit in seconds (`--wait`, default 20).
- `seed` — pins the machine state / identity; omit for a fresh seed each solve.
- `country` — reported time zone country code (e.g. `US`); Linux only for per-job time zones.
- `synthetic` — compose a coherent fresh identity from the seed.

## Solving challenge pages (cf_clearance)

`api.py` mints widget tokens. For hosts Cloudflare walls behind its interstitial
page, run the binary directly — same URL, no `--sitekey`:

```bash
cd solver
./challenge https://example.com/ --json
./challenge https://example.com/ --clearance
```

- `--json` prints one object with `cleared`, `status`, `verdict`, `cookies`
  (includes `cf_clearance`), `cookie_header`, `headers` (full request header set
  to replay), `user_agent`, `fingerprint`, `exit`, `body`, `elapsed_ms`.
- `--clearance` prints the request headers to reuse, one per line, instead of
  the body.
- `--turnstile` prints a Turnstile token for a widget embedded in the page.

A clearance is bound to the IP that solved it and to the profile's user agent —
replay the cookie with the same UA and headers, or Cloudflare drops it. With
`--proxy` the clearance binds to the proxy's IP, not yours.

Widgets by sitekey work through the binary too:

```bash
cd solver
./challenge https://example.com/login --sitekey 0x4AAAAAAA... --action login --json
./challenge https://example.com/login --sitekey 0x4AAAAAAA... --turnstile
```

The solver picks the shape by itself: `--sitekey` solves that widget; without
it, a challenge page gets cleared. The two shapes are distinct — a challenge
page in place of a named widget fails the session, and so does the reverse.
The binary serves a one-widget page at the URL you pass when `--sitekey` is
set, so Cloudflare checks that origin against the sitekey's allowed hostnames.

Full command surface of the binary:

```
cf-solve <url> [--wait seconds] [--machine directory] [--proxy url]
          [--secondary-proxy url] [--tunnel] [--seed number] [--country code]
          [--detect-country] [--synthetic] [--unsafe-gpu] [--clearance]
          [--clearance-only] [--turnstile] [--sitekey key] [--action name]
          [--cdata value] [--json] [--minimal] [--rounds n] [--refresh n]
          [--repeat n] [--concurrency n] [--v8-flags flags]
```

| Flag | Meaning |
|---|---|
| `--wait <seconds>` | time limit, default 20 |
| `--proxy <url>` | `http://` or `socks5h://` |
| `--secondary-proxy <url>` | sends the challenge orchestrate script through this proxy instead |
| `--tunnel` | shorthand for `--proxy socks5h://127.0.0.1:1080` |
| `--country <code>` | sets the reported time zone |
| `--detect-country` | reads the exit country first, then sets the time zone from it |
| `--seed <number>` | pins the machine state and identity |
| `--synthetic` | composes a fresh coherent identity from the seed |
| `--unsafe-gpu` | lets that identity use another Apple GPU class |
| `--machine <dir>` | loads another machine profile than the built-in `profiles/mac` |
| `--clearance` | prints the request headers to reuse instead of the body |
| `--clearance-only` | stops as soon as `cf_clearance` is set |
| `--turnstile` | prints the page's Turnstile token instead of the body |
| `--sitekey <key>` `--action <name>` `--cdata <value>` | builds the Turnstile widget from these instead of loading the page |
| `--json` | prints the whole outcome as one JSON object |
| `--minimal` | prints only the status line |
| `--refresh <n>` | reruns the page's challenge script n times after the solve and reports each new clearance |
| `--rounds <n>` | challenges to solve in one call, default 3 |
| `--v8-flags <flags>` | passed to V8 after the defaults |
| `--repeat <n>` `--concurrency <n>` | load mode: one seed per solve, prints aggregate stats |

## Numbers

Measured on this repo's Linux x86_64 test box (4 cores, one IP, idle):

| Scenario | Wall time |
|---|---|
| Widget by sitekey (`--sitekey`, `--json`, single) | 2.8–3.2s |
| Challenge page (checkbox clicked) | ~3.4s |
| `POST /tokens` n=8, MAX_ACTIVE=4 | 8.55s total, 8/8 |
| `POST /tokens` n=16, MAX_ACTIVE=8 (default) | 12.8–13.3s total, 16/16 (~72–75 CPM) |
| `POST /tokens` n=24, MAX_ACTIVE=8 | 20.2s total, 24/24 (~71 CPM) |
| `POST /tokens` n=12, MAX_ACTIVE=12 | 11.5–12.6s total, 12/12 (~58 CPM) |
| 50 tokens via API (12+12+12+12+2), MAX_ACTIVE=12 | 51.58s total, 50/50 (~58.2 CPM) |
| 50 tokens via API (32 + 18 batches) | 53.12s total, 50/50 |
| 1-minute sustained API run (MAX_ACTIVE=4) | 56 tokens in 56.39s = ~59.6 CPM |
| Pooled `/token` hit | ~1 ms (`time: 0.0`) |

On the 4-vCPU test box, `MAX_ACTIVE=8` gives higher fresh CPM (~72–75) than `12` (~58) because 12 solver processes oversubscribe 4 cores. `12` matches a 6-core/12-thread host.

For maximum fresh CPM set `POOL_SIZE=0` (background refill competes for solver slots); keep `POOL_SIZE=4` when single-request latency matters.

Reference benchmarks, five consecutive runs on an eight-core Apple M3:

| Scenario | Median wall time | CPU time |
|---|---|---|
| No proof of work | **1.7 s** | 1.5 s |
| Checkbox required | **2.6 s** | 2.0 s |

## How it works

The challenge is a Cloudflare-served JavaScript program whose job is to prove
"real browser". This tool runs that program inside an embedded V8 isolate
instead of launching a browser — the figure above is the whole pipeline:

1. **TLS impersonation** — the HTTP client (patched `wreq` over BoringSSL)
   presents Chrome 149's exact ClientHello, HTTP/2 frames, and header order.
2. **V8 isolate** — the challenge script executes in an embedded V8 (crate
   `v8`) with browser DOM/Web API shims; one isolate, cookie jar and
   fingerprint per concurrent solve.
3. **Machine profile** — `profiles/mac` (Chrome 159 on an Apple M3 Mac, 8 cores,
   16 GB, 1710x1107 @2x) is compiled into the binary and answers the
   fingerprint probes; `--synthetic` varies display, cores, memory, time zone
   and languages from a recorded corpus while keeping canvas/WebGL/audio/fonts
   consistent with the reported hardware.
4. **Interaction path** — when the challenge demands the checkbox round or
   proof of work, the proof worker is answered and the POST round completes
   the token.
5. **Output** — a `1...` Turnstile token, or the `cf_clearance` cookie plus the
   exact headers and user agent to replay it with.

The session is two to three POST round trips total. No browser, no display.

## Building the solver

Requires stable Rust, CMake and a C/C++ compiler (the `v8` crate provides the
prebuilt V8 library; `btls-sys` builds BoringSSL with CMake). Build from the
pinned tree as-is:

```bash
cd solver/source
cargo build --release --bin cf-solve
cp target/release/cf-solve ../challenge
```

The same source builds on Linux aarch64, macOS arm64 and Windows x86_64 with
the platform's Rust toolchain and CMake.

### Profiles

The default profile lives in `solver/source/profiles/mac` (mirrored at
`solver/profiles/mac`) and is compiled into the binary. Battery and network
state depend on the seed and the clock. `--machine <dir>` loads a different
profile directory instead. When Cloudflare rotates the challenge build and
solves start failing with a challenge-build error, rebuild from `solver/source`
and replace `solver/challenge`.

## Environment

| Var | Default | Meaning |
|---|---|---|
| `PORT` | 6767 | listen port |
| `BIND` | 0.0.0.0 | listen address; set `127.0.0.1` to keep it local-only |
| `MAX_ACTIVE` | 8 | concurrent solve cap; measured peak ~340MB RSS each (8 concurrent = ~2.7GB total); raise to 12 on 6+ core hosts, drop to 4 on RAM-constrained boxes |
| `QUEUE_WAIT` | 30 | seconds a request waits for a free solve slot before 429 |
| `MACHINE` | unset | profile directory passed as `--machine`; unset uses the compiled-in `profiles/mac` |
| `POOL_SIZE` | 4 | pre-minted single-use tokens kept per parameter key; `0` disables pooling |
| `POOL_TTL` | 240 | seconds a pooled token may be reused after minting |
| `POOL_MAX_KEYS` | 32 | cap on distinct pooled parameter keys |
| `POOL_WORKERS` | 2 | concurrent niced background refill solves |

`--proxy` per request takes `http://`, `https://`, `socks5://`, `socks5h://`
with credentials in the URL.

## Scaling and load balancing

One solve costs ~2.4s CPU and peaks ~350MB RSS. Per node, set
`MAX_ACTIVE` to `min(vCPUs, free_RAM_GB * 2.5)` and keep the node dedicated.
For more throughput, run several nodes behind an HTTP load balancer.

nginx on the entry host, solver node on `127.0.0.1:6770`, public API on `:6767`:

```nginx
upstream turnstile_api {
    least_conn;
    server 127.0.0.1:6770 max_fails=1 fail_timeout=5s;
    server 10.0.0.2:6767 max_fails=1 fail_timeout=5s;
    keepalive 16;
}

server {
    listen 6767;
    server_name _;

    location / {
        proxy_pass http://turnstile_api;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_next_upstream error timeout http_429 http_502 http_503;
        proxy_next_upstream_tries 2;
        proxy_read_timeout 120s;
    }
}
```

- Clients should call `POST /tokens` with `n = MAX_ACTIVE` per node and retry
  on 429; every token must be submitted within its ~300s TTL.
- Use one sticky proxy session per solve and reuse it for the form submit.
- Add nodes to the `upstream` block and reload nginx; no client changes needed.

## Repository layout

```
turnstile-solver-full-reversed/
├── api.py              HTTP API — stdlib Python, zero deps
├── README.md
├── docs/solve-pipeline.svg
└── solver/
    ├── challenge       launcher — sets CF_INJECT=console_noop.js, execs challenge.bin
    ├── challenge.bin   prebuilt solver binary (Linux x86_64)
    ├── console_noop.js silences console formatting of challenge objects
    ├── profiles/mac/   Chrome-on-macOS machine profile + probe answers
    └── source/         full Rust source of the solver
```

The launcher sets `CF_INJECT=console_noop.js` (native console stringifies
`Error` arguments, invoking challenge-owned `name`/`message` accessors and
causing Turnstile error 600010) and adds default `--v8-flags "--turbofan
--no-lazy --invocation-count-for-turbofan=100"` (overrides the built-in
`--no-turbofan` default) unless the caller supplies `--v8-flags`. `api.py`
invokes `solver/challenge`, so it inherits both.

## Built with

Rust, the `v8` crate (embedded V8 isolate), `wreq` + `btls-sys` (BoringSSL,
HTTP/2), and Python standard library for the HTTP API. MIT License — see
`solver/source/LICENSE`.
