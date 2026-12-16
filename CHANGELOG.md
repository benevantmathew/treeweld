# 0.2.0 — 17 December 2026

- The folder view now hides Git-ignored files by default using each checkout’s Git rules. Uncheck “Hide Git-ignored files” to show them again.
- A file stays visible if a copy on either side is not ignored or if it has unsaved edits.

# 0.1.0 — 17 December 2026

- Added CLI flags for author, email, and release date.

- Support local tracking branches from remote refs, both at worktree creation and through Attach Branch for a detached comparison.

- Added an explicit Check out branch option when creating a worktree, with detached HEAD still the default.

- Show branch and commit details above folder diffs and add confirmed selective or bulk removal of clean linked worktrees.

- Added `treeweld --worktree REPO` to open an existing checkout or start branch and destination selection directly.

- Added selection of existing Git worktrees and confirmed creation of detached worktrees for folder comparison.

- Added session-only Ctrl++ / Ctrl+- zoom and Ctrl+0 reset for the file list and diff panes, Foot terminal font defaults, and configurable font family and size.

- Added recursive folder comparison and Zenity folder selection. The full-window file list marks unsaved buffers with `*` and preserves edits when navigating back. Ctrl+Alt+S saves all changed buffers.

- Made Ctrl+S save the active pane and added explicit per-pane undo/redo shortcuts.
- Added a live Dark/Light Mode switch and a persistent `ui.theme` preference.

- Added the `treeweld FILEA FILEB` launcher and a two-pane, editable diff window with linked vertical scrolling.
- Added numbered chunks, inline change highlighting, and controls to copy or remove chunks on either side.
- Added per-pane undo and explicit saves, with a warning for unsaved changes and protection against overwriting external edits.
