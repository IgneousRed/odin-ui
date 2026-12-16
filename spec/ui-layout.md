# Frame-local layout

Each screen declares an ordered tree for each presented frame. The layout
engine resolves that tree into geometry. It owns neither application state nor
rendering. The design borrows Clay's small compositional core, not its complete
feature set.

The layout, text and input packages are independent of the renderer and
platform. The raylib adapter measures and draws. The application owns screen
composition, styles, state transitions and the platform lifecycle.

## Contract types

| Type | Meaning |
| --- | --- |
| `LayoutSize` | `width` and `height`, both decimal values. |
| `LayoutIndex` | An integer `index` into the declared tree. |
| `LayoutFailure` | Its `kind` is one of the four [failure kinds](#balanced-and-bounded-input). |
| `None` | No return payload. |

The contract treats the six styles (`RootStyle`, `ContainerStyle`, `TextStyle`,
`FieldStyle`, `ButtonStyle` and `SeparatorStyle`), trigger payloads (`Trigger`)
and tree representations (`LayoutTree` and `LayoutOutput`) as opaque.

## Layout definition

Start the frame with `begin`, declare its children in order, then call `finish`.
Each child declaration returns the child's index.

| Operation | Result |
| --- | --- |
| `begin(viewport: LayoutSize, root: RootStyle)` | `None` |
| `row(style: ContainerStyle)` | `LayoutIndex` |
| `column(style: ContainerStyle)` | `LayoutIndex` |
| `text(content: String, style: TextStyle)` | `LayoutIndex` |
| `field(content: String, trigger: Trigger, style: FieldStyle)` | `LayoutIndex` |
| `button(content: String, trigger: Trigger, style: ButtonStyle)` | `LayoutIndex` |
| `separator(style: SeparatorStyle)` | `LayoutIndex` |
| `space()` | `LayoutIndex` |
| `close()` | `None` |
| `finish()` | `nil` on success, otherwise a `LayoutFailure` |

### Frame-local ordered tree

`begin` creates one ordered screen tree at the viewport. Until `finish`, declare
only visible rows, columns, text, fields, buttons and separators, plus grow
space to separate groups. Each `row` or `column` makes its container current
until the matching `close`. Ordinary Odin procedures compose these constructs
into project-specific UI such as a top bar.

### Only meaningful node data

Nodes carry geometry, prepared measurement data and optional trigger data for
the current frame. The builder measures the text in text nodes, fields and
buttons. Buttons, fields and explicitly actionable containers carry opaque
triggers. Ordinary containers and grow space carry no action. A separator
infers its orientation from its parent rather than requiring a separate
horizontal or vertical input.

### Meaningful zero values

Every omitted or zero-initialized field selects its common valid meaning.
Nil sizing fits content, nil failure means success, zero padding and gap add
no space, and zero direction and alignment use their defaults.

### Ordinary Odin composition

Reusable controls, loops and conditions are ordinary Odin. Layout adds no
markup, parser, stylesheet, retained widget hierarchy or component model.

### Self-contained library

Layout, text and input depend only on Odin core libraries. The raylib adapter
adds raylib. None imports consumer state, application, catalog, screen, label
or product types. Application code supplies final visible values, styles and
opaque triggers.

### Single screen representation

Resolution fills in sizes and absolute positions on the declared nodes. It
produces no parallel screen-specific layout value, draw list, hit-region list
or action table. Prepared text lines are disposable data derived on those same
nodes, not another screen representation.

After success, the same immutable geometry supports explicit painting and
evaluation of the next input. Repeating `finish` is read-only. Builder or
action changes after success fail. Only `begin` starts the next declaration.

### Presented frame sequence

Evaluate input against the geometry and actions of the frame the user can see.
Do not rebuild layout before input. The resulting application state produces
and presents one successor frame. When the viewport changes, replace the
presentation without applying pointer input to the previous viewport's geometry.

### Balanced and bounded input

The failure union distinguishes four kinds of failure:

1. `invalid_dimensions` — a dimension is invalid.
2. `unbalanced` — declaration calls are unbalanced.
3. `node_capacity_exceeded` — the frame ran out of node storage.
4. `depth_capacity_exceeded` — nesting exceeded the available depth.

Nil means success. Callers may read finalized rectangles only after success.
A failure stays recorded on the frame and exposes no partial layout. Failed
or unfinished frames cannot supply hits or begin drawing clips.

## Layout resolution

`resolve(tree: LayoutTree, viewport: LayoutSize)` returns a `LayoutOutput`.
The output describes the [same screen nodes](#single-screen-representation).

### Axis resolution

| Sizing | Rule |
| --- | --- |
| Fixed | Keep the declared size. |
| Fit | Take the content size. |
| Grow | Start at the content size and share positive free space equally with other grow children. |

Fit and grow children may compress but never become negative.

### Final position pass

The engine positions children in declaration order inside the parent's
padding. Horizontal and vertical alignment are independent and apply to the
physical axes. Both default to centre.

### Pure and host-testable

Equal trees and viewport sizes produce equal rectangles. Resolution reads no
application state, clock, input device, Android API or renderer state.

### Builder owns measurement

The screen builder measures visible text with the same font and spacing used
for drawing and supplies its intrinsic size. The general resolver knows
nothing about fonts, renderer state or project-specific text semantics.

Multiline content fits every measured line, including ordinary padding for
controls, so scrolling can reach the full content. Wrapping derives intrinsic
height without changing the declared sizing. Non-scrolling fit content may
compress under the [axis resolution rules](#axis-resolution).

### General drawing

The normal paint pass executes explicit commands in the supplied order. It
reads resolved geometry and complete appearance arguments, not `MeaningfulState`,
`LocalState` or project-specific meaning. It never measures, wraps or mutates
geometry. An empty paint pass does nothing.

Generation-checked handles reject stale frames and other builders. When visible
nodes overlap, the first eligible button under the pointer wins in reverse
declaration order.

### Rounded control geometry

Drawing and hit testing clamp a corner radius to half the smaller resolved
dimension. Zero-area controls neither draw nor receive hits. Borders never
use negative dimensions.

### Trigger meaning

A visible button carries the smallest stable trigger value the application
needs to identify its result. A trigger combines a stable semantic path with
an opaque payload for the typed application action. The payload lives with the
presented nodes until their input is consumed. The nodes carry actions without
a separate lookup table or path decoder. The general screen library neither
interprets triggers nor applies application state changes.

### Resolution failure

A failed screen is never presented. Development fails immediately so the
declaration defect is visible. The reference production host follows this
[failure policy](../example/failure_policy/):

1. Retain the previous successful frame only while its storage and borrowed
   data remain valid and it still describes the current state and viewport.
2. Otherwise, clear outstanding capture, suspend ordinary UI actions and
   present a host-owned error surface independent of the failed layout.
3. Resume ordinary presentation only with a successfully finalized successor.

The host owns allocation, state correspondence, error drawing and recovery.
The library reports failure and rejects hits on failed frames.
