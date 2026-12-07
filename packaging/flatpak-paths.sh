#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later

topcec_prepare_flatpak_paths() {
    local source_dir
    source_dir="$(cd -- "$1" && pwd -P)"

    local configured_base
    if [[ -n "${TOPCEC_FLATPAK_BUILD_DIR:-}" ]]; then
        configured_base="$TOPCEC_FLATPAK_BUILD_DIR"
        if [[ "$configured_base" != /* ]]; then
            printf 'TOPCEC_FLATPAK_BUILD_DIR must be an absolute path.\n' >&2
            return 2
        fi
    else
        local cache_home="${XDG_CACHE_HOME:-$HOME/.cache}"
        if [[ "$cache_home" != /* ]]; then
            printf 'XDG_CACHE_HOME must be an absolute path when set.\n' >&2
            return 2
        fi
        configured_base="$cache_home/topcec/flatpak"
    fi

    if ! command -v sha256sum >/dev/null; then
        printf 'sha256sum is required to isolate Flatpak build paths.\n' >&2
        return 1
    fi
    local checkout_hash ignored
    read -r checkout_hash ignored < <(printf '%s' "$source_dir" | sha256sum)

    mkdir -p -- "$configured_base"
    local base_dir
    base_dir="$(cd -- "$configured_base" && pwd -P)"
    TOPCEC_FLATPAK_BASE_DIR="$base_dir"
    TOPCEC_FLATPAK_ROOT_DIR="$base_dir/$checkout_hash"

    if [[ -L "$TOPCEC_FLATPAK_ROOT_DIR" ]]; then
        printf 'Refusing symlinked Flatpak build root: %s\n' \
            "$TOPCEC_FLATPAK_ROOT_DIR" >&2
        return 2
    fi
    mkdir -p -- "$TOPCEC_FLATPAK_ROOT_DIR"
    TOPCEC_FLATPAK_ROOT_DIR="$(cd -- "$TOPCEC_FLATPAK_ROOT_DIR" && pwd -P)"

    if [[ "$TOPCEC_FLATPAK_ROOT_DIR" == "$source_dir" ||
          "$TOPCEC_FLATPAK_ROOT_DIR/" == "$source_dir/"* ||
          "$source_dir/" == "$TOPCEC_FLATPAK_ROOT_DIR/"* ]]; then
        printf 'Flatpak build artifacts must be outside the source checkout: %s\n' \
            "$TOPCEC_FLATPAK_ROOT_DIR" >&2
        return 2
    fi

    TOPCEC_FLATPAK_STATE_DIR="$TOPCEC_FLATPAK_ROOT_DIR/.flatpak-builder"
    TOPCEC_FLATPAK_BUILD_PATH="$TOPCEC_FLATPAK_ROOT_DIR/builddir"
    TOPCEC_FLATPAK_REPO_DIR="$TOPCEC_FLATPAK_ROOT_DIR/repo"

    local path
    for path in "$TOPCEC_FLATPAK_STATE_DIR" \
            "$TOPCEC_FLATPAK_BUILD_PATH" \
            "$TOPCEC_FLATPAK_REPO_DIR"; do
        if [[ -L "$path" ]]; then
            printf 'Refusing symlinked Flatpak artifact path: %s\n' "$path" >&2
            return 2
        fi
    done
    mkdir -p -- "$TOPCEC_FLATPAK_STATE_DIR" \
        "$TOPCEC_FLATPAK_BUILD_PATH" \
        "$TOPCEC_FLATPAK_REPO_DIR"
}
