# Odin UI

Shared, immediate UI library. Layout, text processing and interaction are
independent of operating systems and renderers.
The raylib adapter adds drawing and optional input collection. Applications own
their screens, commands, persistent state, native services and main loop.

## Packages

| Import | Responsibility |
| --- | --- |
| `odin_ui:layout` | Frame-local layout, fit/fixed/grow sizing, alignment, clipping, triggers, hit testing and horizontal/vertical scrolling. No raylib or OS imports. |
| `odin_ui:text` | Measured wrapping, truncation and UTF-8 codepoint-safe cursor/selection editing. The host supplies text measurement. |
| `odin_ui:input` | Pointer capture, click/drag cancellation, scrolling, focus traversal, DPI-coordinate conversion and safe-area bounds. Caller-owned state; no input polling. |
| `odin_ui:raylib` | Text measurement/drawing, paragraphs, buttons, fields, progress bars, colors, clipping, scrollbars, trigger hit testing and optional mouse/touch polling. |

The normal raylib interface has two explicit passes: layout declares and measures
geometry; paint supplies appearance using that resolved geometry. Hit testing and
painting share one caller-owned geometry buffer. Painting executes in call order
without copying the tree or allocating a draw list. The portable layout frame is
still parameterized by content and color types for existing integrations.

## Installation

Download the source-copy archive from the
[latest release](https://github.com/IgneousRed/odin-ui/releases/latest), extract
`odin_ui/` into your project's `vendor/` folder, and commit that copy with
your project. The archive contains the packages, MIT license, version and
installation guide. It includes no compiler, raylib binaries or showcase assets.
See [the copying and updating guide](VENDORING.md) for the complete directory
layout, portable-only installation and upgrade procedure.

From your project's `src/main.odin`:

```odin
import ui "../vendor/odin_ui/raylib"
```

Build normally with `odin build src`. You can instead use
`import ui "odin_ui:raylib"` with
`odin build src -collection:odin_ui=vendor/odin_ui`. Both forms use the same
copied sources. The package table above uses collection notation for brevity.

Version `0.2.21` is an early release; the API may change before 1.0. Read the
[changelog](CHANGELOG.md) before updating your copy.

## Import and ownership

Your host owns the window, fonts, frame loop and interaction state:

```odin
import ui "../vendor/odin_ui/raylib"
import rl "vendor:raylib"

builder: ui.Layout_Builder
nodes: [128]ui.Layout_Node
ui.begin_layout(&builder, width, height,
    {direction = .vertical, gap = 8}, storage = nodes[:])
label := ui.paragraph_layout(&builder, font, "A paragraph wraps during layout.", 20)
button := ui.button_layout(&builder, font, "Continue", 20, {path = "continue"})
resolved, failure := ui.finish_layout(&builder)
assert(failure == nil)
hovered := ui.contains_resolved(resolved, button, mouse)

paint: ui.Paint
ui.begin_paint(&paint, resolved)
ui.paint_text(&paint, label, {color = rl.WHITE})
ui.paint_button(&paint, button, {
    background = rl.BLUE if hovered else rl.DARKBLUE,
    foreground = rl.WHITE,
})
ui.end_paint(&paint)
```

Keep the builder at the same address after beginning layout. `Node_Handle` and
`Resolved_Layout` are borrowed, opaque values: do not construct or edit their
fields. A handle belongs to one builder generation. `begin_layout` invalidates
all its old handles and resolved views, even when it reuses the same storage.
`geometry` returns a value snapshot with rectangle, clip, radius, scroll limit,
trigger and child index; it never returns mutable node access. Builder and node
fields are implementation storage, not a mutation API. Shared storage may not be
reused by another live builder. Destroyed builders invalidate all borrowed values.

`Geometry` contains sizing, direction, padding, gaps, alignment, scrolling,
clipping and the hit radius. `row_layout` and `column_layout` open containers;
`close_layout` closes them. `box_layout`, `text_layout`, `paragraph_layout`,
`button_layout`, `field_layout`, `bar_layout`, `separator_layout` and
`space_layout` return handles. `layout_action`, `set_geometry` and
`measure_layout_width` operate during declaration. Revised geometry must remain
valid. A successful `finish_layout` returns the resolved view and nil failure;
repeating it reuses prepared text without measuring again. Failed layouts supply
no hits or paint operations. Node/depth limits and failure values retain the
portable layout contracts described below. For a production alternative to the
showcase assertion, see [host-owned frame failure handling](doc/frame-failures.md)
and its [runnable example](example/failure_policy/failure_policy.odin).

Text content, font and pixel size enter layout. Strings are copied into the
supplied allocator; prepared runes, wrapped lines, line offsets and field cursor
positions have that same frame/arena lifetime. Fonts remain borrowed host
resources. Wrapping completes inside `finish_layout`: width resolution is independent of
intrinsic height, so a second geometry resolution incorporates wrapped heights
without changing the widths used for preparation. Reclaim the arena only after painting
and input against the presented frame have finished. Scratch measurement uses
`context.temp_allocator`; it can be reset separately after layout when prepared
results use a longer-lived allocator. Reuse a node array and arena to bound memory
across frames. No geometry allocation is needed when a node slice is supplied.

A paint pass may be empty. Paint operations return false for invalid, stale,
cross-builder or inappropriate text handles, and after `end_paint`. Fully clipped
valid commands are successful no-ops. `paint_box`, `paint_text`, `paint_button`,
`paint_field`, `paint_bar` and `paint_scrollbar` execute immediately in supplied
order using resolved clips. Each command contains its complete appearance; colors
have no implicit contrast or disabled-state interpretation. A button draws one
background. Borders and focus indicators occupy existing bounds. A field accepts
selection and caret visibility during paint; blinking and recoloring allocate no
memory and perform no text measurement. Field cursor positions keep long text
stable while the caret blinks. UTF-8 offsets are clamped to codepoint boundaries.

Paint cannot change rectangles, clips, scroll extents or hit shapes. A change to
text, font, wrapping, padding, radius or dimensions requires another layout;
appearance-only changes can reuse the resolved view. The normal API deliberately
requires even fixed-slot text to be prepared during layout: there is no implicit
late-content measurement in paint. Fixed-size geometry clips overflowing content
to the node's resolved bounds. Custom rendering can use the `geometry` snapshot
and the portable clipping helpers; hosts own renderer effects and their ordering.

Input remains separate from appearance. Query `contains_resolved` or
`hit_resolved` between the passes, then choose hover, pressed, focused, selected
and disabled colors. `hit_resolved` searches reverse declaration order. A host
that paints overlapping nodes in a different order chooses the matching hit order
with `contains_resolved`. Disabled colors alone do not disable activation. Stable
trigger identities own persistent capture and focus; frame handles identify only
the current layout. Trigger paths and payloads are borrowed through presented-frame
input. Hosts choose surface order, for example main screen, modal backdrop,
dialog, tooltip. See [the migration guide](MIGRATING.md) for existing integrations.

The compatibility `UI`/`Node`/`Style`, `begin`/`finish`/`draw` and original widget
builders remain available for external consumers. They retain their original
combined drawing payloads and allocation behavior; they are not the normal
two-pass contract. Do not mutate finalized compatibility nodes. Both interfaces
retain `UI_NODE_CAPACITY` (1024), `UI_DEPTH_CAPACITY` (32), finite geometry checks,
explicit capacity/unbalanced failures and caller-owned presentation lifetimes.

`hsl` and `hsl_color` wrap hue angles in degrees and expect saturation/lightness
in `[0, 1]`. `hsl_blend` takes an amount in `[0, 1]`, follows the shorter hue arc
and linearly interpolates alpha along with the color. Calculated color channels
round to the nearest byte.

Application state remains authoritative. UI actions carry opaque paths/pointers;
applications translate those into their own commands and transactions. Persistent
scroll, focus and text selections remain caller-owned. UTF-8 editing is by
codepoint, not grapheme cluster; text shaping, clipboard I/O and native IME
composition/keyboard presentation are host services. A host can commit text and
selection changes through the portable editing helpers without importing an
application model into this library.

Text inputs and insertions must be valid UTF-8; boundary helpers align offsets
within valid input rather than validating malformed bytes. Paragraph wrapping
normalizes whitespace within each explicit newline-delimited paragraph to single
spaces and preserves empty paragraphs. Measurement callbacks must be deterministic
for their supplied inputs, return finite nonnegative sizes, and not retain their
transient candidate strings. Text helpers `lines`, `fit` and `edit` accept an
optional output allocator. Results may borrow unchanged input (for example, a
label that already fits); copy results when independent ownership is needed.
Allocating helpers use a frame/arena lifetime. Wrapped line strings share a buffer;
reclaim the allocator as a whole rather than freeing individual line substrings.

Input helpers expect finite logical dimensions, nonnegative insets and drag
thresholds, and finite offsets, wheel deltas and scroll limits. A nonpositive DPI
scale means 1. `input.scroll` bounds the current offset before applying wheel
input or starting a drag, including when the content extent has shrunk.
`input.pointer` derives a logical pointer from a mouse sample and
touch samples without polling devices; mouse ID is -1 and touch IDs are
nonnegative. The raylib `pointer` helper only collects those samples and delegates
capture continuity and coordinate conversion to that portable function.

## Platforms

The portable packages use only Odin core libraries. The raylib adapter uses the
same sources on desktop, WebAssembly and Android. No platform test is treated as
evidence for a different target.

Desktop hosts run their own frame loop. Web hosts call exported frame functions
from `requestAnimationFrame`; Android hosts retain their lifecycle, native
keyboard and JNI integration. Supply consistent logical pointer/viewport units.
The Web showcase supplies a frame arena and restores its saved Odin context on
each callback. This prevents Odin allocations from growing Wasm memory behind
Emscripten's typed heap views; other hosts must coordinate memory growth or use
the same arena pattern.
When drawing with a DPI transform, pass that same scale to `begin_paint` (or compatibility `draw`/`begin_clip`) so
framebuffer scissor bounds match the logical geometry. Safe-area insets can be
supplied as root padding. Native iOS integration is not provided or claimed by
this extraction; it requires its own raylib host and target validation.

## Checks and showcase

Use Apple Silicon with the Xcode Command Line Tools and macOS 27.2 SDK
(`xcode-select --install`). Install Homebrew LLVM and LLD 23.1.8 and Python
3.11+ (`brew install llvm lld python`). Git, curl, tar with xz support,
Make, zip and unzip can come from the OS. On x86-64 Linux install Python
3.11+, the same utilities, Clang, libc development
headers, X11 and OpenGL development packages and Chromium for browser tests.
Linux setup and runtime remain unverified.

From a fresh clone or extracted repository archive:

```sh
./tool/dev setup
./tool/check.sh --only native
./tool/build-example.sh desktop
```

The desktop build does not open a window. To try the example interactively,
run `./tool/dev ./.work/build/showcase` yourself, separately from the checks.

Setup downloads only selected public inputs, verifies their hashes before
extraction, checks the compiler revision and builds the pinned linter. Pass
`--thread-count N` to setup to limit compiler concurrency. No credentials,
existing cache or other checkout is needed. Run `./tool/dev COMMAND` to use
the selected environment or `./tool/dev` for a shell. Ordinary builds never
download tools. Re-run setup after changing pins.

On macOS, [tool/odin-path](tool/odin-path) builds Odin from its public source
and checks the entire compiler and library tree. It retains the source and
toolchain in a per-user cache for reuse across checkouts.
Leave this tree unmodified. Normal commands use the bootstrap offline.
Keep `.local/vendor/` for the project tools and verified
download archives keyed by digest. Clean builds in `.work/build/` and
`.work/package/` independently. Use `./tool/dev setup --offline` with the same
options to prepare from retained inputs only. Network access is separate for
the update report and publication. Protect active tools and
[documented replay environments](doc/fuzzing.md#setup-and-run).

| Provider | Selection |
| --- | --- |
| Odin | dev-2026-12 (709b1cf). macOS uses Homebrew LLVM 23.1.8; Linux uses the official x86-64 distribution. |
| raylib | 6.2 bindings and native libraries from Odin. The web archive is built separately from raylib 6.2 source. |
| Node.js | Official 26.15.1 LTS binaries for the SDK, host checks and browser runner. |
| Odin linter | 0.9.0 from the [locked source](odin-lint.lock.json). |
| Optional web tools | Emscripten 7.0.5 with its own LLVM 24 and Binaryen. On macOS, Chrome Headless Shell 161.0.8219.4. |

[Platform archives and hashes](tool/native.lock.json) are selected by host.
Do not substitute the prebuilt macOS compiler: its LLVM runtime differs
from the one required for instrumentation. See
[exploration prerequisites](doc/fuzzing.md) for that boundary.

### Try local Odin tools

After normal setup, point a command at trusted working trees, including
uncommitted changes. Paths on the command line start in the invoking directory.

```sh
./tool/dev --local odin-lint=/path/to/odin-lint ./tool/check.sh --only native
./tool/dev --local odin-lint=/path/to/odin-lint --local odin-fuzz=/path/to/odin-fuzz \
    --profile fuzz python3 -IB tool/run-odin-fuzz.py --budget 30
```

For repeated use, put a JSON object such as
`{"odin-lint":".local/odin-lint"}` in ignored `.local/deps.json`.
Relative paths there start at the project root. A leading `--local NAME=PATH`
overrides that entry. The launcher reports each selection on stderr and
fails on missing or invalid inputs. Nothing searches for nearby checkouts.

Each invocation fingerprints ordinary Odin sources, version, license and
the fuzzer's CLI and toolchain files. The locked compiler vets and builds
changed linters on demand. The fuzz profile checks the compiler revision
and rechecks its copied sources before use. Local builds, scanner caches and
fuzz corpora are separate from published ones. Reenter the launcher after
editing tools.

To seed the normal offline cache instead, pass the exact source archive
from the lock as the path, for example
`./tool/dev --local odin-fuzz=/path/to/source.tar.gz setup --offline --fuzz`.
Its SHA-256 must match even if the cache is warm. No override changes a
lock. Ordinary commits ignore local selections. Remove overrides and exit
local shells before `./tool/dev --verify` or `./tool/precommit --release`,
which require published pins.

### Choose checks by impact

Inspect documentation-only changes and their links. For code changes, include
the affected modules, callers and targets in one invocation. For example:

```sh
./tool/check.sh --only tooling
./tool/check.sh --only text raylib draw
./tool/check.sh --only native wasm replay
```

| Group | Coverage |
| --- | --- |
| `tooling` | Shell syntax, web toolchain, driver and launcher fixtures, Node host checks. No Odin or lint. |
| `layout`, `text`, `input`, `raylib` | Native package check and tests for each named module. |
| `native` | Native showcase checks and failure-policy example execution and vetting. |
| `wasm` | Portable packages, showcase (normal and smoke defines) and failure-policy Wasm checks. |
| `draw` | Serial raylib drawing captures. |
| `replay` | Both native replay builds, seeds, vetting and replay fixtures. |
| `consumer` | Source-copy ZIP, checksum, source comparison and separate native/Wasm consumer. |

Put Odin flags after the group names. Every selection involving Odin runs all
pinned lint rules once, only after the selected compiler gates pass. For one
tool fixture, run it directly, e.g. `./tool/dev python3 -B tool/test-dev.py`.
Reuse passing results while the relevant inputs and environment match.

Without `--only`, `./tool/check.sh` runs the full matrix. Use it for broad
changes, explicit full verification and releases. The full matrix
type-checks Wasm and runs headless native tests; `./script/check-web.sh`
separately links and runs the browser showcase. Consumers can instead
[copy plain sources](VENDORING.md) without any of the development helpers.

Checks validate shell-script syntax, run portable tests and raylib geometry/text
tests without opening a window, and type-check the native and Wasm showcase.
Maintained drawing-capture cases exercise caret
visibility, UTF-8 and multiline selections, narrow fields and ordinary button
centering against real raylib measurements. The capture package runs serially
because raylib line spacing is process-global; macOS interposes shared-library
drawing calls and Linux wraps the bundled static archive's drawing symbols.
Node checks execute the inline HTML host with in-memory canvas, window and
GLFW objects. They cover focus requests, resizing, keyboard routing, frame
failure and Odin imports without sending input to the operating system.
The standard suite checks the smoke-build define with the same compiler
vetting as the normal showcase.
Compiler gates follow the [compiler vetting policy](#compiler-vetting-policy).
Regression tests cover frame lifecycle, ownership and text measurement as
defined in the [layout contract](spec/ui-layout.md). Checks also package the
actual release ZIP, verify its checksum, extract it into a separate consumer
project, run a headless native program and check the Wasm target using only
the copied packages and ordinary Odin commands.
Consumer projects validate their own code and application integration; they do
not invoke this repository’s check suite.

### Disposable input exploration

For optional macOS coverage-guided exploration, run `./tool/dev setup --fuzz`
and use the separate `tool/dev --profile fuzz` environment; see
[fuzzing](doc/fuzzing.md). Ordinary setup does not download the fuzzer.
The pinned driver checks prerequisites, then runs headless showcase and
failure-policy event streams through the same example/library paths. Replay
seeds run in the normal suite; consumers need no fuzz tool.

### Shared Odin linting

[`odin-lint.lock.json`](odin-lint.lock.json) pins the public
[odin-lint](https://github.com/IgneousRed/odin-lint) source at
`4b21678bc0c414f544dd4db9e0fd41f74e8fa732` (0.9.0). Setup checks the
archive, vets the source, embeds the revision in the executable and verifies
its reported identity. The update report checks the latest stable release
and the commit its tag resolves to.

The full matrix runs library checks and package tests, native and Wasm showcase
checks (including `RAYLIB_WASM_LIB=env.o`), the failure-policy example and the
packaged-source consumer before invoking the installed linter:

```sh
./tool/dev sh -c '"$ODIN_LINT_BIN" --root . --source-root src --collection odin_ui=src src example test'
```

Use the [affected check groups](#choose-checks-by-impact) or the full matrix
instead of invoking lint alone so the compiler precondition is enforced.
All active rules are mandatory. Exit `0` means clean, `1` means findings, and
`2` means setup/usage/analysis failure. A terminated or incomplete analysis is
never a clean result. The copied-source consumer is compiled separately in
ignored `.work/`; generated copies are not lint inputs. Report unresolved compiler,
analysis and source findings with the exact target/tool revision and the failed
check; do not treat them as a clean result.

Public APIs can have consumers outside this checkout. Repository-local lint
alone cannot justify narrowing visibility or interfaces. See the
[pinned rules and analysis limits](https://github.com/IgneousRed/odin-lint/blob/4b21678bc0c414f544dd4db9e0fd41f74e8fa732/doc/rules.md).

To upgrade deliberately:

1. Select a published full commit and review its `README.md`,
   `doc/integration.md` and `doc/rules.md` at that exact revision.
2. Change the revision, version and archive SHA-256 together in the lock.
   Preserve compiler checks, targets, collections and defines.
3. Run `./tool/dev setup` and `./tool/dev odin-lint --version`, then
   `./tool/check.sh`. Investigate new findings without suppressing rules or
   treating skipped analysis as success. `SIMPLIFY001` remains mandatory; check
   actual bindings and semantic safety before inlining.
4. Run the read-only update check for this dependency change. Review and
   commit the lock and integration changes together.

The showcase demonstrates resize, wrapping, buttons, fields, progress and shared
input handling. It is an example host rather than a replacement application shell.
For an optional manual smoke check, click the counter, press it and release outside to
confirm cancellation, edit the field (including backspacing over `é`), and resize
to a narrow and a wide viewport. In the browser, move focus away from the canvas
during a press and confirm that releasing does not increment the counter. These
checks exercise the linked host; a successful type check alone does not cover them.

Web builds use the locked Emscripten 7 SDK and the canonical static raylib
archive built with that same SDK:

```sh
./tool/dev setup --web
./tool/build-example.sh web
```

Setup builds the static WebGL ES 2 library with `PLATFORM_WEB` and the
selected SDK. It runs a Node link probe and prepares the debug link variants
before freezing the SDK cache. Builds do not silently switch compilers, write
new system libraries or fall back to a host SDK.

Web compilation and linking finish in a private directory before outputs replace
files in `.work/build/web/`. The HTML host supplies Odin runtime imports alongside
Emscripten's imports; replacing it with a generic Emscripten page is insufficient.

Serve `.work/build/web/` through your existing static host with a Wasm MIME type. Final
example outputs belong in `.work/build/`. Working material in `.work/` is
disposable; retain necessary replay inputs and local evidence under `.local/`.

### Linked browser smoke check

On Apple Silicon macOS, run `./tool/dev setup --web --browser` first, even
if a previous setup provided full Chrome. This installs only the pinned
Chrome Headless Shell and a copy of the locked Node runner in the user's
Application Support directory for this check. Use `--offline`
to reuse the verified archives. On Linux, use `./tool/dev setup --web`
and the system Chromium at `/usr/bin/chromium`.

On macOS, the check uses the pinned shell by default. To use a trusted signed
build instead, set `PROJECT_CHROME_HEADLESS_SHELL` to the absolute path of
its `chrome-headless-shell` executable. The adjacent `receipt.json` must
contain a four-part `version` and lowercase SHA-256 digests for `archiveSha256`,
`sourceSha256` and `signedSha256`. The version may differ from the pin.
The check rejects linked files and a mismatched executable digest rather than
launching a different browser. It neither signs software nor requests Full Disk Access.

```sh
./script/check-web.sh
# Or include the linked check after the full matrix:
CHECK_WEB=1 ./tool/check.sh
```

The runner copies the linked files to a fresh private temporary directory
outside the checkout. It uses that directory for the working directory,
home, temporary files and a new profile. The browser receives files and
input over a private debugging pipe, without a listening socket, desktop
automation or access to an existing browser session. Focus changes are
confined to the test page. Run the shell entry point, not the JS file
directly; an unsafe launch or missing setup fails the check.

A temporary debug build exports a read-only showcase snapshot for assertions;
ordinary builds omit it. The check covers Wasm startup, pointer click and
cancellation, Tab/Shift+Tab through GLFW, focus loss, held-key release, outside
HTML controls and browser defaults, UTF-8 editing and narrow-viewport resizing.
This explicit headless Chromium check does not cover Android/iOS, rasterized
visual output or WebKit.

## Specification and provenance

The [shared layout contract](spec/ui-layout.md) describes how to declare,
resolve and present a frame, including how to handle failure. Consumers define
and verify their own application behavior and ownership boundaries.

Original project code is copyright IgneousRed and is available under the
[MIT license](LICENSE), including commercial use. Keep its copyright and license
notice with copied library code. Odin and raylib retain their own licenses and
are not copied into this repository.
The showcase embeds Atkinson Hyperlegible Next with its SIL Open Font License
in `example/showcase/asset/OFL.txt`. Its exact source revision and binary
checksum are recorded in the [native lock](tool/native.lock.json). See the
[font provenance](example/showcase/asset/VENDORING.md).
Library consumers continue to supply their own fonts.

## Checking the source-copy package

Repository development builds use `tool/odin.sh`, which registers this
checkout's `src/` as the `odin_ui` collection. Consumers do not need this helper.

To verify the package along with the complete test matrix, run:

```sh
./tool/precommit --release
```

Release preparation requires staged publication checks, the dependency update
report and the full matrix, including setup integrity. It does not accept
`--only`. Set `CHECK_WEB=1` to include the linked browser smoke check.
Keep the package list in `tool/package.sh` aligned with the public packages.
The check builds the source-copy ZIP in `.work/package/`, verifies its checksum,
compares its contents with the original library and documents and exercises that exact
archive in a separate native/Wasm consumer. It contains one
`odin_ui/` folder ready to copy. Packaging prepares and validates a new archive
privately before replacing the previous ZIP, and produces
`.work/package/SHA256SUMS.txt`.

## Dependency management

Run `./tool/check-deps --offline` from a checkout or source archive to
validate the locks, compiler bootstrap and showcase font. It needs no setup,
network or installed toolchain. It reads the same explicit local inputs as
`tool/dev` without running their code, building tools or populating caches:

```sh
./tool/check-deps --local odin-lint=/path/to/odin-lint --offline
```

Local checkout fingerprints cover the working files, including uncommitted
changes. They are not Git revisions. A local archive must match the lock.
Omit `--offline` to also compare stable releases. Differences do not establish
compatibility or change pins. The report compares the locked LLVM and LLD
versions and formula revisions independently with Homebrew stable, not with
installed tools. A change to either requires a coordinated Odin rebuild and
verification of real `llvm_sancov` feedback. A failed lookup fails the check.

Review the staged diff and run `./tool/precommit` before committing. It runs
`./tool/check-publication --staged` and `./tool/check-deps --offline --staged`
against the Git index. The staged check skips `.local/deps.json` and inherited
shell choices and rejects explicit `--local`. Run `./tool/check-publication --revision HEAD`
before publication. Enable the Git hooks with `git config core.hooksPath .githooks`
instead of repeating those checks manually. When adding files, update the
public file list in `tool/check-publication` with the new paths.

Reserve online checks for dependency changes, requested maintenance or
release preparation (`./tool/precommit --release` includes them). Review the
exact source, hashes, supported hosts and affected consumers before changing
a lock.

### Compiler vetting policy

Compiler verification uses maximal compatible vetting on first-party packages:
`-vet -vet-tabs -vet-using-param -vet-nil-deref -vet-uninitialized
-vet-atomic-access -strict-style -warnings-as-errors`. Package scopes preserve
vendored dependencies and public APIs. Additional `-vet-unused-procedures`
checks use closed application entry points; attributed test procedures are not
classified as unused, because this compiler incorrectly reports them even under
`odin test`. All other vet checks still cover tests and library code. Keep the
existing targets, collections and defines. Compiler failure prevents shared lint;
report existing findings without weakening the checks.
