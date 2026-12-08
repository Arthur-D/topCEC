#!/bin/sh
set -eu

base=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
if [ "${1:-}" != "--inside-flatpak" ]; then
    if [ "$#" -ne 0 ]; then
        echo "Usage: sh $0" >&2
        exit 2
    fi
    if [ -f /.flatpak-info ]; then
        exec flatpak-spawn --host flatpak run --filesystem="$base" --command=sh io.qt.qtdesignstudio \
            "$base/diagnostics/run-palette.sh" --inside-flatpak
    fi
    exec flatpak run --filesystem="$base" --command=sh io.qt.qtdesignstudio \
        "$base/diagnostics/run-palette.sh" --inside-flatpak
fi

mkdir -p "$base/diagnostics/runs"
run=$(mktemp -d "$base/diagnostics/runs/palette.XXXXXX")
project="$run/project"
mkdir -p "$project/org/kde/kirigami/controls/designer" \
    "$project/org/kde/kirigamiaddons/formcard/designer" "$project/designer" \
    "$run/home" "$run/data" "$run/config" "$run/cache"
cp "$base/project/"*.qml "$base/project/repro.qmlproject" "$project/"
sed -i '/QmlFiles/a\    Files { directory: "."; filter: "*.metainfo" }' "$project/repro.qmlproject"
qml_root=$(qtpaths6 --query QT_INSTALL_QML)
for module in kirigami kirigamiaddons; do
    case "$module" in
        kirigami) sub=controls ;;
        kirigamiaddons) sub=formcard ;;
    esac
    for entry in "$qml_root/org/kde/$module/"*; do
        name=$(basename "$entry")
        if [ "$name" != "$sub" ]; then
            ln -s "$entry" "$project/org/kde/$module/$name"
        fi
    done
    for entry in "$qml_root/org/kde/$module/$sub/"*; do
        name=$(basename "$entry")
        if [ "$name" != designer ]; then
            ln -s "$entry" "$project/org/kde/$module/$sub/$name"
        fi
    done
    cp "$base/diagnostics/native.metainfo" "$project/org/kde/$module/$sub/designer/native.metainfo"
done
cp "$base/diagnostics/native.metainfo" "$project/designer/native.metainfo"

export HOME="$run/home" XDG_DATA_HOME="$run/data"
export XDG_CONFIG_HOME="$run/config" XDG_CACHE_HOME="$run/cache"
export GSETTINGS_BACKEND=memory QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software
export DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent QDS_STORE_PROJECTSTORAGE_IN_PROJECT=1
status=0
timeout -k 3s 30s strace -f -qq -e trace=openat -s 512 -o "$run/trace" \
    /app/bin/qtdesignstudio -settingspath "$run/config" \
    "$project/repro.qmlproject" "$project/NativeOverview.ui.qml" > "$run/designer.log" 2>&1 || status=$?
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
database="$project/projectstorage.db"
modules="$run/data/QtProject/QtDesignStudio/modules.db"
count=$(sqlite3 -readonly "$database" \
    "ATTACH DATABASE 'file:$modules?mode=ro' AS mods;
     SELECT count(*) FROM exportedTypeNames e JOIN mods.modules m ON m.moduleId=e.moduleId
     WHERE (m.name='org.kde.kirigami.controls' AND e.name='Heading')
        OR (m.name='org.kde.kirigamiaddons.formcard' AND e.name IN ('FormCard','FormSwitchDelegate'));")
if [ "$count" -ne 3 ]; then
    echo "Expected three native exports, found $count; evidence: $run" >&2
    exit 1
fi
printf 'Evidence: %s\n' "$run"
printf 'Project metainfo file opens:\n'
grep -F '/native.metainfo' "$run/trace" || true
sqlite3 -readonly "$database" \
    "ATTACH DATABASE 'file:$modules?mode=ro' AS mods;
     SELECT m.name,e.name,coalesce(a.itemLibrary,'<no annotation>')
     FROM exportedTypeNames e JOIN mods.modules m ON m.moduleId=e.moduleId
     LEFT JOIN typeAnnotations a ON a.typeId=e.typeId
     WHERE (m.name='org.kde.kirigami.controls' AND e.name='Heading')
        OR (m.name='org.kde.kirigamiaddons.formcard' AND e.name IN ('FormCard','FormSwitchDelegate'));"
printf 'Indexed inherited properties:\n'
sqlite3 -readonly "$database" \
    "ATTACH DATABASE 'file:$modules?mode=ro' AS mods;
     WITH RECURSIVE tree(root,typeId) AS (
       SELECT m.name || '/' || e.name,e.typeId
       FROM exportedTypeNames e JOIN mods.modules m ON m.moduleId=e.moduleId
       WHERE (m.name='org.kde.kirigami.controls' AND e.name='Heading')
          OR (m.name='org.kde.kirigamiaddons.formcard' AND e.name IN ('FormCard','FormSwitchDelegate'))
       UNION SELECT tree.root,p.prototypeId FROM tree
       JOIN prototypes p ON p.typeId=tree.typeId WHERE p.prototypeId>0
     )
     SELECT tree.root,pd.name,t.name FROM tree
     JOIN propertyDeclarations pd ON pd.typeId=tree.typeId JOIN types t ON t.typeId=tree.typeId
     WHERE pd.name IN ('text','checked','maximumWidth') ORDER BY tree.root,pd.name;"
