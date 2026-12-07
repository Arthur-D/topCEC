#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

SOURCE_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
# shellcheck source=packaging/flatpak-paths.sh
source "$SOURCE_DIR/packaging/flatpak-paths.sh"
topcec_prepare_flatpak_paths "$SOURCE_DIR"

case "${1:-}" in
    --print-repo)
        (( $# == 1 )) || {
            printf 'Usage: %s [--print-repo]\n' "$0" >&2
            exit 2
        }
        printf '%s\n' "$TOPCEC_FLATPAK_REPO_DIR"
        exit
        ;;
    '')
        ;;
    *)
        printf 'Usage: %s [--print-repo]\n' "$0" >&2
        exit 2
        ;;
esac

manifest="$SOURCE_DIR/net.local.topcec.yml"
if command -v flatpak-builder >/dev/null; then
    flatpak-builder \
        --user \
        --install-deps-from=flathub \
        --force-clean \
        --state-dir="$TOPCEC_FLATPAK_STATE_DIR" \
        --repo="$TOPCEC_FLATPAK_REPO_DIR" \
        "$TOPCEC_FLATPAK_BUILD_PATH" \
        "$manifest"
elif flatpak info org.flatpak.Builder >/dev/null 2>&1; then
    (
        cd -- "$TOPCEC_FLATPAK_ROOT_DIR"
        flatpak run \
            --nofilesystem=host \
            --filesystem="$SOURCE_DIR" \
            --filesystem="$TOPCEC_FLATPAK_ROOT_DIR" \
            --command=flathub-build \
            org.flatpak.Builder \
            "$manifest"
    )
else
    printf 'Install flatpak-builder or the org.flatpak.Builder Flatpak first.\n' >&2
    exit 1
fi

printf 'Flatpak repository: %s\n' "$TOPCEC_FLATPAK_REPO_DIR"
