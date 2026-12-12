#!/bin/sh
set -eu
project=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd -P)
if [ "${PROJECT_ROOT:-}" != "$project" ] || [ -z "${PROJECT_NIX_ENVIRONMENT:-}" ]; then
    exec "$project/tool/dev" "$project/tool/package.sh" "$@"
fi
cd "$project"
root=$PWD
version=$(head -n 1 VERSION)
# Precommit audits the Git index. Source archives have no index; package only
# the explicit inputs below and reject links instead of following external data.
if [ -n "$(find src LICENSE VERSION MIGRATING.md VENDORING.md -type l -print)" ]; then
    echo 'Source-copy packages require ordinary source files, not symlinks.' >&2
    exit 2
fi
mkdir -p .work/package
work=$(mktemp -d "$root/.work/package/stage.XXXXXX")
trap 'rm -rf "$work"' EXIT
mkdir "$work/odin_ui"
# Share the launcher's explicit file list. Local files beside sources are not release inputs.
while IFS= read -r path || [ -n "$path" ]; do
    case "$path" in
        src/*/../*|src/../*) echo "Invalid library source path: $path" >&2; exit 2 ;;
        src/*.odin)
            [ -f "$path" ] || { echo "Missing library source: $path" >&2; exit 2; }
            relative=${path#src/}
            mkdir -p "$work/odin_ui/${relative%/*}"
            cp "$path" "$work/odin_ui/$relative"
            ;;
    esac
done < nix/source-files
cp LICENSE VERSION MIGRATING.md "$work/odin_ui/"
cp VENDORING.md "$work/odin_ui/README.md"
filename="odin_ui-v$version.zip"
archive="$root/.work/package/$filename"
# Prepare and verify privately; preparation failures leave the previous archive intact.
(cd "$work" && zip -qr "$filename" odin_ui && unzip -tq "$filename" >/dev/null)
(
    cd "$work"
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$filename"
    else
        shasum -a 256 "$filename"
    fi
) > "$work/SHA256SUMS.txt"
mv "$work/$filename" "$archive"
mv "$work/SHA256SUMS.txt" "$root/.work/package/SHA256SUMS.txt"
printf '%s\n' "$archive"
