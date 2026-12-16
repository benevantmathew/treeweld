import os
import subprocess
import tempfile
import time
import tkinter as tk
from tkinter import font, ttk
import unittest
from unittest.mock import patch

from treeweld.gui.folder_window import FolderWindow
from test_folder import write_text


class FolderWindowTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(self.root.destroy)
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.left = os.path.join(scratch.name, "a")
        self.right = os.path.join(scratch.name, "b")
        for name in ("one.txt", "two.txt"):
            write_text(self.left, name, "left\n")
            write_text(self.right, name, "right\n")
        self.window = FolderWindow(self.root, (self.left, self.right))
        self.wait(lambda: bool(self.window.tree.get_children()))

    def wait(self, condition):
        deadline = time.monotonic() + 3
        while not condition() and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.01)
        self.root.update()
        self.assertTrue(condition())

    def click_file(self, name):
        self.root.update()
        row = next(row for row in self.window.tree.get_children()
                   if self.window.tree.item(row, "text").rstrip(" *") == name)
        x, y, _, height = self.window.tree.bbox(row)
        self.window.tree.event_generate("<ButtonRelease-1>", x=x+20, y=y+height//2)
        self.root.update()
        self.assertIsNotNone(self.window.active_editor)

    def press_save_all(self, widget):
        widget.focus_force()
        self.root.update()
        widget.event_generate("<Control-Alt-s>")
        self.root.update()

    def contents(self, folder, name):
        with open(os.path.join(folder, name), encoding="utf-8") as stream:
            return stream.read()

    def test_click_back_and_reopen_preserves_dirty_buffers_and_undo(self):
        self.click_file("one.txt")
        editor = self.window.active_editor
        editor.editors[0].insert("1.0", "draft ")
        editor.back_button.invoke()
        self.root.update()
        self.assertIsNone(self.window.active_editor)
        self.assertEqual(len(self.root.winfo_children()), 1)
        self.assertIn("one.txt *", [self.window.tree.item(row, "text") for row in self.window.tree.get_children()])
        self.assertEqual(self.contents(self.left, "one.txt"), "left\n")
        self.click_file("one.txt")
        self.assertIs(self.window.active_editor, editor)
        self.assertEqual(editor.texts()[0], "draft left\n")
        editor.editors[0].edit_undo()
        self.assertEqual(editor.texts()[0], "left\n")

    def test_file_list_zoom_resizes_rows_and_carries_into_editor(self):
        tree = self.window.tree
        row = tree.get_children()[0]
        style = ttk.Style(self.root)
        listing_font = font.nametofont(style.lookup(tree.cget("style") or "Treeview", "font"), root=self.root)
        size = listing_font.cget("size")
        height = tree.bbox(row)[3]
        tree.focus_force()
        self.root.update()
        for _ in range(3):
            tree.event_generate("<Control-equal>")
        self.root.update()
        self.assertEqual(listing_font.cget("size"), size + 3)
        self.assertGreater(tree.bbox(row)[3], height)
        self.click_file("one.txt")
        self.assertEqual(self.window.active_editor.font.cget("size"), size + 3)
        self.window.active_editor.back_button.invoke()
        self.root.update()
        tree.event_generate("<Control-minus>")
        self.root.update()
        self.assertEqual(listing_font.cget("size"), size + 2)
        tree.event_generate("<Control-0>")
        self.root.update()
        self.assertEqual(listing_font.cget("size"), size)
        self.assertEqual(tree.bbox(tree.get_children()[0])[3], height)
        self.click_file("one.txt")
        self.assertEqual(self.window.active_editor.font.cget("size"), size)

    def test_font_zoom_carries_between_cached_and_new_file_views(self):
        self.click_file("one.txt")
        one = self.window.active_editor
        original = one.font.cget("size")
        one.editors[0].focus_force()
        self.root.update()
        one.editors[0].event_generate("<Control-equal>")
        self.root.update()
        self.assertEqual(one.font.cget("size"), original + 1)
        one.back_button.invoke()
        self.click_file("two.txt")
        self.assertEqual(self.window.active_editor.font.cget("size"), original + 1)

    def test_save_all_from_editor_and_list_saves_every_dirty_file(self):
        self.click_file("one.txt")
        one = self.window.active_editor
        one.editors[0].insert("1.0", "first ")
        one.back_button.invoke()
        self.click_file("two.txt")
        two = self.window.active_editor
        two.editors[1].insert("1.0", "second ")
        self.press_save_all(two.editors[1])
        self.assertEqual(self.contents(self.left, "one.txt"), "first left\n")
        self.assertEqual(self.contents(self.right, "two.txt"), "second right\n")
        two.editors[0].insert("1.0", "third ")
        two.back_button.invoke()
        self.press_save_all(self.window.tree)
        self.assertEqual(self.contents(self.left, "two.txt"), "third left\n")
        self.assertFalse(any(self.window.tree.item(row, "text").endswith(" *")
                             for row in self.window.tree.get_children()))

    def test_hide_ignored_checkbox_rescans_and_keeps_unsaved_rows(self):
        for root in (self.left, self.right):
            subprocess.run(["git", "-C", root, "init", "-q"], check=True)
            write_text(root, ".gitignore", "one.txt\ntwo.txt\n")
        self.assertTrue(self.window.hide_ignored.get())
        self.window.refresh_files()
        self.wait(lambda: self.window.poll_job is None and not self.window.changes)
        self.window.hide_ignored_checkbox.invoke()
        self.wait(lambda: "one.txt" in self.window.changes)
        self.click_file("one.txt")
        editor = self.window.active_editor
        editor.editors[0].insert("1.0", "draft ")
        editor.back_button.invoke()
        self.window.hide_ignored_checkbox.invoke()
        self.wait(lambda: self.window.poll_job is None and not self.window.changes)
        self.assertEqual(set(self.window.rows.values()), {"one.txt"})
        self.assertIs(self.window.editors["one.txt"], editor)
        self.window.hide_ignored_checkbox.invoke()
        self.wait(lambda: "two.txt" in self.window.changes)

    def test_discard_all_resets_cached_edits_without_writing_files(self):
        write_text(self.right, "only-right.txt", "right only\n")
        self.window.refresh_files()
        self.wait(lambda: "only-right.txt" in self.window.changes)
        self.click_file("one.txt")
        one = self.window.active_editor
        one.editors[0].insert("1.0", "saved ")
        self.assertTrue(one.save(0))
        one.editors[0].insert("1.0", "draft ")
        one.editors[1].insert("1.0", "draft ")
        one.back_button.invoke()
        self.click_file("only-right.txt")
        missing = self.window.active_editor
        missing.editors[0].insert("1.0", "do not create")
        missing.back_button.invoke()
        write_text(self.right, "one.txt", "external change\n")
        with patch("treeweld.gui.folder_window.messagebox.askyesno", return_value=True) as confirm:
            self.window.discard_all_button.invoke()
        confirm.assert_called_once()
        self.assertEqual(one.texts(), ("saved left\n", "right\n"))
        self.assertEqual(missing.texts(), ("", "right only\n"))
        self.assertFalse(os.path.exists(os.path.join(self.left, "only-right.txt")))
        self.assertEqual(self.contents(self.left, "one.txt"), "saved left\n")
        self.assertEqual(self.contents(self.right, "one.txt"), "external change\n")
        self.assertTrue(self.window.discard_all_button.instate(["disabled"]))
        self.assertFalse(any(self.window.tree.item(row, "text").endswith(" *")
                             for row in self.window.tree.get_children()))

    def test_copy_to_missing_side_and_save_all_removes_difference(self):
        write_text(self.right, "only-right.txt", "new contents\n")
        self.window.refresh_files()
        self.wait(lambda: "only-right.txt" in self.window.changes)
        self.assertEqual(self.window.changes["only-right.txt"], "Added")
        self.click_file("only-right.txt")
        editor = self.window.active_editor
        self.assertIsNone(editor.docs[0].raw)
        editor.chunk_action("copy", 1)
        self.assertFalse(os.path.exists(os.path.join(self.left, "only-right.txt")))
        self.press_save_all(editor.editors[0])
        self.assertEqual(self.contents(self.left, "only-right.txt"), "new contents\n")
        editor.back_button.invoke()
        self.wait(lambda: "only-right.txt" not in self.window.changes)

    def test_save_all_keeps_failed_buffer_dirty_and_saves_other_files(self):
        self.click_file("one.txt")
        one = self.window.active_editor
        one.editors[0].insert("1.0", "unsaved ")
        one.back_button.invoke()
        self.click_file("two.txt")
        two = self.window.active_editor
        two.editors[0].insert("1.0", "saved ")
        write_text(self.left, "one.txt", "external\n")
        with patch("treeweld.gui.gui.messagebox.showerror") as error:
            self.press_save_all(two.editors[0])
            error.assert_called_once()
        two.back_button.invoke()
        self.assertEqual(self.contents(self.left, "one.txt"), "external\n")
        self.assertEqual(self.contents(self.left, "two.txt"), "saved left\n")
        self.assertIn("one.txt *", [self.window.tree.item(row, "text") for row in self.window.tree.get_children()])
