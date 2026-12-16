#!/bin/sh
set -eu
# Group names precede flags. Forward the remaining arguments to every Odin invocation.
project=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd -P)
if [ "${PROJECT_ROOT:-}" != "$project" ] || [ -z "${ODIN_UI_TOOLS:-}" ]; then
    exec "$project/tool/dev" "$project/tool/check.sh" "$@"
fi
cd "$project"

selected() {
    case " $groups " in
        ' all '|*" $1 "*) return 0 ;;
        *) return 1 ;;
    esac
}

groups=all
if [ "${1:-}" = --only ]; then
    shift
    groups=
    while [ "$#" -gt 0 ]; do
        case "$1" in
            tooling|layout|text|input|raylib|native|wasm|draw|replay|consumer)
                selected "$1" || groups="${groups:+$groups }$1" ;;
            -*) break ;;
            *) echo "Unknown check group: $1" >&2; exit 2 ;;
        esac
        shift
    done
    if [ -z "$groups" ] || [ "${CHECK_WEB:-0}" = 1 ]; then
        echo 'Select at least one group after --only. Use CHECK_WEB=1 with the full matrix only.' >&2
        exit 2
    fi
fi

if selected tooling; then
    mkdir -p .work
    for script in tool/*.sh; do
        sh -n "$script"
    done
    python3 -B tool/test_web_toolchain.py
    python3 -B tool/test_fuzz_driver.py
    python3 -B tool/test-dev.py
    "${NODE:-node}" tool/test-web-host.mjs
    if [ "$groups" = tooling ]; then exit 0; fi
fi

ODIN=$(./tool/odin.sh --compiler)
export ODIN
mkdir -p .work/build
vet_flags='-vet -vet-tabs -vet-using-param -vet-nil-deref -vet-uninitialized -vet-atomic-access -strict-style -warnings-as-errors'
owned_vet="$vet_flags -vet-packages:layout,text,input,raylib_ui,showcase,failure_policy,layout_tests,text_tests,input_tests,raylib_tests,draw_tests,consumer -strict-style-packages:layout,text,input,raylib_ui,showcase,failure_policy,layout_tests,text_tests,input_tests,raylib_tests,draw_tests,consumer"
work=$(mktemp -d "$PWD/.work/build/check.XXXXXX")
trap 'rm -rf "$work"' EXIT
for package in layout text input raylib; do
    selected "$package" || continue
    ./tool/odin.sh check "src/$package" -no-entry-point $owned_vet "$@"
    ./tool/odin.sh test "test/${package}_tests" $owned_vet "-out:$work/$package-tests" "$@"
done
if selected native; then
    ./tool/odin.sh check example/showcase $owned_vet "$@"
    ./tool/odin.sh check example/showcase $vet_flags -vet-unused-procedures -vet-packages:showcase "$@"
    # The host-owned failure-policy example is portable and runs its documented cases.
    ./tool/odin.sh run example/failure_policy $owned_vet "-out:$work/failure-policy" "$@"
    ./tool/odin.sh check example/failure_policy $vet_flags -vet-unused-procedures -vet-packages:failure_policy -strict-style-packages:failure_policy "$@"
fi
if selected wasm; then
    ./tool/odin.sh check example/showcase -target:js_wasm32 -define:RAYLIB_WASM_LIB=env.o -no-entry-point $owned_vet "$@"
    ./tool/odin.sh check example/showcase -target:js_wasm32 -define:RAYLIB_WASM_LIB=env.o -no-entry-point $vet_flags -vet-unused-procedures -vet-packages:showcase "$@"
    ./tool/odin.sh check example/showcase -target:js_wasm32 -define:RAYLIB_WASM_LIB=env.o -define:UI_WEB_SMOKE=true -no-entry-point $owned_vet "$@"
    ./tool/odin.sh check example/showcase -target:js_wasm32 -define:RAYLIB_WASM_LIB=env.o -define:UI_WEB_SMOKE=true -no-entry-point $vet_flags -vet-unused-procedures -vet-packages:showcase "$@"
    for package in layout text input; do
        ./tool/odin.sh check "src/$package" -target:js_wasm32 -no-entry-point $owned_vet "$@"
    done
    ./tool/odin.sh check example/failure_policy -target:js_wasm32 -no-entry-point $owned_vet "$@"
    ./tool/odin.sh check example/failure_policy -target:js_wasm32 -no-entry-point $vet_flags -vet-unused-procedures -vet-packages:failure_policy -strict-style-packages:failure_policy "$@"
fi
if selected draw || selected replay; then
    # Drawing captures use the real raylib measurements without a window or GPU.
    # Single-threaded tests also serialize raylib's process-global line spacing.
    case "$(uname -s)" in
        Darwin)
            draw_flags='-define:RAYLIB_SHARED=true'
            # The distribution's dylib uses @rpath; Odin links with @loader_path.
            ln -s "$RAYLIB_LIB_DIR/libraylib.620.dylib" "$work/libraylib.620.dylib" ;;
        Linux) draw_flags='-extra-linker-flags:-Wl,--wrap=BeginScissorMode,--wrap=EndScissorMode,--wrap=DrawRectangleRec,--wrap=DrawRectangleRounded,--wrap=DrawRectangleRoundedLinesEx,--wrap=DrawTextCodepoints' ;;
        *) echo 'Drawing capture checks support macOS and Linux.' >&2; exit 2 ;;
    esac
fi
if selected draw; then
    ./tool/odin.sh test test/draw_tests $owned_vet "$draw_flags" -define:ODIN_TEST_THREADS=1 "-out:$work/draw-tests" "$@"
fi
if selected replay; then
    # The replay examples use the same seeds/configuration as disposable exploration.
    ./tool/odin.sh build example/showcase $owned_vet "$draw_flags" -define:UI_REPLAY=true "-out:$work/showcase-replay" "$@"
    "$work/showcase-replay"
    ./tool/odin.sh check example/showcase $vet_flags "$draw_flags" -define:UI_REPLAY=true -vet-unused-procedures -vet-packages:showcase -strict-style-packages:showcase "$@"
    ./tool/odin.sh build example/failure_policy $owned_vet -define:UI_REPLAY=true "-out:$work/failure-replay" "$@"
    "$work/failure-replay"
    ./tool/odin.sh check example/failure_policy $vet_flags -define:UI_REPLAY=true -vet-unused-procedures -vet-packages:failure_policy -strict-style-packages:failure_policy "$@"
    python3 -B tool/test_replay.py "$work/showcase-replay" "$work/failure-replay"
fi
if selected consumer; then
    ./tool/check-vendored.sh "$@"
fi

# Run every shared rule once, after all selected compiler gates pass.
"$ODIN_LINT_BIN" \
    --root . --source-root src --collection odin_ui=src src example test

# Optional runtime dependencies are explicit; the portable check never installs them.
if [ "${CHECK_WEB:-0}" = 1 ]; then
    ./script/check-web.sh "$@"
fi
