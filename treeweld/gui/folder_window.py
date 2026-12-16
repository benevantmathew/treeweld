"""Single-window folder browser and retained, per-file diff editors."""

import os
from queue import Empty, Queue
from threading import Thread
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from treeweld.core.document import Document
from treeweld.core.folder_diff import scan_folders
from treeweld.core.settings import DEFAULT_THEME, MAX_FONT_SIZE, MIN_FONT_SIZE, load_editor_font, save_theme
from treeweld.core.git_worktree import (
    WorktreeError, attach_worktree_branch, check_removal, create_worktree, destination_path, discover_repository,
    linked_worktrees, list_branches, list_worktrees, plan_branch_checkout, remove_worktree, resolve_commit,
    validate_worktree,
)
from treeweld.gui.file_picker import BROWSE, pick_folder, pick_ref, pick_worktree, pick_worktrees_to_delete
from treeweld.gui.gui import DiffWindow, bind_zoom, make_editor_font
from treeweld.gui.theme import apply_theme


def display_path(path):
    return "".join(character if character.isprintable() else ascii(character)[1:-1] for character in path)


def worktree_state(item):
    head = item.head[:12]
    if item.detached:
        state = f"Detached HEAD ({head})"
    elif item.branch:
        state = f"{display_path(item.branch)} ({head})" if head else display_path(item.branch)
    else:
        state = "Unknown HEAD"
    return state + (" [locked]" if item.locked else "")


class FolderWindow:
    def __init__(self, root, folders, theme=DEFAULT_THEME):
        self.root = root
        self.folders = tuple(os.path.realpath(folder) if folder is not None else None for folder in folders)
        self.theme = theme
        self.font_family, self.default_font_size = load_editor_font()
        self.font_size = self.default_font_size
        self.list_font = make_editor_font(root, self.font_family, self.font_size)
        self.active_editor = None
        self.editors = {}
        self.changes = {}
        self.rows = {}
        self.poll_job = None
        self.rescan = False
        self.results = Queue()
        self.list_status = tk.StringVar(root)
        self._saving_batch = False
        self.worktree_job = None
        self.last_worktree_directory = None
        self.created_refs = {}
        self.left_path = tk.StringVar(root)
        self.right_path = tk.StringVar(root)
        root.title("Treeweld — A merge Tool — Folder Diff")
        root.geometry("1180x700")
        root.minsize(820, 350)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.host = ttk.Frame(root)
        self.host.pack(fill="both", expand=True)
        self.host.bind("<Destroy>", self._destroy)
        self._build()
        self._apply_theme(theme)
        self._refresh_worktree_headers()
        bind_zoom(root, self.zoom_font, lambda: self.set_font_size(self.default_font_size))
        self.refresh_files()

    def _build(self):
        self.files_view = ttk.Frame(self.host, padding=(12, 9))
        self.files_view.pack(fill="both", expand=True)
        bar = ttk.Frame(self.files_view)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Label(bar, text="Changed files", style="Header.TLabel").pack(side="left")
        self.hide_ignored = tk.BooleanVar(self.root, False)
        self.hide_ignored_checkbox = ttk.Checkbutton(bar, text="Hide Git-ignored files", variable=self.hide_ignored,
                                                    command=self.refresh_files)
        self.hide_ignored_checkbox.pack(side="left", padx=8)
        self.theme_button = ttk.Button(bar, command=self.toggle_theme)
        self.theme_button.pack(side="right")
        self.discard_all_button = ttk.Button(bar, text="Discard All", command=self.discard_all, state="disabled")
        self.discard_all_button.pack(side="right")
        ttk.Button(bar, text="Save All", command=self.save_all).pack(side="right", padx=4)
        ttk.Button(bar, text="Refresh", command=self.refresh).pack(side="right")
        ttk.Label(self.files_view, textvariable=self.left_path, style="Muted.TLabel").pack(anchor="w")
        ttk.Label(self.files_view, textvariable=self.right_path, style="Muted.TLabel").pack(anchor="w")
        worktrees = ttk.Frame(self.files_view)
        worktrees.pack(fill="x", pady=(6, 0))
        self.existing_button = ttk.Button(worktrees, text="Use Existing Worktree", command=self.use_existing_worktree)
        self.existing_button.pack(side="left")
        self.create_button = ttk.Button(worktrees, text="Create Worktree…", command=self.create_comparison_worktree)
        self.create_button.pack(side="left", padx=4)
        self.attach_button = ttk.Button(worktrees, text="Attach Branch…", command=self.attach_right_branch)
        self.attach_button.pack(side="left", padx=4)
        self.delete_button = ttk.Button(worktrees, text="Delete Selected…", command=self.delete_worktrees)
        self.delete_button.pack(side="left", padx=4)
        self.delete_all_button = ttk.Button(worktrees, text="Delete All…",
                                            command=lambda: self.delete_worktrees(delete_all=True))
        self.delete_all_button.pack(side="left", padx=4)
        self.worktree_buttons = (self.existing_button, self.create_button, self.attach_button,
                                 self.delete_button, self.delete_all_button)
        self.worktree_status = ttk.Label(worktrees, style="Muted.TLabel")
        self.worktree_status.pack(side="left", padx=4)
        table = ttk.Frame(self.files_view)
        table.pack(fill="both", expand=True, pady=8)
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(table, columns=("status",), selectmode="browse", show="tree headings",
                                 style="Files.Treeview")
        self.tree.heading("#0", text="Relative filename", anchor="w")
        self.tree.heading("status", text="Status", anchor="w")
        self.tree.column("#0", width=520, minwidth=160)
        self.tree.column("status", minwidth=100, stretch=False)
        self.tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.bind("<ButtonRelease-1>", self._click_file)
        self.tree.bind("<Return>", self._open_selected)
        ttk.Label(self.files_view, textvariable=self.list_status, style="Muted.TLabel").pack(fill="x")
        for key in ("<Control-s>", "<Control-Shift-S>", "<Control-z>", "<Control-y>", "<Control-Shift-Z>",
                    "<Control-g>", "<Alt-Left>", "<Alt-Right>", "<Alt-Up>", "<Alt-Down>"):
            self.root.bind(key, lambda _e, key=key: self._editor_shortcut(key))
        self.root.bind("<Control-Alt-s>", self._save_shortcut)
        self.tree.focus_set()

    def refresh(self):
        self._refresh_worktree_headers()
        self.refresh_files()

    def _refresh_worktree_headers(self):
        self.attach_button.state(["disabled"])
        self.attach_button.pack_forget()
        for side, path, label in zip(("Left", "Right"), self.folders, (self.left_path, self.right_path)):
            state = ""
            if path:
                try:
                    repo = discover_repository(path)
                    item = validate_worktree(repo, repo.root)
                except WorktreeError:
                    pass
                else:
                    state = worktree_state(item)
                    source = self.created_refs.get(path)
                    if item.detached and source and source[0] == item.head:
                        state += f" from {display_path(source[1])}"
                        if side == "Right" and self.worktree_job is None:
                            self.attach_button.pack(side="left", padx=4, before=self.delete_button)
                            self.attach_button.state(["!disabled"])
            description = f"[{state}]  " if state else ""
            label.set(f"{side}: {description}{display_path(path) if path else 'No worktree selected'}")

    def _ready_to_switch(self):
        if self.worktree_job is not None:
            return False
        if any(editor.dirty_sides() for editor in self.editors.values()):
            messagebox.showwarning("Unsaved changes", "Save or undo your edits before switching the right folder.",
                                   parent=self.root)
            return False
        return True

    def _picker_start(self, repo):
        if self.last_worktree_directory and os.path.isdir(self.last_worktree_directory):
            return self.last_worktree_directory
        return os.path.dirname(repo.root)

    def start_worktree_comparison(self):
        self.use_existing_worktree(startup=True)

    def use_existing_worktree(self, *, startup=False):
        if not self._ready_to_switch():
            return
        try:
            repo = discover_repository(self.folders[0])
            choices = [item for item in list_worktrees(repo) if os.path.realpath(item.path) != self.folders[0]]
            if startup and not choices:
                self.create_comparison_worktree()
                return
            if startup and len(choices) == 1:
                self._set_right_folder(validate_worktree(repo, choices[0].path).path)
                return
            labels = [f"{worktree_state(item)}   |   {display_path(item.path)}" for item in choices]
            choice = pick_worktree(self.root, labels)
            if choice is None:
                return
            if choice is BROWSE:
                path = pick_folder("Select an existing Git worktree", parent=self.root,
                                   initialdir=self._picker_start(repo))
                if not path:
                    return
            else:
                path = choices[choice].path
            self._set_right_folder(validate_worktree(repo, path).path)
        except WorktreeError as exc:
            messagebox.showerror("Could not select worktree", display_path(str(exc)), parent=self.root)

    def create_comparison_worktree(self):
        if not self._ready_to_switch():
            return
        try:
            repo = discover_repository(self.folders[0])
            selection = pick_ref(self.root, list_branches(repo))
            if selection is None:
                return
            ref, attaching = selection
            checkout = plan_branch_checkout(repo, ref) if attaching else None
            commit = checkout.commit if checkout else resolve_commit(repo, ref)
            parent = pick_folder("Choose the existing parent folder", parent=self.root,
                                 initialdir=self._picker_start(repo))
            if not parent:
                return
            child = simpledialog.askstring("New worktree folder", "New folder name:", parent=self.root)
            if child is None:
                return
            destination = destination_path(parent, child)
        except WorktreeError as exc:
            messagebox.showerror("Could not create worktree", display_path(str(exc)), parent=self.root)
            return
        prompt = (f"Ref: {display_path(ref)}\nCommit: {commit}\n"
                  f"Destination: {display_path(destination)}\n\n"
                  + (f"Create checked out on branch {self._checkout_description(checkout)}?" if checkout
                     else "Create with detached HEAD?"))
        if not messagebox.askyesno("Confirm worktree creation", prompt, parent=self.root):
            return
        def created(worktree, error):
            if error is not None:
                messagebox.showerror("Could not create worktree", display_path(error), parent=self.root)
            else:
                self.created_refs[worktree.path] = commit, ref
                self._set_right_folder(worktree.path)

        self._run_worktree_job("Creating worktree…",
                               lambda: create_worktree(repo, destination, commit,
                                                       branch=ref if checkout else None, checkout=checkout), created)

    @staticmethod
    def _checkout_description(checkout):
        description = display_path(checkout.name)
        if checkout.upstream:
            description += f" (tracking {display_path(checkout.upstream.removeprefix('refs/remotes/'))})"
        return description

    def attach_right_branch(self):
        if not self._ready_to_switch():
            return
        right = self.folders[1]
        source = self.created_refs.get(right)
        if right is None or source is None:
            return
        commit, ref = source
        try:
            repo = discover_repository(self.folders[0])
            checkout = plan_branch_checkout(repo, ref)
            if checkout.commit != commit:
                raise WorktreeError("The source branch moved since checkout. Use Create Worktree to compare its new tip.")
        except WorktreeError as exc:
            messagebox.showerror("Could not attach branch", display_path(str(exc)), parent=self.root)
            return
        if not messagebox.askyesno("Attach branch",
                                   f"Attach {display_path(right)} to {self._checkout_description(checkout)}?",
                                   parent=self.root):
            return

        def attached(_result, error):
            if error:
                messagebox.showerror("Could not attach branch", display_path(error), parent=self.root)
            self.refresh()

        self._run_worktree_job("Attaching branch…", lambda: attach_worktree_branch(repo, right, ref, checkout), attached)

    def delete_worktrees(self, *, delete_all=False):
        if not self._ready_to_switch():
            return
        try:
            repo = discover_repository(self.folders[0])
            candidates = linked_worktrees(repo)
        except WorktreeError as exc:
            messagebox.showerror("Could not list worktrees", display_path(str(exc)), parent=self.root)
            return
        if not candidates:
            messagebox.showinfo("Delete worktrees", "There are no other linked worktrees to delete.", parent=self.root)
            return
        if delete_all:
            selected = candidates
        else:
            labels = [f"{worktree_state(item)}   |   {display_path(item.path)}" for item in candidates]
            indexes = pick_worktrees_to_delete(self.root, labels)
            if not indexes:
                return
            selected = [candidates[index] for index in indexes]
        paths = "\n".join(display_path(item.path) for item in selected)
        tail = "\n\nTreeweld will close if all are removed." if delete_all else ""
        if not messagebox.askyesno("Confirm worktree deletion", f"Remove these linked worktrees?\n\n{paths}{tail}",
                                   icon="warning", default="no", parent=self.root):
            return

        def remove():
            removed = []
            try:
                for item in selected:
                    check_removal(repo, item)
                for item in selected:
                    removed.append(remove_worktree(repo, item))
                if delete_all and linked_worktrees(repo):
                    raise WorktreeError("Other linked worktrees remain. Treeweld will stay open.")
            except (WorktreeError, OSError) as exc:
                return removed, str(exc)
            return removed, None

        def deleted(result, error):
            removed, error = result if result is not None else ([], error)
            if delete_all and error is None:
                self.close()
                return
            for path in removed:
                self.created_refs.pop(path, None)
            right = self.folders[1]
            if right in removed or (right is not None and not os.path.isdir(right)):
                self._set_right_folder(None)
            if error is not None:
                message = f"Removed {len(removed)} of {len(selected)} selected worktrees.\n\n{error}"
                messagebox.showerror("Could not delete all selected worktrees", message, parent=self.root)

        self._run_worktree_job("Deleting worktrees…", remove, deleted)

    def _run_worktree_job(self, status, action, finish):
        results = Queue()

        def run():
            try:
                results.put((action(), None))
            except (WorktreeError, OSError) as exc:
                results.put((None, str(exc)))

        for button in self.worktree_buttons:
            button.state(["disabled"])
        self.worktree_status.configure(text=status)
        Thread(target=run, daemon=False).start()
        self.worktree_job = self.root.after(50, self._finish_worktree_job, results, finish)

    def _finish_worktree_job(self, results, finish):
        try:
            result, error = results.get_nowait()
        except Empty:
            self.worktree_job = self.root.after(50, self._finish_worktree_job, results, finish)
            return
        self.worktree_job = None
        for button in self.worktree_buttons:
            button.state(["!disabled"])
        self.worktree_status.configure(text="")
        self._refresh_worktree_headers()
        finish(result, error)

    def _set_right_folder(self, path):
        path = os.path.realpath(path) if path is not None else None
        if path == self.folders[0]:
            raise WorktreeError("Choose a worktree other than the left folder.")
        if path is not None:
            self.last_worktree_directory = path
        if path != self.folders[1]:
            for editor in self.editors.values():
                editor.host.destroy()
            self.editors.clear()
            self.active_editor = None
            self.folders = self.folders[0], path
            self.rescan = self.poll_job is not None
            self.changes.clear()
            self.show_files()
        self.refresh()

    def _resize_file_list(self):
        self.list_font.configure(size=self.font_size)
        ttk.Style(self.root).configure("Files.Treeview", font=self.list_font,
                                       rowheight=self.list_font.metrics("linespace") + 8)
        status_width = max(self.list_font.measure(label) for label in ("Modified", "Deleted", "Added", "Edited"))
        self.tree.column("status", width=max(125, status_width + 16))

    def zoom_font(self, delta):
        self.set_font_size(self.font_size + delta)

    def set_font_size(self, size):
        self.font_size = max(MIN_FONT_SIZE, min(MAX_FONT_SIZE, size))
        self._resize_file_list()
        for editor in self.editors.values():
            editor.set_font_size(self.font_size)

    def _editor_shortcut(self, key):
        if self.active_editor is not None:
            self.active_editor.shortcuts[key]()
            return "break"
        return None

    def _save_shortcut(self, _event):
        self.save_all()
        return "break"

    def _apply_theme(self, theme):
        self.theme = theme
        apply_theme(self.root, theme)
        for editor in self.editors.values():
            editor.set_theme(theme)
        self._resize_file_list()
        self.theme_button.configure(text="Light Mode" if theme == "dark" else "Dark Mode")

    def set_theme(self, theme):
        self._apply_theme(theme)
        try:
            save_theme(theme)
        except OSError as exc:
            messagebox.showwarning("Theme not saved", str(exc), parent=self.root)

    def toggle_theme(self):
        self.set_theme("light" if self.theme == "dark" else "dark")

    def refresh_files(self):
        if self.folders[1] is None:
            self.list_status.set("Select or create a worktree to start comparing.")
            return
        if self.poll_job is not None:
            self.rescan = True
            return
        self.list_status.set("Comparing folders…")

        folders, results = self.folders, self.results
        hide_ignored = self.hide_ignored.get()

        def scan():
            try:
                results.put((dict(scan_folders(*folders, hide_ignored=hide_ignored)), None))
            except OSError as exc:
                results.put((None, str(exc)))

        Thread(target=scan, daemon=True).start()
        self.poll_job = self.root.after(35, self._poll_scan)

    def _poll_scan(self):
        self.poll_job = None
        try:
            changes, error = self.results.get_nowait()
        except Empty:
            self.poll_job = self.root.after(35, self._poll_scan)
            return
        if self.rescan:
            self.rescan = False
            self.refresh_files()
            return
        if error is not None:
            self.list_status.set(f"Could not compare folders: {error}")
        else:
            self.changes = changes
            self._show_rows()

    def _destroy(self, event):
        if event.widget is self.host:
            for job in (self.poll_job, self.worktree_job):
                if job is not None:
                    self.root.after_cancel(job)

    def _show_rows(self):
        selected = next((self.rows.get(row) for row in self.tree.selection()), None)
        first, _ = self.tree.yview()
        dirty = {name for name, editor in self.editors.items() if editor.dirty_sides()}
        self.discard_all_button.state(["!disabled" if dirty else "disabled"])
        self.tree.delete(*self.tree.get_children())
        self.rows.clear()
        for name in sorted(self.changes.keys() | dirty, key=lambda name: (name.casefold(), name)):
            label = display_path(name) + (" *" if name in dirty else "")
            row = self.tree.insert("", "end", text=label, values=(self.changes.get(name, "Edited"),))
            self.rows[row] = name
            if name == selected:
                self.tree.selection_set(row)
                self.tree.focus(row)
        self.tree.yview_moveto(first)
        self.list_status.set(f"{len(self.changes)} changed on disk · {len(dirty)} with unsaved edits"
                             "    |    Click a file to edit    Ctrl+Alt+S: Save All")

    def _click_file(self, event):
        if self.tree.identify_region(event.x, event.y) in ("tree", "cell"):
            row = self.tree.identify_row(event.y)
            if row:
                self.tree.selection_set(row)
                self.open_file(self.rows[row])

    def _open_selected(self, _event):
        if selected := self.tree.selection():
            self.open_file(self.rows[selected[0]])
        return "break"

    def open_file(self, name):
        if self.worktree_job is not None:
            return
        editor = self.editors.get(name)
        if editor is None:
            try:
                docs = tuple(Document.from_folder(folder, name) for folder in self.folders)
                if all(doc.raw is None for doc in docs):
                    raise OSError("File is missing on both sides; refresh the file list.")
                if all(doc.raw is not None for doc in docs) and os.path.samefile(docs[0].path, docs[1].path):
                    raise OSError("Both sides refer to the same file.")
            except (OSError, ValueError) as exc:
                messagebox.showerror("Could not open diff", str(exc), parent=self.root)
                return
            view = ttk.Frame(self.host)
            editor = DiffWindow(self.root, docs, theme=self.theme, host=view, on_back=self.show_files,
                                on_saved=self._saved, on_theme=self.set_theme,
                                editor_font=(self.font_family, self.font_size))
            self.editors[name] = editor
        self.files_view.pack_forget()
        self.active_editor = editor
        editor.host.pack(fill="both", expand=True)
        editor.editors[editor.active].focus_set()

    def show_files(self):
        if self.active_editor is not None:
            self.active_editor.host.pack_forget()
            self.active_editor = None
        self._show_rows()
        self.files_view.pack(fill="both", expand=True)
        self.tree.focus_set()

    def _saved(self):
        if not self._saving_batch:
            self.refresh_files()

    def save_all(self):
        results = []
        self._saving_batch = True
        try:
            for editor in self.editors.values():
                for side in editor.dirty_sides():
                    results.append(editor.save(side))
        finally:
            self._saving_batch = False
        self._show_rows()
        if any(results):
            self.refresh_files()
        if self.active_editor is not None:
            self.active_editor.status.set("Saved all changed files" if all(results) else "Some changes could not be saved")
        return all(results)

    def discard_all(self):
        dirty = [(editor, sides) for editor in self.editors.values() if (sides := editor.dirty_sides())]
        if not dirty:
            return
        if messagebox.askyesno("Discard all changes", "Discard all unsaved edits? Saved files will not be changed.",
                               default="no", parent=self.root):
            for editor, sides in dirty:
                editor.discard_unsaved(sides)
            self._show_rows()

    def close(self):
        if self.worktree_job is not None:
            return
        if any(editor.dirty_sides() for editor in self.editors.values()):
            choice = messagebox.askyesnocancel("Unsaved changes", "Save all changed files before closing?",
                                                parent=self.root)
            if choice is None or choice and not self.save_all():
                return
        self.root.destroy()
