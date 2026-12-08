# Agent instructions

When running inside Qt Creator's Flatpak environment, the standard shell
execution tool may fail because bubblewrap cannot create a nested namespace.
If this occurs, use Qt Creator's MCP `process_run` tool as the fallback for
command execution. Use `flatpak-spawn --host` when host execution is required.
Do not repeatedly retry a known namespace failure or attempt to weaken
sandboxing, change kernel settings, or grant additional persistent permissions
to work around it.
Preserve all preview and test isolation requirements regardless of the
execution mechanism.

For UI changes, use the developer-only visual preview described in
[`tools/preview/README.md`](tools/preview/README.md). Run
`sh tools/preview/launch.sh --capture --theme <light|dark> --section <section> --scenario <scenario>`,
open the printed PNG with an image-reading tool, and visually inspect the
affected sections and states, including below the fold with `--scroll 1`.
For theme-sensitive changes, capture all five sections in **both explicit
themes**, including relevant error, inhibitor, disabled and keyboard-focus
states (`--focus considerInputDevices` in Standby). Require successful
`Verified theme` output and inspect the matching JSON role evidence before
accepting a PNG; `--theme system` is not proof of either explicit scheme.
Never switch the host desktop theme or write production application settings.
Use semantic Kirigami roles for accessibility fixes, not preview-only colors.
Capture and test headlessly by default; use `--interactive` only when explicitly
requested by the user. Set `--scale` explicitly for DPI-sensitive validation:
headless rendering does not detect desktop scaling. Headless previews support
layout, typography, responsiveness, accessibility and interaction checks, but
navigation selection colors, card shadows and other platform-dependent effects
may differ from the desktop. Report differences when they materially affect
visual conclusions; do not change production styling to compensate for them.
Restart the preview after edits and repeat; do not substitute source inspection
for visual verification. Use
`--self-test --theme light`, `--self-test --theme dark` and
`--self-test --theme system` when changing the preview backend or isolation. Never run the
production backend or service to obtain preview screenshots.

When completing an implementation task, report the current Git branch, whether
changes are committed (and the commit hash if applicable), whether they are
pushed upstream, the pull request URL and merge status if applicable, and
whether the working tree is clean. Verify merges against the upstream
repository before describing changes as merged.
