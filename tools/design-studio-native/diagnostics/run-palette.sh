#!/bin/sh
set -eu

base=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
if [ "${1:-}" != "--inside-flatpak" ]; then
    mode=${1:-baseline}
    case "$mode" in baseline|baseline-alias|injected|interactive|wrappers|interactive-wrappers) ;; *)
        echo "Usage: sh $0 [baseline|baseline-alias|injected|interactive|wrappers|interactive-wrappers]" >&2
        exit 2
        ;; esac
    if [ "$#" -gt 1 ]; then echo "Specify at most one experiment" >&2; exit 2; fi
    if [ -f /.flatpak-info ]; then
        exec flatpak-spawn --host flatpak run --command=sh io.qt.qtdesignstudio \
            "$base/diagnostics/run-palette.sh" --inside-flatpak "$mode"
    fi
    exec flatpak run --command=sh io.qt.qtdesignstudio \
        "$base/diagnostics/run-palette.sh" --inside-flatpak "$mode"
fi

mode=${2:-}
case "$mode" in baseline|baseline-alias|injected|interactive|wrappers|interactive-wrappers) ;; *) echo "Invalid experiment: $mode" >&2; exit 2 ;; esac
mkdir -p "$base/diagnostics/runs"
run=$(mktemp -d "$base/diagnostics/runs/palette-$mode.XXXXXX")
project="$run/project"
mkdir -p "$project/org/kde/kirigami/controls/designer" \
    "$project/org/kde/kirigamiaddons/formcard/designer" "$project/designer" \
    "$run/home" "$run/data" "$run/config" "$run/cache"
cp "$base/project/"*.qml "$base/project/repro.qmlproject" "$project/"
if [ "$mode" = wrappers ] || [ "$mode" = interactive-wrappers ]; then
    cp "$base/diagnostics/wrappers/"*.qml "$project/"
fi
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
ln -s /app/share/qtcreator/qmldesigner/itemLibrary/images "$project/designer/images"

export HOME="$run/home" XDG_DATA_HOME="$run/data"
export XDG_CONFIG_HOME="$run/config" XDG_CACHE_HOME="$run/cache"
export GSETTINGS_BACKEND=memory QDS_STORE_PROJECTSTORAGE_IN_PROJECT=1
preload=
if [ "$mode" = injected ] || [ "$mode" = interactive ]; then
    core=/app/lib/qtcreator/libQmlDesignerCore.so.4.8.2
    expected_core=143cd4e8f3ad6be721f7c877d02610ca955936d74b79d117711598ce215efcf0
    qt_core="$(qtpaths6 --query QT_INSTALL_LIBS)/libQt6Core.so.6"
    expected_qt_core=2662d8eb7c340dfdc48df15338681b2ad00cb55d13d8f7b881df3e748ec4018f
    if ! grep -Fx 'app-commit=13a15c60641b30d778fb5a8c15695b61cab71a52c70fe5ad0b73c5fde5a8e349' /.flatpak-info >/dev/null \
        || ! grep -Fx 'runtime-commit=58a3c36a9e2cbd3fb3507d88d9195b3dcb8e8cde7bce86a0a0a5700a28a0ea18' /.flatpak-info >/dev/null \
        || [ ! -r "$core" ] || [ "$(sha256sum "$core" | cut -d ' ' -f 1)" != "$expected_core" ] \
        || [ ! -r "$qt_core" ] || [ "$(sha256sum "$qt_core" | cut -d ' ' -f 1)" != "$expected_qt_core" ] \
        || [ "$(qtpaths6 --query QT_VERSION)" != 6.10.3 ]; then
        echo "Unsupported Designer/Qt build for the private-ABI palette diagnostic; see diagnostics/README.md" >&2
        exit 1
    fi
    g++ -std=c++17 -shared -fPIC "$base/diagnostics/palette-observer.cpp" \
        $(pkg-config --cflags --libs Qt6Core) -ldl -o "$run/palette-observer.so"
    export PALETTE_DIAGNOSTIC_ROOT="$project/designer"
    preload="$run/palette-observer.so"
fi
if [ "$mode" = interactive ] || [ "$mode" = interactive-wrappers ]; then
    printf 'Temporary project: %s/repro.qmlproject\nIsolated state: %s\n' "$project" "$run"
    if [ "$mode" = interactive ]; then
        printf 'Close this Designer instance to end the diagnostic intervention.\n'
    fi
    exec env LD_PRELOAD="$preload" /app/bin/qtdesignstudio -settingspath "$run/config" \
        "$project/repro.qmlproject" "$project/NativeOverview.ui.qml"
fi
export QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software
export DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent
status=0
launch_project=$project
if [ "$mode" = baseline-alias ]; then
    case "$project" in
        /var/home/*) launch_project="/home/${project#/var/home/}" ;;
        *) echo "Alias experiment requires a project under /var/home" >&2; exit 1 ;;
    esac
    if [ "$(realpath "$launch_project")" != "$(realpath "$project")" ]; then
        echo "Alias does not resolve to the project" >&2
        exit 1
    fi
fi
timeout -k 3s 30s strace -f -qq -e trace=openat -s 512 -o "$run/trace" \
    env LD_PRELOAD="$preload" /app/bin/qtdesignstudio -settingspath "$run/config" \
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
if [ "$mode" = injected ]; then
    if ! grep -F "Palette diagnostic annotation root: $project/designer" "$run/designer.log" >/dev/null \
        || ! grep -F "$project/designer/native.metainfo" "$run/trace" >/dev/null; then
        echo "Injected metadata was not consumed; evidence: $run" >&2
        exit 1
    fi
elif grep -F '/native.metainfo' "$run/trace" >/dev/null; then
    echo "Unexpected project metainfo open; evidence: $run" >&2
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
annotations=$(sqlite3 -readonly "$database" \
    "ATTACH DATABASE 'file:$modules?mode=ro' AS mods;
     SELECT count(*) FROM exportedTypeNames e JOIN mods.modules m ON m.moduleId=e.moduleId
     JOIN typeAnnotations a ON a.typeId=e.typeId
     WHERE ((m.name='org.kde.kirigami.controls' AND e.name='Heading')
         OR (m.name='org.kde.kirigamiaddons.formcard' AND e.name IN ('FormCard','FormSwitchDelegate')))
       AND a.itemLibrary IS NOT NULL AND a.itemLibrary != '';")
expected=0
if [ "$mode" = injected ]; then expected=3; fi
if [ "$annotations" -ne "$expected" ]; then
    echo "Expected $expected native annotations, found $annotations; evidence: $run" >&2
    exit 1
fi
if [ "$mode" = wrappers ]; then
    wrappers=$(sqlite3 -readonly "$database" \
        "ATTACH DATABASE 'file:$modules?mode=ro' AS mods;
         SELECT count(*) FROM types t
         JOIN prototypes p ON p.typeId=t.typeId JOIN types parent ON parent.typeId=p.prototypeId
         JOIN exportedTypeNames e ON e.typeId=t.typeId JOIN mods.modules m ON m.moduleId=e.moduleId
         WHERE m.name='$project' AND
           ((t.name='PaletteHeading.qml' AND e.name='PaletteHeading' AND parent.name='Heading.qml')
            OR (t.name='PaletteFormCard.qml' AND e.name='PaletteFormCard' AND parent.name='FormCard.qml')
            OR (t.name='PaletteFormSwitch.qml' AND e.name='PaletteFormSwitch' AND parent.name='FormSwitchDelegate.qml'));")
    if [ "$wrappers" -ne 3 ]; then
        echo "Expected three native-derived wrapper exports, found $wrappers; evidence: $run" >&2
        exit 1
    fi
    echo "Indexed three project-local wrappers with native prototypes."
fi
if [ "$mode" = injected ]; then
    valid=$(sqlite3 -readonly "$database" \
        "ATTACH DATABASE 'file:$modules?mode=ro' AS mods;
         SELECT count(*) FROM exportedTypeNames e JOIN mods.modules m ON m.moduleId=e.moduleId
         JOIN typeAnnotations a ON a.typeId=e.typeId
         WHERE json_extract(a.itemLibrary,'\$[0].category')='Native Kirigami Test'
           AND ((m.name='org.kde.kirigami.controls' AND e.name='Heading'
                 AND json_extract(a.itemLibrary,'\$[0].name')='Native Kirigami Heading'
                 AND json_extract(a.itemLibrary,'\$[0].import')='org.kde.kirigami'
                 AND json_extract(a.itemLibrary,'\$[0].properties[0][0]')='text'
                 AND json_extract(a.itemLibrary,'\$[0].properties[0][1]')='binding'
                 AND json_extract(a.itemLibrary,'\$[0].properties[0][2]')='qsTr(\"Native heading\")'
                 AND json_extract(a.itemLibrary,'\$[0].iconPath')='$project/designer/images/label-icon.png')
             OR (m.name='org.kde.kirigamiaddons.formcard' AND e.name='FormCard'
                 AND json_extract(a.itemLibrary,'\$[0].name')='Native Form Card'
                 AND json_extract(a.itemLibrary,'\$[0].import')='org.kde.kirigamiaddons.formcard'
                 AND json_extract(a.itemLibrary,'\$[0].iconPath')='$project/designer/images/frame-icon.png')
             OR (m.name='org.kde.kirigamiaddons.formcard' AND e.name='FormSwitchDelegate'
                 AND json_extract(a.itemLibrary,'\$[0].name')='Native Form Switch'
                 AND json_extract(a.itemLibrary,'\$[0].import')='org.kde.kirigamiaddons.formcard'
                 AND json_extract(a.itemLibrary,'\$[0].properties[0][0]')='text'
                 AND json_extract(a.itemLibrary,'\$[0].properties[0][1]')='binding'
                 AND json_extract(a.itemLibrary,'\$[0].properties[0][2]')='qsTr(\"Native switch\")'
                 AND json_extract(a.itemLibrary,'\$[0].iconPath')='$project/designer/images/switch-icon.png'));")
    if [ "$valid" -ne 3 ]; then
        echo "Unexpected annotation fields; evidence: $run" >&2
        exit 1
    fi
    for icon in label-icon.png frame-icon.png switch-icon.png; do
        if [ ! -r "$project/designer/images/$icon" ]; then
            echo "Missing diagnostic icon: $icon" >&2
            exit 1
        fi
    done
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
