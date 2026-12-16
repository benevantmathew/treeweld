import gc
import os
import tempfile
import time
import tkinter as tk
import unittest
from unittest.mock import patch

from treeweld.gui.file_picker import BROWSE, _WorktreeDialog
from treeweld.gui.folder_window import FolderWindow
from test_git_worktree import git, make_repo


class WorktreeWindowTests(unittest.TestCase):
    def setUp(self):
        # Collect destroyed Tk windows on the GUI thread before starting another worker.
        gc.collect()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.parent = temp.name
        self.left = make_repo(os.path.join(self.parent, "repo"))
        self.right = os.path.join(self.parent, "plain right")
        self.linked = os.path.join(self.parent, "linked checkout ")
        os.mkdir(self.right)
        git(self.left, "worktree", "add", "-b", "topic", self.linked)
        fake_bin = os.path.join(self.parent, "bin")
        os.mkdir(fake_bin)
        self.log = os.path.join(self.parent, "zenity.log")
        fake = os.path.join(fake_bin, "zenity")
        with open(fake, "w", encoding="utf-8") as stream:
            stream.write('#!/bin/sh\nprintf "%s\\n" "$@" >> "$PICK_LOG"\n'
                         'printf "%s\\n" "$PICK_PATH"\nexit "$PICK_CODE"\n')
        os.chmod(fake, 0o755)
        self.enterContext(patch.dict(os.environ, {"PATH": fake_bin + os.pathsep + os.environ["PATH"],
                                                 "PICK_LOG": self.log, "PICK_PATH": self.linked, "PICK_CODE": "0"}))
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(self.root.destroy)
        self.window = FolderWindow(self.root, (self.left, self.right))
        self.wait(lambda: self.window.poll_job is None)

    def wait(self, condition):
        deadline = time.monotonic() + 5
        while not condition() and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.01)
        self.assertTrue(condition())

    def registered(self):
        return git(self.left, "worktree", "list", "--porcelain", "-z")

    def test_startup_with_one_linked_worktree_opens_without_prompt(self):
        self.window = FolderWindow(self.root, (self.left, None))
        self.assertIsNone(self.window.poll_job)
        with patch("treeweld.gui.folder_window.pick_worktree") as pick:
            self.window.start_worktree_comparison()
        pick.assert_not_called()
        self.assertEqual(self.window.folders[1], self.linked)
        self.wait(lambda: self.window.poll_job is None)

    def test_startup_with_multiple_linked_worktrees_shows_chooser(self):
        second = os.path.join(self.parent, "second")
        git(self.left, "worktree", "add", "--detach", second)
        self.window = FolderWindow(self.root, (self.left, None))
        with patch("treeweld.gui.folder_window.pick_worktree", return_value=None) as pick:
            self.window.start_worktree_comparison()
        labels = pick.call_args.args[1]
        self.assertEqual(len(labels), 2)
        self.assertTrue(any("Detached HEAD" in label and second in label for label in labels))
        self.assertIsNone(self.window.folders[1])

    def test_startup_without_linked_worktrees_prompts_for_branch(self):
        left = make_repo(os.path.join(self.parent, "standalone repo"))
        git(left, "branch", "compare-me")
        before = git(left, "worktree", "list", "--porcelain", "-z")
        self.window = FolderWindow(self.root, (left, None))
        with (patch("treeweld.gui.folder_window.pick_ref", return_value=None) as pick,
              patch("treeweld.gui.folder_window.pick_folder") as destination):
            self.window.start_worktree_comparison()
        self.assertIn("compare-me", pick.call_args.args[1])
        destination.assert_not_called()
        self.assertIsNone(self.window.folders[1])
        self.assertEqual(git(left, "worktree", "list", "--porcelain", "-z"), before)

    def test_real_worktree_dialog_accepts_selected_row(self):
        body = _WorktreeDialog.body

        def accept(dialog, master):
            widget = body(dialog, master)
            dialog.after(50, dialog.ok)
            return widget

        with patch.object(_WorktreeDialog, "body", accept):
            self.window.existing_button.invoke()
        self.assertEqual(self.window.folders[1], self.linked)
        self.assertFalse(os.path.exists(self.log))

    def test_existing_list_selects_raw_path_not_display_label(self):
        before = self.registered()
        with patch("treeweld.gui.folder_window.pick_worktree", return_value=0) as select:
            self.window.existing_button.invoke()
        labels = select.call_args.args[1]
        self.assertEqual(len(labels), 1)
        self.assertIn("topic", labels[0])
        self.assertIn(self.linked, labels[0])
        self.assertEqual(self.window.folders[1], self.linked)
        self.assertFalse(os.path.exists(self.log))
        self.assertEqual(self.registered(), before)
        self.wait(lambda: self.window.poll_job is None)
        self.assertFalse(self.window.changes)

    def test_existing_browse_uses_zenity_and_preserves_trailing_space(self):
        with patch("treeweld.gui.folder_window.pick_worktree", return_value=BROWSE):
            self.window.existing_button.invoke()
        with open(self.log, encoding="utf-8") as stream:
            self.assertIn(f"--filename={self.parent}/", stream.read().splitlines())
        self.assertEqual(self.window.folders[1], self.linked)
        self.assertTrue(self.window.right_path.get().endswith(self.linked))
        with (patch("treeweld.gui.folder_window.pick_worktree", return_value=BROWSE),
              patch("treeweld.gui.folder_window.pick_folder", return_value="") as pick):
            self.window.existing_button.invoke()
        self.assertEqual(pick.call_args.kwargs["initialdir"], self.linked)

    def test_existing_cancellation_never_falls_through_and_wrong_repo_is_rejected(self):
        before = self.registered()
        with patch("treeweld.gui.folder_window.pick_worktree", return_value=None):
            self.window.existing_button.invoke()
        self.assertFalse(os.path.exists(self.log))
        with (patch("treeweld.gui.folder_window.pick_worktree", return_value=BROWSE),
              patch.dict(os.environ, {"PICK_CODE": "1"}),
              patch("treeweld.gui.file_picker.filedialog.askdirectory") as fallback):
            self.window.existing_button.invoke()
        fallback.assert_not_called()
        unrelated = make_repo(os.path.join(self.parent, "other repo"))
        with (patch("treeweld.gui.folder_window.pick_worktree", return_value=BROWSE),
              patch.dict(os.environ, {"PICK_PATH": unrelated}),
              patch("treeweld.gui.folder_window.messagebox.showerror") as error):
            self.window.existing_button.invoke()
        error.assert_called_once()
        self.assertEqual(self.window.folders[1], self.right)
        self.assertEqual(self.registered(), before)

    def test_missing_zenity_falls_back_to_tk(self):
        with (patch("treeweld.gui.folder_window.pick_worktree", return_value=BROWSE),
              patch("treeweld.gui.file_picker.shutil.which", return_value=None),
              patch("treeweld.gui.file_picker.filedialog.askdirectory", return_value=self.linked) as pick):
            self.window.existing_button.invoke()
        self.assertTrue(pick.call_args.kwargs["mustexist"])
        self.assertEqual(self.window.folders[1], self.linked)

    def test_zenity_cancel_prevents_creation_and_any_followup(self):
        before = self.registered()
        with (patch.dict(os.environ, {"PICK_CODE": "1"}),
              patch("treeweld.gui.folder_window.pick_ref", return_value=("main", False)) as ask,
              patch("treeweld.gui.folder_window.simpledialog.askstring") as child,
              patch("treeweld.gui.folder_window.messagebox.askyesno") as confirm,
              patch("treeweld.gui.folder_window.create_worktree") as create,
              patch("treeweld.gui.file_picker.filedialog.askdirectory") as fallback):
            self.window.create_button.invoke()
        ask.assert_called_once()
        child.assert_not_called()
        confirm.assert_not_called()
        create.assert_not_called()
        fallback.assert_not_called()
        self.assertEqual(self.window.folders[1], self.right)
        self.assertEqual(self.registered(), before)

    def test_confirmed_creation_loads_verified_detached_worktree(self):
        dest = os.path.join(self.parent, "new checkout ")
        with (patch.dict(os.environ, {"PICK_PATH": self.parent}),
              patch("treeweld.gui.folder_window.pick_ref", return_value=("main", False)),
              patch("treeweld.gui.folder_window.simpledialog.askstring", return_value="new checkout "),
              patch("treeweld.gui.folder_window.messagebox.askyesno", return_value=True) as confirm):
            self.window.create_button.invoke()
        self.assertIn("Ref: main", confirm.call_args.args[1])
        self.assertIn(dest, confirm.call_args.args[1])
        self.wait(lambda: self.window.worktree_job is None and self.window.poll_job is None)
        self.assertEqual(self.window.folders[1], dest)
        self.assertIn("Detached HEAD", self.window.right_path.get())
        self.assertIn("from main", self.window.right_path.get())
        self.assertEqual(git(dest, "rev-parse", "HEAD"), git(self.left, "rev-parse", "main"))
        self.assertIn(b"detached\0", self.registered())
        self.assertFalse(self.window.changes)

    def test_branch_checkbox_attaches_local_branch_and_updates_header(self):
        from treeweld.gui.file_picker import _RefDialog

        git(self.left, "branch", "feature")
        dest = os.path.join(self.parent, "attached")
        body = _RefDialog.body

        def choose_branch(dialog, master):
            widget = body(dialog, master)
            widget.set("feature")
            dialog.attach.set(True)
            dialog.after(50, dialog.ok)
            return widget

        with (patch.object(_RefDialog, "body", choose_branch),
              patch.dict(os.environ, {"PICK_PATH": self.parent}),
              patch("treeweld.gui.folder_window.simpledialog.askstring", return_value="attached"),
              patch("treeweld.gui.folder_window.messagebox.askyesno", return_value=True) as confirm):
            self.window.create_button.invoke()
        self.wait(lambda: self.window.worktree_job is None and self.window.poll_job is None)
        self.assertIn("checked out on branch feature", confirm.call_args.args[1])
        self.assertEqual(git(dest, "symbolic-ref", "HEAD"), b"refs/heads/feature\n")
        self.assertIn("[feature (", self.window.right_path.get())

    def test_attach_button_updates_detached_remote_checkout_header(self):
        git(self.left, "remote", "add", "origin", os.path.join(self.parent, "not contacted"))
        git(self.left, "update-ref", "refs/remotes/origin/feature", "HEAD")
        dest = os.path.join(self.parent, "remote checkout")
        with (patch.dict(os.environ, {"PICK_PATH": self.parent}),
              patch("treeweld.gui.folder_window.pick_ref", return_value=("origin/feature", False)),
              patch("treeweld.gui.folder_window.simpledialog.askstring", return_value="remote checkout"),
              patch("treeweld.gui.folder_window.messagebox.askyesno", return_value=True)):
            self.window.create_button.invoke()
            self.wait(lambda: self.window.worktree_job is None and self.window.poll_job is None)
            self.assertIn("Detached HEAD", self.window.right_path.get())
            self.assertIn("from origin/feature", self.window.right_path.get())
            self.assertTrue(self.window.attach_button.winfo_ismapped())
            self.window.attach_button.invoke()
            self.wait(lambda: self.window.worktree_job is None and self.window.poll_job is None)
        self.assertEqual(self.window.folders[1], dest)
        self.assertIn("[feature (", self.window.right_path.get())
        self.assertFalse(self.window.attach_button.winfo_ismapped())

    def test_git_creation_error_keeps_current_comparison(self):
        os.rename(self.linked, self.linked + "moved")
        before = self.registered()
        with (patch.dict(os.environ, {"PICK_PATH": self.parent}),
              patch("treeweld.gui.folder_window.pick_ref", return_value=("main", False)),
              patch("treeweld.gui.folder_window.simpledialog.askstring", return_value="linked checkout "),
              patch("treeweld.gui.folder_window.messagebox.askyesno", return_value=True),
              patch("treeweld.gui.folder_window.messagebox.showerror") as error):
            self.window.create_button.invoke()
            self.wait(lambda: self.window.worktree_job is None)
        error.assert_called_once()
        self.assertEqual(self.window.folders[1], self.right)
        self.assertEqual(self.registered(), before)
        self.assertFalse(os.path.exists(self.linked))

    def test_delete_selected_clears_active_right_and_preserves_other_worktrees(self):
        second = os.path.join(self.parent, "second")
        git(self.left, "worktree", "add", "--detach", second)
        self.window._set_right_folder(self.linked)
        self.assertIn("[main (", self.window.left_path.get())
        self.assertIn("[topic (", self.window.right_path.get())
        with (patch("treeweld.gui.folder_window.pick_worktrees_to_delete", return_value=(0,)),
              patch("treeweld.gui.folder_window.messagebox.askyesno", return_value=True) as confirm):
            self.window.delete_button.invoke()
        self.assertIn(self.linked, confirm.call_args.args[1])
        self.wait(lambda: self.window.worktree_job is None and self.window.poll_job is None)
        self.assertFalse(os.path.exists(self.linked))
        self.assertTrue(os.path.isdir(second))
        self.assertIsNone(self.window.folders[1])
        self.assertIn("No worktree selected", self.window.right_path.get())

    def test_delete_all_cancel_then_confirm_removes_only_linked_and_closes(self):
        second = os.path.join(self.parent, "second")
        git(self.left, "worktree", "add", "--detach", second)
        before = self.registered()
        with patch("treeweld.gui.folder_window.messagebox.askyesno", return_value=False):
            self.window.delete_all_button.invoke()
        self.assertEqual(self.registered(), before)
        with (patch("treeweld.gui.folder_window.messagebox.askyesno", return_value=True),
              patch.object(self.window, "close") as close):
            self.window.delete_all_button.invoke()
            self.wait(lambda: self.window.worktree_job is None)
        close.assert_called_once()
        self.assertNotIn(os.fsencode(self.linked), self.registered())
        self.assertFalse(os.path.exists(second))
        self.assertFalse(os.path.exists(self.linked))
        self.assertTrue(os.path.isdir(self.left))
        self.assertTrue(os.path.isdir(self.right))

    def test_delete_all_preflight_keeps_every_worktree_if_one_has_local_files(self):
        second = os.path.join(self.parent, "second")
        git(self.left, "worktree", "add", "--detach", second)
        untracked = os.path.join(second, "keep.txt")
        with open(untracked, "w", encoding="utf-8") as stream:
            stream.write("keep me")
        before = self.registered()
        with (patch("treeweld.gui.folder_window.messagebox.askyesno", return_value=True),
              patch("treeweld.gui.folder_window.messagebox.showerror") as error,
              patch.object(self.window, "close") as close):
            self.window.delete_all_button.invoke()
            self.wait(lambda: self.window.worktree_job is None)
        self.assertIn("untracked files", error.call_args.args[1])
        close.assert_not_called()
        self.assertEqual(self.registered(), before)
        self.assertTrue(os.path.exists(untracked))

    def test_dirty_editor_blocks_switch_without_losing_buffer(self):
        self.window.open_file("tracked.txt")
        editor = self.window.active_editor
        assert editor is not None
        editor.editors[0].insert("1.0", "draft\n")
        editor.back_button.invoke()
        with (patch("treeweld.gui.folder_window.messagebox.showwarning") as warn,
              patch("treeweld.gui.folder_window.pick_worktree") as select):
            self.window.existing_button.invoke()
        warn.assert_called_once()
        select.assert_not_called()
        self.assertEqual(self.window.folders[1], self.right)
        self.assertTrue(editor.texts()[0].startswith("draft\n"))
