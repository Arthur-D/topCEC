# SPDX-License-Identifier: GPL-3.0-or-later
# Sourced by standby/launch.sh after mode selection. Build artifacts always
# remain temporary; only the interactive workbench opts into persisted state.
state=$(mktemp -d /tmp/topcec-standby-design.XXXXXX)
profile_state=$state
if [ "$mode" = designer ] && [ "${TOPCEC_RESTRICTED_SANDBOX:-}" = 1 ] \
    && [ -n "${TOPCEC_DESIGNER_PROFILE:-}" ]; then
    case "$TOPCEC_DESIGNER_PROFILE" in
        /*) profile_state=$TOPCEC_DESIGNER_PROFILE ;;
        *) echo "Designer profile path must be absolute" >&2; exit 1 ;;
    esac
fi
(umask 077; mkdir -p "$profile_state/home" "$profile_state/data" \
    "$profile_state/config" "$profile_state/cache" "$profile_state/state")
export HOME="$profile_state/home" XDG_DATA_HOME="$profile_state/data"
export XDG_CONFIG_HOME="$profile_state/config" XDG_CACHE_HOME="$profile_state/cache"
export XDG_STATE_HOME="$profile_state/state"
export GSETTINGS_BACKEND=memory
