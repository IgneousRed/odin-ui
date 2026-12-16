#!/bin/sh
set -eu
project=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd -P)
if [ "${PROJECT_ROOT:-}" != "$project" ] || [ -z "${ODIN_UI_TOOLS:-}" ]; then
    exec "$project/tool/dev" "$project/script/check-web.sh" "$@"
fi
cd "$project"
if [ "$(uname -s)" = Darwin ] && [ ! -x "${CHROMIUM_BIN:-}" ]; then
    echo 'Run ./tool/dev setup --web --browser first.' >&2
    exit 2
fi
mkdir -p .work/build
work=$(mktemp -d "$PWD/.work/build/web-check.XXXXXX")
trap 'rm -rf "$work"' EXIT
# Inspection exports are restricted to this temporary debug artifact.
UI_WEB_SMOKE=true WEB_OUTPUT_DIR="$work/web" ./tool/build-example.sh web "$@"
"${NODE:-node}" script/check-web.mjs "$work/web"
