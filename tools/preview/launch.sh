#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd -P)
base="${HOME:?HOME must be set}/.cache/topcec-preview"
for path in "$base" "$base/screenshots" "$base/runs"; do
    resolved=$(realpath -m -- "$path")
    case "$resolved/" in
        "$root/"*) echo "Preview data must be outside the checkout: $resolved" >&2; exit 1 ;;
    esac
done
mkdir -p "$base/screenshots" "$base/runs"
base=$(CDPATH= cd -- "$base" && pwd -P)
screenshots=$(CDPATH= cd -- "$base/screenshots" && pwd -P)
runs=$(CDPATH= cd -- "$base/runs" && pwd -P)
for path in "$base" "$screenshots" "$runs"; do
    case "$path/" in
        "$root/"*) echo "Preview data must be outside the checkout: $path" >&2; exit 1 ;;
    esac
done
run_dir=$(mktemp -d "$runs/preview.XXXXXXXX")
cleanup() {
    rm -rf -- "$run_dir"
}
trap cleanup EXIT HUP INT TERM
mkdir -p "$run_dir/home" "$run_dir/config" "$run_dir/data" "$run_dir/cache" "$run_dir/state"

run_flatpak() {
    if [ -f /.flatpak-info ]; then
        flatpak-spawn --host flatpak "$@"
    else
        flatpak "$@"
    fi
}
mode=headless
theme=system
theme_next=false
for arg in "$@"; do
    [ "$arg" != "--interactive" ] || mode=interactive
    if [ "$theme_next" = true ]; then
        theme=$arg
        theme_next=false
    else
        case "$arg" in
            --theme) theme_next=true ;;
            --theme=*) theme=${arg#--theme=} ;;
        esac
    fi
done
host_config=/etc/xdg
if [ "$theme" = system ]; then
    host_config="$HOME/.config"
    set -- --filesystem=xdg-config/kdeglobals:ro --talk-name=org.freedesktop.portal.Desktop "$@"
else
    set -- --nofilesystem=xdg-config/kdeglobals --no-talk-name=org.freedesktop.portal.Desktop "$@"
fi
theme_permission1=$1; theme_permission2=$2; shift 2
if [ "$mode" = interactive ]; then
    set -- --share=ipc --socket=wayland --socket=fallback-x11 -- "$@"
else
    set -- --nosocket=wayland --nosocket=x11 --nosocket=fallback-x11 -- "$@"
fi
socket1=$1; socket2=$2; socket3=$3; shift 4
run_flatpak run --sandbox "$socket1" "$socket2" "$socket3" \
    --nosocket=session-bus --nosocket=system-bus \
    --session-bus --no-a11y-bus --no-documents-portal --nodevice=all \
    --no-talk-name=net.local.CecActivity --system-no-talk-name=net.local.CecActivity \
    "$theme_permission1" "$theme_permission2" \
    --filesystem="$root/cec-tv:ro" --filesystem="$root/tools/preview:ro" --filesystem="$root/tests:ro" \
    --filesystem="$run_dir" --filesystem="$screenshots" \
    --command=sh net.local.topcec \
    -c '
        run=$1; root=$2; screenshots=$3; host_config=$4; mode=$5; shift 5
        export HOME="$run/home" XDG_CONFIG_HOME="$run/config" XDG_DATA_HOME="$run/data"
        export XDG_CACHE_HOME="$run/cache" XDG_STATE_HOME="$run/state" PYTHONUSERBASE="$run/data/python"
        export XDG_CONFIG_DIRS="$host_config:/etc/xdg"
        export PYTHONDONTWRITEBYTECODE=1 QT_QUICK_CONTROLS_STYLE=org.kde.desktop
        if [ "$mode" = headless ]; then
            export QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software QT_QPA_PLATFORMTHEME=kde
            unset DISPLAY WAYLAND_DISPLAY
        fi
        exec /usr/bin/python3 "$root/tools/preview/preview.py" --run-dir "$run" --root "$root" --screenshots "$screenshots" "$@"
    ' sh "$run_dir" "$root" "$screenshots" "$host_config" "$mode" "$@"
