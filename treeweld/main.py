"""Treeweld command-line entry point."""

import argparse
import os
import sys

from treeweld.core.document import Document
from treeweld.core.settings import THEMES, load_theme
from treeweld.version import __author__, __email__, __release_date__, __version__


def build_parser():
    parser = argparse.ArgumentParser(
        prog="treeweld", description="A merge Tool. Compare folders or edit and compare UTF-8 files side by side.",
        epilog="Use numbered chunks to copy or remove edits. Ctrl++ / Ctrl+- zoom; Ctrl+0 resets. "
               "Folder mode can select or create a local Git worktree on the right. "
               "ui.font_family and ui.font_size in settings.json override the Foot terminal defaults.",
    )
    parser.add_argument("filea", metavar="LEFT", nargs="?", help="File or folder on the left")
    parser.add_argument("fileb", metavar="RIGHT", nargs="?", help="File or folder on the right")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--folders", action="store_true", help="Pick the left and right folders using Zenity")
    mode.add_argument("--worktree", "--wt", metavar="REPO", help="Compare a repository with an existing or new worktree")
    parser.add_argument("--theme", choices=THEMES,
                        help="Override the theme for this run (default: dark; settings.json saves your preference)")
    parser.add_argument("-v", "--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("-a", "--author", action="version", version=__author__, help="Show the author and exit")
    parser.add_argument("-e", "--email", action="version", version=__email__, help="Show the contact email and exit")
    parser.add_argument("-d", "--date", "--release-date", action="version", version=__release_date__,
                        help="Show the release date and exit")
    return parser


def main(argv=None):
    parser = build_parser()
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        parser.print_help()
        return 0
    args = parser.parse_args(argv)
    folders = docs = None
    if args.worktree is not None:
        if args.filea or args.fileb:
            parser.error("use --worktree REPO without positional paths")
        from treeweld.core.git_worktree import WorktreeError, discover_repository

        try:
            folders = discover_repository(args.worktree).root, None
        except WorktreeError as exc:
            parser.error(str(exc))
    elif args.folders:
        if args.filea or args.fileb:
            parser.error("use --folders without positional paths")
    else:
        if not args.filea or not args.fileb:
            parser.error("supply two files, two folders, --folders, or --worktree REPO")
        paths = args.filea, args.fileb
        directory_flags = tuple(os.path.isdir(path) for path in paths)
        if all(directory_flags):
            if os.path.samefile(*paths):
                parser.error("choose two different folders")
            folders = paths
        elif any(directory_flags):
            parser.error("choose two files or two folders, not one of each")
        else:
            try:
                docs = tuple(Document.read(path) for path in paths)
                if os.path.samefile(docs[0].path, docs[1].path):
                    parser.error("choose two different files")
            except (OSError, ValueError) as exc:
                parser.error(str(exc))

    try:
        import tkinter as tk
        from treeweld.gui.gui import DiffWindow
    except ImportError as exc:
        parser.exit(1, f"treeweld: Tkinter is required ({exc})\n")
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        parser.exit(1, f"treeweld: could not open the GUI ({exc})\n")
    if args.folders:
        from treeweld.gui.file_picker import pick_folder

        root.withdraw()
        left = pick_folder("Select left folder", parent=root)
        right = pick_folder("Select right folder", parent=root, initialdir=left) if left else ""
        if not left or not right:
            root.destroy()
            return 0
        if not all(os.path.isdir(path) for path in (left, right)) or os.path.samefile(left, right):
            root.destroy()
            parser.error("choose two different existing folders")
        folders = left, right
        root.deiconify()
    theme = load_theme(override=args.theme)
    if folders is not None:
        from treeweld.gui.folder_window import FolderWindow

        window = FolderWindow(root, folders, theme=theme)
        if args.worktree is not None:
            root.after_idle(window.start_worktree_comparison)
    else:
        DiffWindow(root, docs, theme=theme)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
