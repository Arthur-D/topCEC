#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
set -eu

base=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
if [ "$#" -ne 0 ]; then
    echo "Usage: sh $0" >&2
    exit 2
fi
case "$base" in
    *[!a-zA-Z0-9_./-]*)
        echo "Checkout path contains unsupported desktop-entry characters: $base" >&2
        exit 1 ;;
esac
case "$base/" in
    */copilot-worktrees/*)
        echo "Install from a stable checkout, not a temporary Copilot worktree." >&2
        exit 1 ;;
esac
root=$(CDPATH= cd -- "$base/../.." && pwd -P)
icon="$root/cec-tv/net.local.topcec.svg"
if [ ! -f "$icon" ] || [ ! -r "$icon" ]; then
    echo "topCEC application icon is missing or unreadable: $icon" >&2
    exit 1
fi
applications=${XDG_DATA_HOME:-"$HOME/.local/share"}/applications
entry="$applications/topcec-design-studio.desktop"
if [ -e "$entry" ] || [ -L "$entry" ]; then
    if [ -L "$entry" ] || ! grep -Fx 'X-topCEC-Managed=true' "$entry" >/dev/null; then
        echo "Refusing to overwrite an unrecognized desktop entry: $entry" >&2
        exit 1
    fi
fi
mkdir -p "$applications"
tmp=$(mktemp "$applications/.topcec-design-studio.XXXXXXXX.desktop")
trap 'rm -f -- "$tmp"' EXIT HUP INT TERM
cat > "$tmp" <<EOF
[Desktop Entry]
Type=Application
Name=topCEC Design Studio
Comment=Edit native topCEC design prototypes
Exec=/bin/sh $base/launch-workbench.sh --palette
Icon=$icon
Terminal=false
Categories=Development;IDE;
X-topCEC-Managed=true
EOF
desktop-file-validate "$tmp"
mv -f -- "$tmp" "$entry"
echo "Installed $entry"
