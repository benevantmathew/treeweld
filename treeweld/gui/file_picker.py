"""Registered worktree chooser and Zenity-first directory picker."""

import os
import shutil
import subprocess
import tkinter as tk
from tkinter import filedialog, simpledialog, ttk


BROWSE = object()


class _WorktreeDialog(simpledialog.Dialog):
    def __init__(self, parent, labels, *, deleting=False):
        self.labels = labels
        self.deleting = deleting
        super().__init__(parent, title="Delete Selected Worktrees" if deleting else "Use Existing Worktree")

    def body(self, master):
        prompt = ("Select one or more linked worktrees (Ctrl+click for multiple)." if self.deleting
                  else "Choose a registered worktree for the right side.")
        ttk.Label(master, text=prompt).grid(sticky="w")
        self.choices = tk.Listbox(master, width=82, height=8, exportselection=False,
                                  selectmode="extended" if self.deleting else "browse")
        self.choices.grid(row=1, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(master, orient="vertical", command=self.choices.yview)
        vertical.grid(row=1, column=1, sticky="ns")
        horizontal = ttk.Scrollbar(master, orient="horizontal", command=self.choices.xview)
        horizontal.grid(row=2, column=0, sticky="ew")
        self.choices.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        for label in self.labels:
            self.choices.insert("end", label)
        if self.labels and not self.deleting:
            self.choices.selection_set(0)
            self.choices.bind("<Double-Button-1>", self.ok)
        elif not self.labels:
            self.choices.insert("end", "No other accessible worktrees found.")
            self.choices.configure(state="disabled")
        return self.choices

    def buttonbox(self):
        box = ttk.Frame(self, padding=6)
        ttk.Button(box, text="Review Deletion…" if self.deleting else "Use Selected", command=self.ok,
                   state="normal" if self.labels else "disabled").pack(side="left", padx=4)
        if not self.deleting:
            ttk.Button(box, text="Browse…", command=self.browse).pack(side="left", padx=4)
        ttk.Button(box, text="Cancel", command=self.cancel).pack(side="left", padx=4)
        self.bind("<Return>", self.ok)
        self.bind("<Escape>", self.cancel)
        box.pack()

    def validate(self):
        return bool(self.labels and self.choices.curselection())

    def apply(self):
        selection = self.choices.curselection()
        self.result = selection if self.deleting else selection[0]

    def browse(self):
        self.result = BROWSE
        self.cancel()


def pick_worktree(parent, labels):
    """Return a row index, the Browse sentinel, or None on cancellation."""
    return _WorktreeDialog(parent, labels).result


def pick_worktrees_to_delete(parent, labels):
    return _WorktreeDialog(parent, labels, deleting=True).result


class _RefDialog(simpledialog.Dialog):
    def __init__(self, parent, branches):
        self.branches = branches
        super().__init__(parent, title="Create Worktree")

    def body(self, master):
        ttk.Label(master, text="Choose a branch (local or remote), or type a tag or commit:").pack(anchor="w")
        self.entry = ttk.Combobox(master, values=self.branches, width=42)
        self.entry.pack(fill="x", pady=(4, 0))
        self.attach = tk.BooleanVar(master, False)
        ttk.Checkbutton(master, text="Check out branch (create local tracking branch if needed)",
                        variable=self.attach).pack(anchor="w", pady=(8, 0))
        ttk.Label(master, text="Leave unchecked to compare with a detached HEAD.").pack(anchor="w")
        return self.entry

    def validate(self):
        return bool(self.entry.get().strip())

    def apply(self):
        self.result = self.entry.get(), self.attach.get()

    def destroy(self):
        super().destroy()
        self.attach = None


def pick_ref(parent, branches):
    return _RefDialog(parent, branches).result


def pick_folder(title, parent=None, initialdir=None):
    directory = os.path.join(os.path.abspath(initialdir or os.getcwd()), "")
    executable = shutil.which("zenity")
    if executable:
        try:
            result = subprocess.run([executable, "--file-selection", "--directory",
                                     f"--title={title}", f"--filename={directory}"],
                                    capture_output=True, check=False)
        except OSError:
            pass
        else:
            return os.fsdecode(result.stdout).removesuffix("\n") if result.returncode == 0 else ""
    return filedialog.askdirectory(parent=parent, title=title, initialdir=directory, mustexist=True)
