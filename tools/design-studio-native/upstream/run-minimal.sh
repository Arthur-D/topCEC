#!/bin/sh
set -eu

root=$1
mode=$2
label=${3:-$mode}
case "$mode" in
    outside|inside|inside-filter) ;;
    *) echo "Invalid mode: $mode" >&2; exit 1 ;;
esac
case "$label" in
    *[!A-Za-z0-9_-]*|'') echo "Invalid run label" >&2; exit 1 ;;
esac
run="$root/runs/minimal-$label"
project="$run/project"
state="$run/state"

if [ -e "$run" ]; then
    echo "Run already exists: $run; supply a fresh third-argument label" >&2
    exit 1
fi
mkdir -p "$project" "$state/data" "$state/config" "$state/cache" "$state/home"
cp "$root/minimal/outside/"*.qml "$root/minimal/outside/repro.qmlproject" "$project/"
if [ "$mode" = inside ] || [ "$mode" = inside-filter ]; then
    cp -a "$root/minimal/external/Example" "$project/"
    sed -i 's/importPaths: \[".", "..\/external"\]/importPaths: ["."]/' "$project/repro.qmlproject"
    imports="$project"
    if [ "$mode" = inside-filter ]; then
        sed -i '/QmlFiles/a\    Files { directory: "."; filter: "*.metainfo" }' "$project/repro.qmlproject"
    fi
else
    cp -a "$root/minimal/external" "$run/external"
    imports="$run/external"
fi

export HOME="$state/home"
export XDG_DATA_HOME="$state/data"
export XDG_CONFIG_HOME="$state/config"
export XDG_CACHE_HOME="$state/cache"
export QT_QPA_PLATFORM=offscreen
export QT_QUICK_BACKEND=software
export QML_IMPORT_PATH=/app/lib/qml
export QML2_IMPORT_PATH=/app/lib/qml
export QML_IMPORT_TRACE=1
export DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent
export GSETTINGS_BACKEND=memory
export QDS_STORE_PROJECTSTORAGE_IN_PROJECT=1

QML_IMPORT_PATH="$imports:/usr/lib/qml:/app/lib/qml" timeout -k 2s 4s \
    qml "$project/main.qml" > "$run/runtime.log" 2>&1 || runtime_status=$?
printf '%s\n' "${runtime_status:-0}" > "$run/runtime.status"
timeout -k 3s 18s strace -f -qq -e trace=execve,openat -s 300 -o "$run/files.trace" \
    /app/bin/qtdesignstudio -settingspath "$state/config" \
    "$project/repro.qmlproject" "$project/Case.ui.qml" > "$run/designer.log" 2>&1 || status=$?
printf '%s\n' "${status:-0}" > "$run/status"
if [ "${runtime_status:-0}" -ne 124 ] || [ "${status:-0}" -ne 124 ]; then
    echo "ERROR: unexpected runtime or Designer exit; see $run/*.status and logs" >&2
    exit 1
fi
for path in \
    "$state/data/QtProject/QtDesignStudio/source_path_v1.db" \
    "$state/cache/QtProject/QtDesignStudio/previewcache.db" \
    "$state/config/QtProject/QtDesignStudio.db"; do
    if ! grep -F "$path" "$run/files.trace" >/dev/null; then
        echo "ERROR: isolated Designer path was not verified: $path" >&2
        exit 1
    fi
done
if grep -E 'openat\(.*\.var/app/io\.qt\.qtdesignstudio/(data|config|cache)/' "$run/files.trace" >/dev/null; then
    echo "ERROR: shared Designer data was accessed" >&2
    exit 1
fi
printf '%s: ' "$mode"
grep -E 'Skipping node with unknown type' "$run/designer.log" | sort -u | tr '\n' ';' || true
printf '\n'
