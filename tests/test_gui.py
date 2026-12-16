import os
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch

from treeweld.core.document import Document
from treeweld.gui.gui import DiffWindow


class WindowTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(self.root.destroy)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.paths = tuple(os.path.join(directory.name, name) for name in ('left.txt', 'right.txt'))
        for path, value in zip(self.paths, ('header\nleft\ncommon\nfooter\n', 'header\nright\nextra\ncommon\nfooter\n')):
            with open(path, 'w', encoding='utf-8') as file:
                file.write(value)
        self.app = DiffWindow(self.root, tuple(Document.read(path) for path in self.paths))
        self.root.update()

    def test_clicking_text_selects_chunk_and_copy_updates_total(self):
        left, right = self.app.editors
        for editor, text in ((left, "header\nleft one\ncommon\nleft two\nfooter\n"),
                             (right, "header\nright one\ncommon\nright two\nfooter\n")):
            editor.replace("1.0", "end-1c", text)
        self.app.refresh()
        self.root.update()
        self.assertEqual(self.app.chunk_count.get(), "2")
        toolbar = self.app.spinner.master.pack_slaves()
        slash, total = toolbar[toolbar.index(self.app.spinner) + 1:][:2]
        self.assertEqual(slash.cget("text"), "/")
        self.assertEqual(total.cget("textvariable"), str(self.app.chunk_count))
        for editor, index, chunk in ((left, "4.2", "2"), (right, "2.2", "1")):
            x, y, _, height = editor.bbox(index)
            editor.event_generate("<Button-1>", x=x, y=y + height // 2)
            editor.event_generate("<ButtonRelease-1>", x=x, y=y + height // 2)
            self.root.update()
            self.assertEqual(editor.index("insert"), index)
            self.assertEqual(self.app.number.get(), chunk)
        self.app.chunk_action("copy", 1)
        self.assertEqual(self.app.chunk_count.get(), "1")
        self.app.chunk_action("copy", 1)
        self.assertEqual(self.app.chunk_count.get(), "0")
        self.assertEqual(self.app.number.get(), "")

    def test_discard_only_restores_the_selected_panes_last_saved_text(self):
        left, right = self.app.editors
        button = self.app.discard_buttons[0]
        self.assertTrue(button.instate(["disabled"]))
        left.insert("1.0", "saved ")
        self.assertTrue(self.app.save(0))
        saved = self.app.texts()[0]
        left.insert("1.0", "draft ")
        right.insert("1.0", "other draft ")
        self.root.update()
        self.assertFalse(button.instate(["disabled"]))
        with patch("treeweld.gui.gui.messagebox.askyesno", side_effect=[False, True]):
            button.invoke()
            self.assertEqual(self.app.texts()[0], "draft " + saved)
            button.invoke()
        self.assertEqual(self.app.texts()[0], saved)
        self.assertTrue(self.app.texts()[1].startswith("other draft "))
        self.assertTrue(button.instate(["disabled"]))
        with open(self.paths[0], encoding="utf-8") as stream:
            self.assertEqual(stream.read(), saved)
        self.press(left, "<Control-z>")
        self.assertEqual(self.app.texts()[0], "draft " + saved)

    def test_copy_arrow_buttons_show_tooltips_and_copy_in_each_direction(self):
        buttons = {button.cget("text"): button for button in self.app.buttons}
        for arrow, label, destination in (("←", "Copy to Left", 0), ("→", "Copy to Right", 1)):
            with self.subTest(arrow=arrow):
                button = buttons[arrow]
                button.event_generate("<Enter>")
                ready = tk.BooleanVar(self.root, False)
                self.root.after(500, ready.set, True)
                self.root.wait_variable(ready)
                popup, = button.winfo_children()
                self.assertEqual(popup.winfo_children()[0].cget("text"), label)
                button.event_generate("<Leave>")
                self.assertFalse(button.winfo_children())
                button.invoke()
                self.root.update()
                self.assertEqual(self.app.texts()[destination], self.app.texts()[1 - destination])
                self.app.editors[destination].edit_undo()
                self.root.update()

    def test_theme_toggle_recolors_editors_without_losing_unsaved_changes(self):
        from treeweld.core.settings import load_theme
        from treeweld.gui.theme import PALETTES

        path = os.path.join(os.path.dirname(self.paths[0]), "settings.json")
        self.app.settings_file = path
        self.app.editors[0].insert("1.0", "unsaved\n")
        value = self.app.texts()[0]
        self.app.theme_button.invoke()
        self.root.update()
        self.assertEqual(load_theme(path=path), "light")
        self.assertEqual(self.app.editors[0].cget("background"), PALETTES["light"]["editor"])
        self.assertEqual(self.app.editors[0].tag_cget("change", "background"), PALETTES["light"]["removed"])
        self.assertEqual(self.app.texts()[0], value)
        self.app.editors[0].edit_undo()
        self.assertNotEqual(self.app.texts()[0], value)

    def press(self, widget, key):
        widget.focus_force()
        self.root.update()
        widget.event_generate(key)
        self.root.update()

    def test_font_shortcuts_resize_both_panes_and_keep_alignment(self):
        left, right = self.app.editors
        original = self.app.font.cget("size")
        self.press(left, "<Control-equal>")
        self.assertEqual(self.app.font.cget("size"), original + 1)
        self.assertEqual(left.cget("font"), right.cget("font"))
        self.assertEqual(left.bbox("3.0")[1], right.bbox("4.0")[1])
        self.press(right, "<Control-minus>")
        self.assertEqual(self.app.font.cget("size"), original)
        self.press(right, "<Control-plus>")
        self.assertEqual(self.app.font.cget("size"), original + 1)

    def test_zoom_reset_restores_configured_size_without_writing_settings(self):
        path = os.path.join(os.path.dirname(self.paths[0]), "settings.json")
        config = b'{"ui":{"font_size":23}}\n'
        with open(path, "wb") as stream:
            stream.write(config)
        window = tk.Toplevel(self.root)
        window.update()
        app = DiffWindow(window, tuple(Document.read(path) for path in self.paths), settings_file=path)
        self.assertEqual(app.font.cget("size"), 23)
        self.press(app.editors[0], "<Control-equal>")
        self.assertEqual(app.font.cget("size"), 24)
        with open(path, "rb") as stream:
            self.assertEqual(stream.read(), config)
        self.press(app.editors[1], "<Control-0>")
        self.assertEqual(app.font.cget("size"), 23)
        with open(path, "rb") as stream:
            self.assertEqual(stream.read(), config)

    def test_control_s_saves_only_the_focused_pane(self):
        left, right = self.app.editors
        left.insert("1.0", "left edit\n")
        right.insert("1.0", "right edit\n")
        self.press(right, "<Control-s>")
        with open(self.paths[0], encoding="utf-8") as file:
            self.assertFalse(file.read().startswith("left edit"))
        with open(self.paths[1], encoding="utf-8") as file:
            self.assertTrue(file.read().startswith("right edit"))
        self.press(left, "<Control-s>")
        with open(self.paths[0], encoding="utf-8") as file:
            self.assertTrue(file.read().startswith("left edit"))

    def test_undo_and_redo_shortcuts_work_per_pane(self):
        left, right = self.app.editors
        original = self.app.texts()
        left.insert("1.0", "left edit\n")
        right.insert("1.0", "right edit\n")
        edited = self.app.texts()
        self.press(right, "<Control-z>")
        self.assertEqual(self.app.texts(), (edited[0], original[1]))
        self.press(right, "<Control-y>")
        self.assertEqual(self.app.texts(), edited)
        self.press(left, "<Control-z>")
        self.assertEqual(self.app.texts(), (original[0], edited[1]))
        self.press(left, "<Control-Shift-Z>")
        self.assertEqual(self.app.texts(), edited)

    def test_copy_shortcut_then_undo_and_redo_target_destination(self):
        left, right = self.app.editors
        original = self.app.texts()
        self.press(left, "<Alt-Right>")
        self.assertEqual(self.app.texts(), (original[0], original[0]))
        self.assertEqual(self.root.focus_get(), right)
        right.event_generate("<Control-z>")
        self.root.update()
        self.assertEqual(self.app.texts(), original)
        self.assertEqual(len(self.app.diff.chunks), 1)
        right.event_generate("<Control-Shift-Z>")
        self.root.update()
        self.assertEqual(self.app.texts(), (original[0], original[0]))
        self.assertEqual(len(self.app.diff.chunks), 0)

    def test_editable_and_aligned_panes(self):
        left, right = self.app.editors
        self.assertEqual(left.bbox('3.0')[1], right.bbox('4.0')[1])
        for editor in (left, right):
            editor.insert('1.0', 'typed\n')
        self.app.refresh()
        self.assertTrue(all(text.startswith('typed\n') for text in self.app.texts()))

    def test_vertical_scroll_stays_linked_after_large_insertions(self):
        common = "\n".join(f"line {number:03}" for number in range(150))
        for side, editor in enumerate(self.app.editors):
            editor.replace("1.0", "end-1c", ("added\n" * 20 if side else "") + common)
        self.app.refresh()
        self.root.update()
        left, right = self.app.editors
        right.yview_moveto(0.55)
        self.root.update()
        self.assertAlmostEqual(left.yview()[0], right.yview()[0], places=3)
        left_row = int(left.index("@10,50").split(".")[0])
        right_row = int(right.index("@10,50").split(".")[0])
        self.assertEqual(right_row - left_row, 20)

    def test_copy_preserves_final_newline_and_empty_file(self):
        for left, right in (("hello\n", "hello"), ("hello", "hello\n"), ("", "new\n"), ("new\n", "")):
            for source in (0, 1):
                with self.subTest(left=left, right=right, source=source):
                    for editor, value in zip(self.app.editors, (left, right)):
                        editor.replace("1.0", "end-1c", value)
                    self.app.refresh()
                    self.app.number.set("1")
                    self.app.chunk_action("copy", source)
                    value = (left, right)[source]
                    self.assertEqual(self.app.texts(), (value, value))

    def test_numbered_chunk_copy_undo_and_save(self):
        self.app.number.set('1')
        self.app.chunk_action('copy', 0)
        self.assertEqual(self.app.texts()[1], 'header\nleft\ncommon\nfooter\n')
        self.assertEqual(len(self.app.diff.chunks), 0)
        self.app.editors[1].edit_undo()
        self.app.refresh()
        self.assertEqual(len(self.app.diff.chunks), 1)
        self.app.number.set('1')
        self.app.chunk_action('remove', 0)
        with open(self.paths[0], encoding='utf-8') as file:
            self.assertIn('left', file.read())
        self.assertTrue(self.app.save(0))
        with open(self.paths[0], encoding='utf-8') as file:
            self.assertEqual(file.read(), 'header\ncommon\nfooter\n')
        with open(self.paths[1], encoding='utf-8') as file:
            self.assertIn('right\nextra', file.read())
