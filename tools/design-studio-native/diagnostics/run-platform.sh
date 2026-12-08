#!/bin/sh
set -eu

base=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
if [ "${1:-}" != "--inside-flatpak" ]; then
    experiment=${1:-}
    case "${experiment%-alias}" in
        baseline|split|plugin|unlisted-qml|listed-qml|no-prefer|versioned-import|runtime-first) ;;
        *) echo "Usage: sh $0 EXPERIMENT[-alias]" >&2; exit 2 ;;
    esac
    if [ "$#" -ne 1 ]; then
        echo "Specify exactly one experiment" >&2
        exit 2
    fi
    if [ -f /.flatpak-info ]; then
        exec flatpak-spawn --host flatpak run --filesystem="$base" --command=sh io.qt.qtdesignstudio \
            "$base/diagnostics/run-platform.sh" --inside-flatpak "$1"
    fi
    exec flatpak run --filesystem="$base" --command=sh io.qt.qtdesignstudio \
        "$base/diagnostics/run-platform.sh" --inside-flatpak "$1"
fi

experiment=$2
mode=${experiment%-alias}
case "$mode" in
    baseline|split|plugin|unlisted-qml|listed-qml|no-prefer|versioned-import|runtime-first) ;;
    *) echo "Invalid experiment: $mode" >&2; exit 2 ;;
esac
mkdir -p "$base/diagnostics/runs"
run=$(mktemp -d "$base/diagnostics/runs/$experiment.XXXXXX")
project="$run/project"
mkdir -p "$project/org/kde" "$run/home" "$run/data" "$run/config" "$run/cache"
cp "$base/project/"*.qml "$base/project/repro.qmlproject" "$project/"
qml_root=$(qtpaths6 --query QT_INSTALL_QML)
test -r "$qml_root/org/kde/kirigami/platform/qmldir"
ln -s "$qml_root/org/kde/kirigamiaddons" "$project/org/kde/kirigamiaddons"
if [ "$mode" = baseline ] || [ "$mode" = versioned-import ] || [ "$mode" = runtime-first ]; then
    ln -s "$qml_root/org/kde/kirigami" "$project/org/kde/kirigami"
else
    mkdir -p "$project/org/kde/kirigami/platform"
    for entry in "$qml_root/org/kde/kirigami/"*; do
        name=$(basename "$entry")
        if [ "$name" != platform ]; then
            ln -s "$entry" "$project/org/kde/kirigami/$name"
        fi
    done
    platform="$project/org/kde/kirigami/platform"
    for entry in "$qml_root/org/kde/kirigami/platform/"*; do
        name=$(basename "$entry")
        if [ "$name" != qmldir ]; then
            ln -s "$entry" "$platform/$name"
        fi
    done
    case "$mode" in
        plugin) sed 's/^optional plugin /plugin /' "$qml_root/org/kde/kirigami/platform/qmldir" > "$platform/qmldir" ;;
        no-prefer) sed '/^prefer /d' "$qml_root/org/kde/kirigami/platform/qmldir" > "$platform/qmldir" ;;
        *) cp "$qml_root/org/kde/kirigami/platform/qmldir" "$platform/qmldir" ;;
    esac
    if [ "$mode" = unlisted-qml ] || [ "$mode" = listed-qml ]; then
        printf 'import QtQuick\nItem {}\n' > "$platform/DiagnosticProbe.qml"
    fi
    if [ "$mode" = listed-qml ]; then
        printf 'DiagnosticProbe 2.0 DiagnosticProbe.qml\n' >> "$platform/qmldir"
    fi
fi
if [ "$mode" = versioned-import ]; then
    sed -i '/import org.kde.kirigami as Kirigami/a import org.kde.kirigami.platform 2.0' "$project/NativeOverview.ui.qml"
fi
if [ "$mode" = runtime-first ]; then
    sed -i "s|importPaths: \\[\"\\.\"\\]|importPaths: [\"$qml_root\", \".\"]|" "$project/repro.qmlproject"
fi
g++ -std=c++17 -shared -fPIC "$base/diagnostics/diagnostic-observer.cpp" \
    $(pkg-config --cflags --libs Qt6Core) -ldl -o "$run/observer.so"
export HOME="$run/home" XDG_DATA_HOME="$run/data"
export XDG_CONFIG_HOME="$run/config" XDG_CACHE_HOME="$run/cache"
export GSETTINGS_BACKEND=memory QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software
export DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent
export QDS_STORE_PROJECTSTORAGE_IN_PROJECT=1
launch_project=$project
case "$experiment" in
    *-alias)
        case "$project" in
            /var/home/*) launch_project="/home/${project#/var/home/}" ;;
            *) echo "Alias experiment requires a project under /var/home" >&2; exit 1 ;;
        esac
        if [ "$(realpath "$launch_project")" != "$(realpath "$project")" ]; then
            echo "Alias does not resolve to the project" >&2
            exit 1
        fi
        ;;
esac
status=0
timeout -k 3s 30s strace -f -qq -e trace=openat -s 512 -o "$run/trace" \
    env LD_PRELOAD="$run/observer.so" /app/bin/qtdesignstudio -settingspath "$run/config" \
    "$launch_project/repro.qmlproject" "$launch_project/NativeOverview.ui.qml" > "$run/designer.log" 2>&1 || status=$?
if [ "$status" -ne 124 ]; then
    tail -40 "$run/designer.log" >&2
    echo "Unexpected Designer status $status; evidence: $run" >&2
    exit 1
fi
for path in \
    "$run/data/QtProject/QtDesignStudio/source_path_v1.db" \
    "$run/cache/QtProject/QtDesignStudio/previewcache.db" \
    "$run/config/QtProject/QtDesignStudio.db"; do
    if ! grep -F "$path" "$run/trace" >/dev/null; then
        echo "Could not verify isolated path: $path" >&2
        exit 1
    fi
done
if grep -E 'openat\(.*\.var/app/io\.qt\.qtdesignstudio/(data|config|cache)/' "$run/trace" >/dev/null; then
    echo "Shared Designer state was accessed" >&2
    exit 1
fi
if ! grep -F 'QMLJS_LINK ' "$run/designer.log" >/dev/null; then
    echo "Editor linker observer did not run; evidence: $run" >&2
    exit 1
fi
printf '%s; evidence: %s\n' "$experiment" "$run"
grep -F 'QMLJS_LINK ' "$run/designer.log" | tail -10
grep -F 'QMLJS_DIAGNOSTIC ' "$run/designer.log" | sort -u || true
grep -F 'QMLJS_LOOKUP ' "$run/designer.log" | sort -u || true
