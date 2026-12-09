#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

skip() {
    printf 'Skipping Qt Design Studio workbench update: %s\n' "$1" >&2
    return 0
}

if (( $# != 1 )); then
    printf 'Usage: %s <updated-topCEC-checkout>\n' "$0" >&2
    exit 2
fi

source_dir="$(cd -- "$1" && pwd -P)"
entry="${XDG_DATA_HOME:-$HOME/.local/share}/applications/topcec-design-studio.desktop"
if [[ ! -e "$entry" && ! -L "$entry" ]]; then
    printf 'No optional Qt Design Studio workbench is installed; nothing to update.\n'
    exit 0
fi
if [[ ! -f "$entry" || -L "$entry" ]] \
    || ! grep -Fxq 'X-topCEC-Managed=true' "$entry"; then
    skip "the user desktop entry is not a recognized managed entry ($entry). Reinstall it from the permanent design checkout."
    exit 0
fi

mapfile -t exec_lines < <(grep '^Exec=' "$entry" || true)
if (( ${#exec_lines[@]} != 1 )) \
    || [[ "${exec_lines[0]}" != 'Exec=/bin/sh '* ]]; then
    skip "the managed desktop entry has an unexpected Exec command. Reinstall it from the permanent design checkout."
    exit 0
fi
launcher="${exec_lines[0]#Exec=/bin/sh }"
if [[ "$launcher" != *' --palette' ]]; then
    skip "the managed desktop entry does not reference the expected workbench launcher. Reinstall it."
    exit 0
fi
launcher="${launcher% --palette}"
if [[ ! "$launcher" =~ ^/[A-Za-z0-9._/-]+/tools/design-studio-native/launch-workbench\.sh$ ]] \
    || [[ ! -f "$launcher" ]]; then
    skip "the workbench launcher path in $entry is invalid or missing. Reinstall the desktop entry from the permanent design checkout."
    exit 0
fi

design_dir="$(cd -- "$(dirname -- "$launcher")/../.." && pwd -P)"
if [[ "$design_dir/" == "$source_dir/"* ]] \
    || [[ "$design_dir/" == */copilot-worktrees/* ]]; then
    skip "the desktop entry points inside the main or a temporary Copilot checkout. Reinstall it from the permanent design worktree."
    exit 0
fi

if ! command -v git >/dev/null 2>&1 || ! command -v flatpak >/dev/null 2>&1; then
    skip "git or flatpak is unavailable; install the required host tools and rerun the updater."
    exit 0
fi
source_root="$(git -C "$source_dir" rev-parse --show-toplevel 2>/dev/null)" \
    || { skip "the updated topCEC checkout is not a Git worktree."; exit 0; }
design_root="$(git -C "$design_dir" rev-parse --show-toplevel 2>/dev/null)" \
    || { skip "the installed design checkout is not a Git worktree. Check the launcher path and reinstall it if needed."; exit 0; }
source_root="$(cd -- "$source_root" && pwd -P)"
design_root="$(cd -- "$design_root" && pwd -P)"
if [[ "$design_root" != "$design_dir" ]]; then
    skip "the desktop entry resolves outside its Git worktree ($design_dir). Repair the checkout before updating."
    exit 0
fi
source_common="$(git -C "$source_root" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" \
    || { skip "could not identify the main checkout's shared Git directory."; exit 0; }
design_common="$(git -C "$design_root" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" \
    || { skip "could not identify the design worktree's shared Git directory."; exit 0; }
if [[ "$(realpath -- "$source_common")" != "$(realpath -- "$design_common")" ]]; then
    skip "the design checkout is not a worktree of the updated topCEC repository. Recreate it as a linked worktree, then reinstall its desktop entry."
    exit 0
fi

if ! running_apps="$(flatpak ps --columns=application 2>/dev/null)"; then
    skip "could not determine whether Qt Design Studio is running. Close it and retry."
    exit 0
fi
if grep -Fxq 'io.qt.qtdesignstudio' <<< "$running_apps"; then
    skip "Qt Design Studio is running. Close it and run packaging/update-user.sh again."
    exit 0
fi

if ! status="$(git -C "$design_root" status --porcelain --untracked-files=all 2>/dev/null)"; then
    skip "could not inspect the design worktree. Check it manually before updating."
    exit 0
fi
while IFS= read -r line; do
    [[ -z "$line" ]] && continue
    if [[ "${line:0:2}" != '??' ]]; then
        skip "tracked design edits are present in $design_root. Commit or manually preserve them, close Designer, then rerun the updater."
        exit 0
    fi
done <<< "$status"

target="$(git -C "$source_root" rev-parse --verify HEAD 2>/dev/null)" \
    || { skip "could not resolve the successfully updated topCEC revision."; exit 0; }
if [[ ! "$target" =~ ^[0-9a-fA-F]{40,64}$ ]]; then
    skip "the updated topCEC revision is not a valid Git object ID."
    exit 0
fi
current="$(git -C "$design_root" rev-parse --verify HEAD 2>/dev/null)" \
    || { skip "could not resolve the design worktree revision."; exit 0; }
if [[ "$current" == "$target" ]]; then
    printf 'Qt Design Studio workbench is already at topCEC revision %s.\n' "${target:0:12}"
    exit 0
fi

if ! running_apps="$(flatpak ps --columns=application 2>/dev/null)"; then
    skip "could not confirm Qt Design Studio is closed. Close it and retry."
    exit 0
fi
if grep -Fxq 'io.qt.qtdesignstudio' <<< "$running_apps"; then
    skip "Qt Design Studio started during the update check. Close it and run packaging/update-user.sh again."
    exit 0
fi

printf 'Updating the Qt Design Studio workbench to topCEC revision %s...\n' "${target:0:12}"
if ! git -C "$design_root" merge --ff-only --no-edit --no-overwrite-ignore "$target"; then
    printf 'The topCEC update succeeded, but the design worktree was not advanced. No local files were reset or discarded. Resolve any divergent commits or untracked-file conflicts in %s, close Designer, then rerun packaging/update-user.sh.\n' "$design_root" >&2
    exit 1
fi
printf 'Updated Qt Design Studio workbench to topCEC revision %s.\n' "${target:0:12}"
