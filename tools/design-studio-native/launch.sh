#!/bin/sh
set -eu

base=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
if [ "${1:-}" != "--inside-flatpak" ]; then
    case "${1:-}" in
        ""|--prepare|--self-test) ;;
        *) echo "Usage: sh $0 [--prepare|--self-test]" >&2; exit 2 ;;
    esac
    if [ "$#" -gt 1 ]; then
        echo "Usage: sh $0 [--prepare|--self-test]" >&2
        exit 2
    fi
    if [ -f /.flatpak-info ]; then
        exec flatpak-spawn --host flatpak run --command=sh io.qt.qtdesignstudio \
            "$base/launch.sh" --inside-flatpak "$@"
    fi
    exec flatpak run --command=sh io.qt.qtdesignstudio \
        "$base/launch.sh" --inside-flatpak "$@"
fi

shift
mode=${1:-interactive}
case "$mode" in
    interactive|--prepare|--self-test) ;;
    *) echo "Invalid launch mode: $mode" >&2; exit 2 ;;
esac

state=$(mktemp -d /tmp/topcec-qds-native.XXXXXX)
mkdir -p "$state/home" "$state/data" "$state/config" "$state/cache"
export HOME="$state/home" XDG_DATA_HOME="$state/data"
export XDG_CONFIG_HOME="$state/config" XDG_CACHE_HOME="$state/cache"
export GSETTINGS_BACKEND=memory

qml_root=$(qtpaths6 --query QT_INSTALL_QML)
case "$qml_root" in
    /*) ;;
    *) echo "Invalid Qt QML import directory: $qml_root" >&2; exit 1 ;;
esac
for module in kirigami kirigamiaddons/formcard; do
    if [ ! -r "$qml_root/org/kde/$module/qmldir" ]; then
        echo "Required QML module is missing: $qml_root/org/kde/$module/qmldir" >&2
        exit 1
    fi
done

project="$base/project"
if [ "$mode" = "--self-test" ]; then
    project="$state/project"
    mkdir -p "$project"
    cp "$base/project/repro.qmlproject" "$base/project/NativeOverview.ui.qml" \
        "$base/project/NativePreview.qml" "$project/"
fi
if [ -L "$project/org" ] || [ -L "$project/org/kde" ]; then
    echo "Refusing to create an overlay through a symlinked project directory" >&2
    exit 1
fi
mkdir -p "$project/org/kde"
marker="$project/org/kde/.topcec-qml-root"
old_root=
if [ -e "$marker" ] || [ -L "$marker" ]; then
    if [ ! -f "$marker" ] || [ -L "$marker" ]; then
        echo "Invalid overlay marker: $marker" >&2
        exit 1
    fi
    IFS= read -r old_root < "$marker"
fi
for module in kirigami kirigamiaddons; do
    link="$project/org/kde/$module"
    if [ -e "$link" ] || [ -L "$link" ]; then
        if [ ! -L "$link" ]; then
            echo "Refusing to replace non-symlink overlay path: $link" >&2
            exit 1
        fi
        target=$(readlink "$link")
        if [ "$target" != "$qml_root/org/kde/$module" ] \
            && { [ -z "$old_root" ] || [ "$target" != "$old_root/org/kde/$module" ]; }; then
            echo "Refusing to replace unrecognized overlay link: $link -> $target" >&2
            exit 1
        fi
    fi
done
for module in kirigami kirigamiaddons; do
    link="$project/org/kde/$module"
    target="$qml_root/org/kde/$module"
    if [ ! -L "$link" ] || [ "$(readlink "$link")" != "$target" ]; then
        ln -sfn "$target" "$link"
    fi
done
printf '%s\n' "$qml_root" > "$marker"
printf 'Runtime QML directory: %s\nProject: %s/repro.qmlproject\n' "$qml_root" "$project"
if [ "$mode" = "--prepare" ]; then
    exit 0
fi
if [ "$mode" = "--self-test" ]; then
    export QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software
    export DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent QDS_STORE_PROJECTSTORAGE_IN_PROJECT=1
    trace="$state/files.trace"
    log="$state/designer.log"
    status=0
    timeout -k 3s 25s strace -f -qq -e trace=openat -s 512 -o "$trace" \
        /app/bin/qtdesignstudio -settingspath "$state/config" \
        "$project/repro.qmlproject" "$project/NativeOverview.ui.qml" > "$log" 2>&1 || status=$?
    if [ "$status" -ne 124 ]; then
        cat "$log" >&2
        echo "Designer diagnostic exited unexpectedly: $status" >&2
        exit 1
    fi
    for path in \
        "$state/data/QtProject/QtDesignStudio/source_path_v1.db" \
        "$state/cache/QtProject/QtDesignStudio/previewcache.db" \
        "$state/config/QtProject/QtDesignStudio.db"; do
        if ! grep -F "$path" "$trace" >/dev/null; then
            echo "Could not verify isolated Designer path: $path" >&2
            exit 1
        fi
    done
    if grep -E 'openat\(.*\.var/app/io\.qt\.qtdesignstudio/(data|config|cache)/' "$trace" >/dev/null; then
        echo "Designer accessed shared Flatpak state" >&2
        exit 1
    fi
    if grep -F 'Skipping node with unknown type' "$log" >/dev/null; then
        cat "$log" >&2
        exit 1
    fi
    if ! grep -F 'Start QMLPuppets from:' "$log" >/dev/null; then
        cat "$log" >&2
        echo "Designer did not start its QML Puppets" >&2
        exit 1
    fi
    database="$project/projectstorage.db"
    modules="$state/data/QtProject/QtDesignStudio/modules.db"
    count=$(sqlite3 -readonly "$database" \
        "ATTACH DATABASE 'file:$modules?mode=ro' AS mods;
         SELECT count(*) FROM exportedTypeNames e JOIN mods.modules m ON m.moduleId=e.moduleId
         WHERE (m.name='org.kde.kirigami.controls' AND e.name='Heading')
            OR (m.name='org.kde.kirigamiaddons.formcard' AND e.name IN ('FormCard','FormSwitchDelegate'));")
    if [ "$count" -ne 3 ]; then
        echo "Expected three native type exports, found $count" >&2
        exit 1
    fi
    grep -E '^(Warning:|Error:|.*[Ww]arning|.*[Ee]rror)' "$log" || true
    echo "Verified isolated Designer state and native type exports; rendering is not verified by this test."
    exit 0
fi

printf 'Isolated Designer state: %s\n' "$state"
exec /app/bin/qtdesignstudio -settingspath "$state/config" \
    "$project/repro.qmlproject" "$project/NativeOverview.ui.qml"
