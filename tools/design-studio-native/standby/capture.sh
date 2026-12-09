#!/bin/sh
set -eu

base=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
if [ -f /.flatpak-info ] && [ "${1:-}" != "--host" ]; then
    exec flatpak-spawn --host sh "$base/capture.sh" --host "$@"
fi
if [ "${1:-}" = "--host" ]; then shift; fi
theme=${1:-}
scroll=${2:-}
section=${3:-standby}
case "$theme" in light|dark) ;; *) echo "Usage: sh $0 light|dark 0|1" >&2; exit 2 ;; esac
case "$scroll" in 0|1) ;; *) echo "Usage: sh $0 light|dark 0|1" >&2; exit 2 ;; esac
case "$section" in overview|display|standby|input|diagnostics) ;; *) echo "Invalid section: $section" >&2; exit 2 ;; esac
[ "$#" -ge 2 ] && [ "$#" -le 3 ] || { echo "Expected theme, scroll position and optional section" >&2; exit 2; }

root=$(CDPATH= cd -- "$base/../../.." && pwd -P)
screenshots="$HOME/.cache/topcec-preview/screenshots"
mkdir -p "$screenshots" "$HOME/.cache/topcec-preview/runs"
run=$(mktemp -d "$HOME/.cache/topcec-preview/runs/standby-prototype.XXXXXXXX")
trap 'rm -rf -- "$run"' EXIT HUP INT TERM
mkdir -p "$run/home" "$run/config" "$run/data" "$run/cache" "$run/state"
output="$screenshots/$section-prototype-1060x700-scroll$scroll-scale1-theme-$theme.png"

flatpak run --sandbox --nosocket=wayland --nosocket=x11 --nosocket=fallback-x11 \
    --nosocket=session-bus --nosocket=system-bus --session-bus --no-a11y-bus \
    --no-documents-portal --nodevice=all \
    --no-talk-name=net.local.CecActivity --system-no-talk-name=net.local.CecActivity \
    --nofilesystem=xdg-config/kdeglobals --no-talk-name=org.freedesktop.portal.Desktop \
    --filesystem="$base:ro" --filesystem="$root/tools/preview:ro" \
    --filesystem="$run" --filesystem="$screenshots" --command=sh net.local.topcec \
    -c '
        run=$1; root=$2; output=$3; theme=$4; scroll=$5; section=$6
        export HOME="$run/home" XDG_CONFIG_HOME="$run/config" XDG_DATA_HOME="$run/data"
        export XDG_CACHE_HOME="$run/cache" XDG_STATE_HOME="$run/state" PYTHONUSERBASE="$run/data/python"
        export XDG_CONFIG_DIRS=/etc/xdg PYTHONDONTWRITEBYTECODE=1
        export QT_QUICK_CONTROLS_STYLE=org.kde.desktop QT_QPA_PLATFORM=offscreen
        export QT_QUICK_BACKEND=software QT_QPA_PLATFORMTHEME=kde QT_SCALE_FACTOR=1
        unset DISPLAY WAYLAND_DISPLAY
        exec timeout -k 2 15 /usr/bin/python3 \
            "$root/tools/design-studio-native/standby/capture.py" "$root" "$run" "$output" "$theme" "$scroll" "$section"
    ' sh "$run" "$root" "$output" "$theme" "$scroll" "$section"
