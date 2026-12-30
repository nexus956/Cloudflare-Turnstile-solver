# cloudflare-challenge-solver (source)

Rust source of the V8-sandbox solver behind `solver/challenge`. Solves Cloudflare
Managed Challenges and Turnstile widgets without a browser: `cf-solve` on the
command line, or the `research_cf` crate in Rust.

## Highlights

- Use `cf-solve` on the command line or `research_cf` in Rust.
- Each concurrent solve has its own V8 isolate, cookie jar and browser fingerprint.
- On an Apple M3, median solve time was 1.7 s without proof of work and 2.6 s with a checkbox.

## Build

Building from source requires stable Rust, CMake and a C/C++ compiler. Windows
also requires the MSVC toolchain.

```sh
cargo build --release
```

Cargo writes the binaries to `target/release/`. To replace the bundled binary:

```sh
cargo build --release --bin cf-solve
cp target/release/cf-solve ../challenge
```

## Command line

```sh
cf-solve <url> [--wait seconds] [--machine directory] [--proxy url]
          [--secondary-proxy url] [--tunnel] [--seed number] [--country code]
          [--detect-country] [--synthetic] [--unsafe-gpu] [--clearance]
          [--clearance-only] [--turnstile] [--sitekey key] [--action name]
          [--cdata value] [--json] [--minimal] [--rounds n] [--refresh n]
          [--repeat n] [--concurrency n] [--v8-flags flags]
```

The response body goes to `stdout` and the summary to `stderr`.

```sh
cf-solve https://example.com/
cf-solve https://example.com/ --clearance
cf-solve https://example.com/ --proxy socks5h://user:pass@host:1080 --detect-country
```

| Flag | Description |
|---|---|
| `--wait <seconds>` | time limit, default 20 |
| `--proxy <url>` | `http://` or `socks5h://` |
| `--secondary-proxy <url>` | sends the challenge orchestrate script through this proxy instead |
| `--tunnel` | shorthand for `--proxy socks5h://127.0.0.1:1080` |
| `--country <code>` | sets the reported time zone |
| `--detect-country` | looks up the exit's country first and sets the time zone from it |
| `--seed <number>` | pins the machine state and identity |
| `--synthetic` | composes a fresh identity from the seed |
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
| `--v8-flags <flags>` | passed to V8 after the defaults in `src/solve.rs` |
| `--repeat <n>` `--concurrency <n>` | load mode: one seed per solve, prints aggregate stats |

## Turnstile

Page widget:

```sh
cf-solve https://example.com/widget --turnstile
```

Widget by sitekey:

```sh
cf-solve https://example.com/login --sitekey 0x4AAAAAAA... --action login
```

The solver serves a one-widget page at the URL you pass, so Cloudflare checks
that origin against the sitekey's allowed hostnames.

```rust
use research_cf::{Options, TurnstileWidget};

let outcome = research_cf::solve(&Options::new("https://example.com/widget").with_turnstile())?;
let token = outcome.turnstile.expect("token");

let widget = TurnstileWidget::new("0x4AAAAAAA...").with_action("login");
let outcome = research_cf::solve(&Options::new("https://example.com/login").with_turnstile_widget(widget))?;
```

The solver stops before the page callback runs. Turnstile tokens are single-use.

A Managed Challenge in front of the page gets solved first. If a widget uses
`execution: "execute"` and the page has not called `turnstile.execute()` within
600 ms, the solver calls it.

## Rust library

```toml
[dependencies]
cloudflare-challenge-solver = { path = "../cloudflare-challenge-solver" }
```

The Rust crate name is `research_cf`.

```rust
let outcome = research_cf::solve(&research_cf::Options::new("https://example.com/").with_tunnel())?;
println!("{} {}", outcome.status, outcome.body);
```

HTTP client example:

```rust
let outcome = research_cf::solve(&research_cf::Options::new(url))?;
let clearance = &outcome.clearance;

let mut request = ureq::get(url);
for (name, value) in &clearance.headers {
    request = request.set(name, value);
}
let body = request.call()?.into_string()?;
```

`clearance.headers` holds the headers Chrome would send for a document request
to that host, in Chrome's order, with the cookie. `cf_clearance` is bound to the
exit address and the user agent.

Custom transport:

```rust
use research_cf::{HttpRequest, HttpResponse, Reply, Transport};

struct MyStack;

impl Transport for MyStack {
    fn dispatch(&self, request: HttpRequest, reply: Reply) {
        std::thread::spawn(move || match my_https_call(&request) {
            Ok((status, headers, body)) => reply.respond(HttpResponse::new(status, headers, body)),
            Err(error) => reply.fail(error.to_string()),
        });
    }
}

let options = research_cf::Options::new(url).with_transport(std::sync::Arc::new(MyStack));
```

`examples/curl_transport.rs` implements `Transport` with `curl`.

```sh
CF_CURL_PROXY=socks5h://127.0.0.1:1080 cargo run --release --example curl_transport -- https://example.com/
```

## Concurrency

Each solve has its own thread, V8 isolate, cookie jar, seed, identity and exit.
Only the network runtime is shared.

```rust
use research_cf::Options;

let jobs: Vec<_> = (0..200).map(|index| Options::new(url).with_seed(index).with_synthetic_identity()).collect();
let results = research_cf::solve_many(jobs, 20);
```

`solve_many` runs up to 20 jobs at a time and returns results in job order. The
single-job `solve` function is thread-safe.

## Tools

- `cf-sites` solves every line of `tests/sites.txt` (`url | status | body marker`) and exits non-zero if one misses. `--only npmjs` runs a subset.
- `cf-request` sends one request exactly as described by JSON on stdin, through the solver's Chrome TLS stack, and prints the response as JSON.
- `cf-fetch <url>` follows redirects without running any JavaScript and prints every hop's headers and the cookies set. `--out <dir>` saves the bodies.

## Benchmarks

Times per solve, measured over five consecutive runs on an eight-core Apple M3.

| Scenario | Median wall time | CPU time |
|:---------|-----------------:|---------:|
| No proof of work | 1.7 s | 1.5 s |
| Checkbox required | 2.6 s | 2.0 s |

## Limitations

- The solver supports per-job time zones only on Linux.
- The project ships one browser profile, recorded with Chrome on an Apple M3 Mac.

## Profiles and time zones

The default profile lives in `profiles/mac`. Battery and network state depend on
the seed and the clock. The solver stores neither on disk.

`--synthetic` picks display, window size, cores, memory, time zone and languages
from `data/mac-corpus.json` and keeps the recorded GPU, so canvas, WebGL, audio
and fonts still match the hardware it reports.

- `--unsafe-gpu` makes the rendered canvas and WebGL output disagree with the reported GPU.
- Additional profiles require a separate recording and `--machine`.

On macOS and Windows, the first solve sets the time zone for the process. Later
solves fail if they request a different one.

On Linux, `build.rs` wraps ICU's `TimeZone::createDefault`. The symbol includes
the ICU version. If a `v8` upgrade changes that version, update the symbol in
`build.rs` and `src/session.rs`.

## License

MIT. See `LICENSE`.
