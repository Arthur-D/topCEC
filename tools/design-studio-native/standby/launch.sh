#!/bin/sh
set -eu

base=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
native=$(CDPATH= cd -- "$base/.." && pwd -P)
if [ "${1:-}" != "--inside-flatpak" ]; then
    controls_style=${QT_QUICK_CONTROLS_STYLE:-org.kde.desktop}
    fallback_style=${QT_QUICK_CONTROLS_FALLBACK_STYLE:-Basic}
    if [ -f /.flatpak-info ]; then
        exec flatpak-spawn --host flatpak run \
            --env="QT_QUICK_CONTROLS_STYLE=$controls_style" \
            --env="QT_QUICK_CONTROLS_FALLBACK_STYLE=$fallback_style" \
            --command=sh io.qt.qtdesignstudio \
            "$base/launch.sh" --inside-flatpak "$@"
    fi
    exec flatpak run \
        --env="QT_QUICK_CONTROLS_STYLE=$controls_style" \
        --env="QT_QUICK_CONTROLS_FALLBACK_STYLE=$fallback_style" \
        --command=sh io.qt.qtdesignstudio \
        "$base/launch.sh" --inside-flatpak "$@"
fi
shift
: "${QT_QUICK_CONTROLS_STYLE:=org.kde.desktop}"
: "${QT_QUICK_CONTROLS_FALLBACK_STYLE:=Basic}"
export QT_QUICK_CONTROLS_STYLE QT_QUICK_CONTROLS_FALLBACK_STYLE
mode=designer
palette=false
kde_platform=false
widget_app=false
for arg in "$@"; do
    case "$arg" in
        --palette) palette=true ;;
        --kde-platform) kde_platform=true ;;
        --widget-app) widget_app=true ;;
        --runtime) mode=runtime ;;
        --self-test) mode=self-test ;;
        *) echo "Usage: sh $0 [--palette] [--kde-platform] [--widget-app] [--runtime|--self-test]" >&2; exit 2 ;;
    esac
done
if [ "$mode" = runtime ] && [ "$palette" = true ]; then
    echo "--palette applies only to Designer" >&2
    exit 2
fi
if [ "$mode" = runtime ] && [ "$widget_app" = true ]; then
    echo "--widget-app applies only to Designer" >&2
    exit 2
fi

state=$(mktemp -d /tmp/topcec-standby-design.XXXXXX)
mkdir -p "$state/home" "$state/data" "$state/config" "$state/cache" "$state/state"
export HOME="$state/home" XDG_DATA_HOME="$state/data"
export XDG_CONFIG_HOME="$state/config" XDG_CACHE_HOME="$state/cache"
export XDG_STATE_HOME="$state/state"
export GSETTINGS_BACKEND=memory
if [ "$kde_platform" = true ]; then
    plugin_root=$(qtpaths6 --query QT_INSTALL_PLUGINS)
    if [ ! -r "$plugin_root/platformthemes/KDEPlasmaPlatformTheme6.so" ]; then
        echo "KDE platform theme plugin is unavailable in $plugin_root/platformthemes" >&2
        exit 1
    fi
    export QT_QPA_PLATFORMTHEME=kde
fi
if [ "$widget_app" = true ]; then
    export QMLDESIGNER_FORCE_QAPPLICATION=true
fi
qml_root=$(qtpaths6 --query QT_INSTALL_QML)
if [ "$QT_QUICK_CONTROLS_STYLE" = org.kde.desktop ] \
    && [ ! -r "$qml_root/org/kde/desktop/qmldir" ]; then
    echo "KDE Controls style not found at $qml_root/org/kde/desktop; install a compatible runtime or select another QT_QUICK_CONTROLS_STYLE." >&2
    exit 1
fi
for module in kirigami kirigamiaddons/formcard; do
    if [ ! -r "$qml_root/org/kde/$module/qmldir" ]; then
        echo "Required QML module is missing: $qml_root/org/kde/$module/qmldir" >&2
        exit 1
    fi
done

project="$base/project"
preview="$base/runtime/Preview.qml"
runtime_probe="$base/runtime/RuntimeProbe.qml"
if [ "$mode" = self-test ]; then
    project="$state/project"
    mkdir -p "$project" "$state/runtime"
    cp "$base/project/"*.qml "$base/project/"*.js "$base/project/standby.qmlproject" "$project/"
    cp "$preview" "$runtime_probe" "$state/runtime/"
    preview="$state/runtime/Preview.qml"
    runtime_probe="$state/runtime/RuntimeProbe.qml"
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
    target="$qml_root/org/kde/$module"
    if [ -e "$link" ] || [ -L "$link" ]; then
        if [ ! -L "$link" ]; then
            echo "Refusing to replace non-symlink overlay path: $link" >&2
            exit 1
        fi
        previous=$(readlink "$link")
        if [ "$previous" != "$target" ] \
            && { [ -z "$old_root" ] || [ "$previous" != "$old_root/org/kde/$module" ]; }; then
            echo "Refusing to replace unrecognized overlay link: $link -> $previous" >&2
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

preload=
if [ "$palette" = true ]; then
    core=/app/lib/qtcreator/libQmlDesignerCore.so.4.8.2
    qt_core="$(qtpaths6 --query QT_INSTALL_LIBS)/libQt6Core.so.6"
    if ! grep -Fx 'app-commit=13a15c60641b30d778fb5a8c15695b61cab71a52c70fe5ad0b73c5fde5a8e349' /.flatpak-info >/dev/null \
        || ! grep -Fx 'runtime-commit=58a3c36a9e2cbd3fb3507d88d9195b3dcb8e8cde7bce86a0a0a5700a28a0ea18' /.flatpak-info >/dev/null \
        || [ ! -r "$core" ] || [ "$(sha256sum "$core" | cut -d ' ' -f 1)" != 143cd4e8f3ad6be721f7c877d02610ca955936d74b79d117711598ce215efcf0 ] \
        || [ ! -r "$qt_core" ] || [ "$(sha256sum "$qt_core" | cut -d ' ' -f 1)" != 2662d8eb7c340dfdc48df15338681b2ad00cb55d13d8f7b881df3e748ec4018f ] \
        || [ "$(qtpaths6 --query QT_VERSION)" != 6.10.3 ]; then
        echo "Unsupported Designer/Qt build for experimental palette hook" >&2
        exit 1
    fi
    mkdir -p "$state/designer/templates"
    cp "$native/diagnostics/native.metainfo" "$state/designer/native.metainfo"
    for template in "$native/diagnostics/templates/"*.qml; do
        sed -e 's/^import org\.kde\.kirigami as Kirigami$/import org.kde.kirigami/' \
            -e 's/^import org\.kde\.kirigamiaddons\.formcard as FormCard$/import org.kde.kirigamiaddons.formcard/' \
            -e 's/Kirigami\.//g' -e 's/FormCard\.//g' \
            "$template" > "$state/designer/templates/$(basename "$template")"
    done
    ln -s /app/share/qtcreator/qmldesigner/itemLibrary/images "$state/designer/images"
    g++ -std=c++17 -shared -fPIC "$native/diagnostics/palette-observer.cpp" \
        $(pkg-config --cflags --libs Qt6Core) -ldl -o "$state/palette-observer.so"
    export PALETTE_DIAGNOSTIC_ROOT="$state/designer"
    preload="$state/palette-observer.so"
fi

printf 'Project: %s/standby.qmlproject\nDesigner state: %s\n' "$project" "$state"
printf 'Requested Controls style: %s (fallback: %s)\n' \
    "$QT_QUICK_CONTROLS_STYLE" "$QT_QUICK_CONTROLS_FALLBACK_STYLE"
printf 'Requested Qt platform theme: %s\n' "${QT_QPA_PLATFORMTHEME:-automatic}"
if [ "$widget_app" = true ]; then
    echo "Experimental Puppet QApplication requested."
fi
if [ "$mode" = runtime ]; then
    exec qml -I "$project" "$preview"
fi
if [ "$mode" = designer ]; then
    if [ "$palette" = true ]; then
        echo "Experimental private-ABI palette hook enabled for this process only."
    fi
    exec env LD_PRELOAD="$preload" /app/bin/qtdesignstudio -settingspath "$state/config" \
        "$project/standby.qmlproject" "$project/Standby.ui.qml"
fi

export QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software
export DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent QDS_STORE_PROJECTSTORAGE_IN_PROJECT=1
for file in "$project/"*.ui.qml "$preview" "$runtime_probe"; do
    qmllint --ignore-settings -W 0 -I "$project" "$file"
done
if [ "$palette" = true ]; then
    for template in "$state/designer/templates/"*.qml; do
        qmllint --ignore-settings -W 0 -I "$project" "$template"
    done
fi
status=0
timeout -k 3s 15s qml -I "$project" "$runtime_probe" > "$state/runtime.log" 2>&1 || status=$?
if [ "$status" -ne 0 ] || ! grep -F 'Design runtime pages are responsive' "$state/runtime.log" >/dev/null; then
    cat "$state/runtime.log" >&2
    echo "Runtime readiness probe failed: $status; state: $state" >&2
    exit 1
fi
if grep -E '(^| )([Ee]rror|[Ww]arning|TypeError|ReferenceError|failed to load)|polish\(\) loop|Binding loop' "$state/runtime.log" >/dev/null; then
    cat "$state/runtime.log" >&2
    echo "Runtime reported errors or warnings; state: $state" >&2
    exit 1
fi
status=0
if [ "${TOPCEC_RESTRICTED_SANDBOX:-}" = 1 ]; then
    if ! grep -Fx 'sandbox=true' /.flatpak-info >/dev/null || [ -e /var/data ]; then
        echo "Restricted self-test requires an isolated Flatpak sandbox without app data" >&2
        exit 1
    fi
    timeout -k 3s 30s env QML_IMPORT_TRACE=1 QT_DEBUG_PLUGINS=1 LD_PRELOAD="$preload" \
        /app/bin/qtdesignstudio -settingspath "$state/config" \
        "$project/standby.qmlproject" "$project/Standby.ui.qml" > "$state/designer.log" 2>&1 || status=$?
else
    timeout -k 3s 30s strace -f -qq -e trace=openat -s 512 -o "$state/trace" \
        env QML_IMPORT_TRACE=1 QT_DEBUG_PLUGINS=1 LD_PRELOAD="$preload" /app/bin/qtdesignstudio -settingspath "$state/config" \
        "$project/standby.qmlproject" "$project/Standby.ui.qml" > "$state/designer.log" 2>&1 || status=$?
fi
if [ "$status" -ne 124 ]; then
    cat "$state/designer.log" >&2
    echo "Designer did not remain open: $status; state: $state" >&2
    exit 1
fi
for path in "$state/data/QtProject/QtDesignStudio/source_path_v1.db" \
    "$state/cache/QtProject/QtDesignStudio/previewcache.db" \
    "$state/config/QtProject/QtDesignStudio.db"; do
    if [ "${TOPCEC_RESTRICTED_SANDBOX:-}" = 1 ]; then
        [ -f "$path" ] && continue
    elif grep -F "$path" "$state/trace" >/dev/null; then
        continue
    fi
    echo "Could not verify isolated Designer path: $path" >&2
    exit 1
done
if { [ "${TOPCEC_RESTRICTED_SANDBOX:-}" != 1 ] \
    && grep -E 'openat\(.*\.var/app/io\.qt\.qtdesignstudio/(data|config|cache|\.local/state)/' "$state/trace" >/dev/null; } \
    || grep -F 'Skipping node with unknown type' "$state/designer.log" >/dev/null; then
    cat "$state/designer.log" >&2
    echo "Designer isolation or type resolution failed; state: $state" >&2
    exit 1
fi
if [ "$QT_QUICK_CONTROLS_STYLE" = org.kde.desktop ]; then
    for type in CheckBox Button ComboBox; do
        if ! grep -E "Debug: resolveType: .*Standby\\.ui\\.qml \"Controls\\.$type\".*org/kde/desktop/$type\\.qml" "$state/designer.log" >/dev/null; then
            echo "Could not verify Puppet KDE style resolution for $type; state: $state" >&2
            exit 1
        fi
    done
    echo "Verified Puppet KDE Controls type resolution"
fi
if [ "$kde_platform" = true ]; then
    if ! grep -E 'Debug:.*KDEPlasmaPlatformTheme6\.so" loaded library' "$state/designer.log" >/dev/null; then
        echo "Could not verify Puppet KDE platform plugin loading; state: $state" >&2
        exit 1
    fi
    echo "Verified Puppet KDE platform plugin loading"
fi
if [ "$palette" = true ]; then
    if [ "${TOPCEC_RESTRICTED_SANDBOX:-}" != 1 ] && ! grep -F "$state/designer/native.metainfo" "$state/trace" >/dev/null; then
        echo "Designer did not open experimental palette metadata; state: $state" >&2
        exit 1
    fi
    count=$(sqlite3 -readonly "$project/projectstorage.db" \
        "ATTACH DATABASE 'file:$state/data/QtProject/QtDesignStudio/modules.db?mode=ro' AS mods;
         SELECT count(DISTINCT e.typeId) FROM exportedTypeNames e
         JOIN mods.modules m ON m.moduleId=e.moduleId JOIN typeAnnotations a ON a.typeId=e.typeId
         WHERE ((m.name='org.kde.kirigami.controls' AND e.name='Heading')
             OR (m.name='org.kde.kirigami.primitives' AND e.name='Icon')
             OR (m.name='org.kde.kirigamiaddons.formcard' AND e.name IN ('FormCard','FormButtonDelegate')))
           AND a.itemLibrary IS NOT NULL AND a.itemLibrary != '';")
    if [ "$count" -ne 4 ]; then
        echo "Expected four Standby palette annotations, found $count; state: $state" >&2
        exit 1
    fi
fi
echo "Verified lint, runtime startup and isolated Designer indexing; state: $state"
