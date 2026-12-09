#!/bin/sh
set -eu

base=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
if [ "${1:-}" != "--inside-flatpak" ]; then
    if [ "$#" -ne 1 ]; then
        echo "Usage: sh $0 <saved NativeOverview.ui.qml>" >&2
        exit 2
    fi
    saved=$(realpath -e -- "$1")
    if [ -f /.flatpak-info ]; then
        exec flatpak-spawn --host flatpak run --command=sh io.qt.qtdesignstudio \
            "$base/diagnostics/validate-unqualified.sh" --inside-flatpak "$saved"
    fi
    exec flatpak run --command=sh io.qt.qtdesignstudio \
        "$base/diagnostics/validate-unqualified.sh" --inside-flatpak "$saved"
fi

if [ "$#" -ne 2 ] || [ ! -f "$2" ]; then
    echo "Expected a saved QML document" >&2
    exit 2
fi
mkdir -p "$base/diagnostics/runs"
run=$(mktemp -d "$base/diagnostics/runs/validate-unqualified.XXXXXX")
project="$run/project"
mkdir -p "$project/org/kde" "$run/home" "$run/data" "$run/config" "$run/cache"
cp "$2" "$project/NativeOverview.ui.qml"
cp "$base/diagnostics/SavedDocumentProbe.qml" "$project/SavedDocumentProbe.qml"
qml_root=$(qtpaths6 --query QT_INSTALL_QML)
ln -s "$qml_root/org/kde/kirigami" "$project/org/kde/kirigami"
ln -s "$qml_root/org/kde/kirigamiaddons" "$project/org/kde/kirigamiaddons"
export HOME="$run/home" XDG_DATA_HOME="$run/data"
export XDG_CONFIG_HOME="$run/config" XDG_CACHE_HOME="$run/cache"
export GSETTINGS_BACKEND=memory QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software
export DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent

lint_status=0
qmllint --ignore-settings -W 0 -I "$project" -I /app/lib/qml \
    "$project/NativeOverview.ui.qml" || lint_status=$?
runtime_status=0
timeout 20s qml -I "$project" "$project/SavedDocumentProbe.qml" || runtime_status=$?
printf 'Evidence copy: %s\nLint status: %s; runtime status: %s\n' \
    "$project/NativeOverview.ui.qml" "$lint_status" "$runtime_status"
if [ "$lint_status" -ne 0 ] || [ "$runtime_status" -ne 0 ]; then
    exit 1
fi
