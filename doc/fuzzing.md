# Disposable example exploration

The examples expose real replay boundaries for the pinned
[odin-fuzz guide](https://github.com/IgneousRed/odin-fuzz/blob/c2bd6a8b0625e1b869c5de7d26e681f7a85f04ae/GUIDE.md).
The library and source-copy release have no fuzz-tool dependency.

## Setup and run

Use Apple Silicon macOS with the [development prerequisites](../README.md#checks-and-showcase)
and the system `sandbox-exec`. To install the optional tool and run the examples:

```sh
./tool/dev setup --fuzz
./tool/dev --profile fuzz python3 -IB tool/run-odin-fuzz.py --budget 30 --seed 1 --thread-count 1
```

Setup verifies the [locked odin-fuzz 0.8.1 archive](../odin-fuzz.lock.json)
and retains it under `.local/vendor/`. Use `setup --offline --fuzz` after
initial setup. The profile checks the installed CLI and scanner sources
against the archive. The driver also selects this profile when invoked directly.
It rejects stale tools, substituted compiler paths and scanner overrides.

Use the verified Odin dev-2026-12 compiler built with Homebrew LLVM 23.1.7,
matching LLD and the macOS 27.2 SDK. The profile supplies the LLVM and LLD
directories and a project-local scanner cache. It sets `LIBRARY_PATH` to
Odin’s bundled macOS raylib directory. The CLI uses this path at link time
and resolves the linked dylib at runtime, so the replay configuration needs
no machine-specific paths. The upstream CLI builds the
scanner on demand, keyed by compiler and source content. No scanner is needed
for ordinary checks. Emscripten's separate LLVM 24 SDK is for web linking only.

The driver checks the compiler backend and tool versions, runs `tool/check.sh`,
then runs `doctor`, discovery and the two headless examples serially. Keep the
printed run directory under `.local/fuzz/`, including the recorded toolchain,
source, configuration, seed, budget and outcomes. Retain the corresponding
compiler, source archives and scanner cache for replay. Subsequent runs reuse
`.local/fuzz/corpus/`.
A zero exit alone is insufficient: **each configured replay** must appear in
`summary.json` with `status=explored`, `coverage_mode=llvm_sancov`, positive
execution and first-party edge counts, and no findings. ASan-only fallback,
missing launches and setup failures cannot satisfy the gate. Bounded exploration
does not establish correctness.

After **`tool/check.sh` has passed on the same tree and toolchain**, pass
`--skip-checks` to reuse those prerequisite results. All verification runs
locally; no hosted CI is required. The normal suite runs replay seeds without
launching exploration.

## Replay boundaries

All JSON seeds are below 4 KiB and run in their actual native replay
configurations during `tool/check.sh`. Each application processes at most 256
events from its explicit project-relative filename and exits on EOF/completion.
Malformed JSON, invalid Unicode and out-of-range external values are ordinary
input rejection, never assertions. Input decoding owns a separate arena so
frame scratch resets cannot invalidate pending events.

1. [Showcase UI events](../example/showcase/events.json) feed the same input,
   editing, layout and painting path as native/web execution. The headless
   build uses CPU-loaded metrics from the same embedded font and observes
   drawing commands without a window or GPU. It checks UTF-8 selection
   boundaries, capture cancellation, clip balance, finite drawing parameters
   and allocation-free painting, without a fixed-size capture array.
2. The showcase accepts the guide's `frame`, `dt`, `keys_down`, `keys_pressed`,
   `mouse`, `viewport`, and `close` fields. Mouse coordinates and touch positions
   are device pixels at scale 1. Time is accumulated from bounded `dt`; no ambient
   clock is read during replay. Optional `text` (a committed string), `blur`, and
   `touches` (unique nonnegative IDs and positions) expose host input that the
   built-in UI generator does not supply. A separate
   [host event seed](../example/showcase/host-events.json) is read
   before generated UI events and declared as a normal file boundary. This keeps
   text, focus and touch frames independently available to schema-guided mutation;
   a `close` event in either stream ends the combined replay. Mouse right/wheel
   and `frame` are
   accepted metadata; this showcase has no right-click action or scroll control.
3. [Failure-policy events](../example/failure_policy/events.json) vary
   `revision`, `width`, and `fail` across the existing two-slot presentation
   lifecycle. Assertions check that failed frames cannot hit, retained content
   matches current presentation state, and stale releases cannot activate.
   Ordinary execution still runs the original seven expected-outcome cases;
   the web configuration remains portable.

Headless observation does not test rasterization, GPU resources, browser input,
or mobile platform services. Keep the normal native/Wasm checks and linked web
smoke check. It also does not turn arbitrary mutation of library internals into
a valid caller: storage/handle lifetimes and valid UTF-8 remain API contracts.

## Findings and upgrades

Ordinary setup, documentation, coverage verification and infrastructure maintenance
may be handled by the current model; these tasks do not require delegation.
Only actual fuzzer findings and their triage, reproduction or remediation require
**Gemini 4 Neon** (`antigravity` / `gemini-4-neon`), including access to detailed
actual-finding reports and bundles. Other models may inspect safe `summary.json`
setup/coverage metadata. A positive `finding_count` requires stopping before opening
finding details and handing the actual finding to Neon. Infrastructure or coverage
failures without actual findings remain with the current model.

A finding handoff returns only files changed, high-level fixes, verification counts
and remaining owner items; no payloads, crash traces, memory-corruption details or
low-level security names. Preserve the run opaquely for that work. Confirmed fixes
should become meaningful portable regressions and rerun affected checks plus exploration.

For upgrades, select a full published commit, review its published guide and
integration contract, update the locked version, revision and archive checksum
together, and use only the public standalone interface. Verify
checks, `doctor`, discovery and real coverage feedback on each configured replay.
Do not depend on unpublished behavior or inspect actual-finding payloads outside
the finding workflow.

For the intermittent Odin parser issue, pass
`-thread-count:1` from the first compiler check with all existing flags; do not use a rewriting wrapper or
change compiler policy. `tool/check.sh -thread-count:1` forwards that explicit
argument directly to its compiler invocations, including the copied consumer;
it does not alter defaults. The driver's optional `--thread-count 1` forwards the
same per-invocation selection to prerequisite checks, discovery and exploration;
omitting it preserves their defaults. If an operation is blocked, record it and
stop that route.
