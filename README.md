# Treeweld

A merge Tool

Version 0.2.0 · Released 17 December 2026

Treeweld compares two UTF-8 text files in a VS Code–style diff window, with editable panes, aligned lines, and inline red/green highlights. It uses Python 3.11+ and Tkinter; install your system's Tk support if your Python does not include it.

## Install and run

From PyPI:

```sh
uv tool install treeweld
```

On Arch Linux, install the `treeweld` AUR package. Git is needed for worktree
operations; Zenity is optional for native folder pickers.

From this checkout:

```sh
uv tool install --force .
treeweld filea fileb
treeweld --theme light filea fileb
```

For an uninstalled checkout, `python main.py filea fileb` also works.

```sh
treeweld --version
treeweld --author
treeweld --email
treeweld --release-date
```

`--date` is an alias for `--release-date`. The metadata flags exit without
opening the GUI.

## Compare folders

```sh
treeweld folder-a folder-b
treeweld --folders
```

Folder mode starts on a full-window list of changed relative filenames. Added
means right only; Deleted means left only. Click a filename to open its diff in
the same window, then use Back to Files to return. An asterisk marks unsaved
edits. Going back preserves both panes and their undo history. Ctrl+Alt+S saves
all edited files from either view; Ctrl+S still saves only the active pane.
Use **Discard** next to a pane’s Save button, or **Discard All** in the file
list, to restore the last saved text without writing or deleting any files.

`--folders` uses Zenity when available and Tk's directory picker otherwise.
The scan is recursive, compares on-disk contents, and skips `.git` and symlinks.
Enable **Hide Git-ignored files** to filter ignored files using each checkout’s
Git rules. Tracked counterparts and files with unsaved edits stay visible. The
filter is off by default and has no effect outside Git repositories.
Binary files can be listed but not edited. A missing side is a blank pane; saving it creates the file, not deleting
anything on the other side. Use Refresh to rescan the folders.

### Compare a Git worktree

Open a repository directly without a placeholder right-hand folder:

```sh
treeweld --worktree ~/scripts/dotfiles
# Equivalent shorthand:
treeweld --wt ~/scripts/dotfiles
```

Treeweld opens the comparison immediately if there is one other accessible
worktree, or asks which one to use if there are several. If there are none,
it opens branch selection and asks where to create a worktree.
Canceling leaves the right side unset so you can try again or close the window.

With Git installed and the left folder inside a checkout, the folder view offers:

- **Use Existing Worktree**: select a registered checkout by branch or detached
  HEAD and absolute path, or click **Browse…** and choose its root directory.
  Treeweld checks that the selected worktree belongs to the left repository.
- **Create Worktree…**: enter a branch, tag, or commit, choose an existing parent
  directory, then name a new child folder. Leave **Check out branch** unchecked
  for a detached checkout, or enable it to attach a local branch. Selecting a
  remote-tracking ref such as `origin/feature` can create a local `feature`
  branch that tracks it, without fetching. The local branch must not be checked
  out elsewhere. Treeweld confirms the mode, commit, and destination first.
- **Attach Branch…** appears for a detached right-hand checkout created in the
  current session from a known ref. It attaches at the same commit, creating a
  tracking branch if needed. If the source branch has moved, use **Create
  Worktree…** to compare its new tip instead.
  Choose a destination alongside the left checkout to avoid scanning it as part
  of the left folder.

The file list shows each side’s branch or detached HEAD and short commit ID.
For a detached checkout created in the current session, it also shows the source
ref. Use **Delete Selected…** to choose linked worktrees or **Delete All…** to
remove all other linked checkouts for the left repository and exit. Both require
confirmation. The primary and left checkouts are protected; branches are not
deleted. Locked worktrees and worktrees containing changes, untracked files, or
ignored files are not removed. If deletion fails, Treeweld stays open.

Save or undo pending edits before changing the right folder or deleting a
worktree. Treeweld does not force removals, fetch refs, or
remove worktrees automatically. The folder view still compares on-disk files,
not just tracked changes.

## Appearance

Dark mode is the default. Use the Light Mode / Dark Mode button in the lower
right to switch without closing your files. Treeweld remembers your choice in
`~/.config/treeweld/settings.json` (or `$XDG_CONFIG_HOME/treeweld/settings.json`),
under `ui.theme`. Pass `--theme dark` or `--theme light` to override it for one run.

Ctrl++ (or Ctrl+=) and Ctrl+- resize the changed-file list and both diff panes
for the current window and keep the zoom level when switching views. Ctrl+0
resets to the startup font size. These shortcuts never write to `settings.json`.
Treeweld uses the primary font and size from your Foot terminal config by default, falling back to Tk's fixed-width font at 11 pt. Set `ui.font_family`
and `ui.font_size` in Treeweld's `settings.json` to choose permanent defaults,
for example `"font_family": "JetBrainsMonoNL Nerd Font", "font_size": 16`.
Set either value to `null` to use the corresponding terminal default again.

## Edit and merge

- Type or paste directly into either pane. The diff refreshes as you edit. Vertical scrolling is linked; horizontal scrolling is independent.
- Click a numbered gutter label, or enter its number in the Chunk box and press Enter. Use Prev/Next or Alt+Up/Down to navigate.
- Copy to Left/Right replaces only the selected chunk in that destination; Alt+Left/Right does the same. Remove Left/Right deletes the chunk from that side only. Ctrl+Z undoes, and Ctrl+Y or Ctrl+Shift+Z redoes, separately in each pane. Copying a chunk focuses its destination so you can immediately undo it there.
- Nothing is written until you save. Use a pane's Save button, Ctrl+S for the focused pane (or the last active pane when focus is on the toolbar), or Ctrl+Shift+S for both. Treeweld refuses to overwrite a file it detects was changed on disk. Saves retain the UTF-8 BOM and the dominant newline style of each source file.

## Development

The installed launcher uses `treeweld/main.py`. The diff and file handling are in `treeweld/core/`; the Tk window and palettes are in `treeweld/gui/`.

```sh
python -m unittest discover -s tests -v
uv build
uvx twine check --strict dist/*
```

Tk tests need a display and skip otherwise. See `CHANGELOG.md` for release notes.
