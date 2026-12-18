#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
set -eu

base=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
if [ -f /.flatpak-info ] && [ "${1:-}" != "--host" ]; then
    exec flatpak-spawn --host sh "$base/launch-workbench.sh" --host "$@"
fi
if [ "${1:-}" = "--host" ]; then shift; fi

mode=interactive
for arg in "$@"; do
    case "$arg" in
        --palette) ;;
        --self-test) mode=headless ;;
        *) echo "Usage: sh $0 [--palette] [--self-test]" >&2; exit 2 ;;
    esac
done
if [ "$mode" = interactive ]; then
    set -- --share=ipc --socket=x11 -- "$@"
else
    set -- --nosocket=x11 --nosocket=fallback-x11 -- "$@"
fi
socket1=$1; socket2=$2; shift 3
# Only interactive launches receive a persistent, dedicated Designer profile.
# Keep the ordinary Qt Design Studio profile and all test state isolated.
profile=
if [ "$mode" = interactive ]; then
    profile="${XDG_DATA_HOME:-$HOME/.local/share}/topcec-design-studio-profile"
    (umask 077; mkdir -p "$profile")
    profile=$(CDPATH= cd -- "$profile" && pwd -P)
fi
exec flatpak run --sandbox --unshare=network "$socket1" "$socket2" \
    --nosocket=wayland --nosocket=session-bus --nosocket=system-bus \
    --session-bus --no-a11y-bus --no-documents-portal --nodevice=all \
    --no-talk-name=net.local.CecActivity --system-no-talk-name=net.local.CecActivity \
    --filesystem="$base" ${profile:+"--filesystem=$profile"} --command=sh io.qt.qtdesignstudio \
    -c '
        base=$1; mode=$2; profile=$3; shift 3
        info=/.flatpak-info
        if ! grep -Fx "sandbox=true" "$info" >/dev/null \
            || grep -Eq "^shared=.*network|^devices=|^sockets=.*(session-bus|system-bus)" "$info" \
            || [ -e /var/data ]; then
            echo "Designer sandbox isolation verification failed" >&2
            exit 1
        fi
        if [ "$mode" = headless ]; then
            unset DISPLAY WAYLAND_DISPLAY
        fi
        echo "Verified per-launch sandbox: no network, devices, direct bus sockets or ordinary app data."
        export TOPCEC_RESTRICTED_SANDBOX=1
        export TOPCEC_DESIGNER_PROFILE="$profile"
        exec sh "$base/standby/launch.sh" --inside-flatpak --widget-app "$@"
    ' sh "$base" "$mode" "$profile" "$@"
