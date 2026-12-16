import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from treeweld.core.document import Document
from treeweld.core.folder_diff import scan_folders
from treeweld.gui.file_picker import pick_folder


def write_text(root, name, text):
    path = os.path.join(root, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as stream:
        stream.write(text)
    return path


class FolderTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.left, self.right = (os.path.join(workspace.name, name) for name in ("left", "right"))
        os.mkdir(self.left)
        os.mkdir(self.right)

    def test_lists_nested_changes_without_metadata_or_symlinks(self):
        for root, value in ((self.left, "old"), (self.right, "new")):
            write_text(root, "nested/file with spaces.txt", value)
            write_text(root, "same", "equal")
        added = write_text(self.right, "added.txt", "right")
        write_text(self.left, "deleted.txt", "left")
        write_text(self.left, ".git/config", "metadata")
        os.symlink(added, os.path.join(self.right, "linked"))
        if os.name != "nt":
            write_text(self.right, "tab\tname", "test")
        actual = dict(scan_folders(self.left, self.right))
        self.assertEqual(actual, {"added.txt": "Added", "deleted.txt": "Deleted",
                                  os.path.join("nested", "file with spaces.txt"): "Modified",
                                  **({"tab\tname": "Added"} if os.name != "nt" else {})})

    def test_hide_ignored_respects_nested_rules_and_keeps_tracked_counterpart(self):
        for root in (self.left, self.right):
            subprocess.run(["git", "-C", root, "init", "-q"], check=True)
            write_text(root, ".gitignore", "*.cache\n")
            write_text(root, "nested/.gitignore", "!keep.cache\n")
        for root, value in ((self.left, "old"), (self.right, "new")):
            for name in ("scratch\tname.cache", "tracked.cache", "nested/keep.cache"):
                write_text(root, name, value)
        subprocess.run(["git", "-C", self.left, "add", "-f", "tracked.cache"], check=True)
        write_text(self.right, "right-only.cache", "new")
        self.assertIn("scratch\tname.cache", dict(scan_folders(self.left, self.right)))
        self.assertEqual(dict(scan_folders(self.left, self.right, hide_ignored=True)),
                         {"tracked.cache": "Modified", os.path.join("nested", "keep.cache"): "Modified"})

    def test_missing_file_created_only_on_save_and_never_overwrites(self):
        name = os.path.join("nested", "new.txt")
        document = Document.from_folder(self.right, name)
        path = os.path.join(self.right, name)
        self.assertFalse(os.path.exists(path))
        document.save("new file\n")
        with open(path, encoding="utf-8") as stream:
            self.assertEqual(stream.read(), "new file\n")
        document = Document.from_folder(self.right, "collision.txt")
        original = write_text(self.right, "collision.txt", "outside edit")
        with self.assertRaises(OSError):
            document.save("do not overwrite")
        with open(original, encoding="utf-8") as stream:
            self.assertEqual(stream.read(), "outside edit")

    def test_missing_parent_cannot_be_replaced_with_symlink(self):
        document = Document.from_folder(self.right, os.path.join("nested", "new.txt"))
        os.symlink(self.left, os.path.join(self.right, "nested"))
        with self.assertRaises(OSError):
            document.save("do not write outside the root")
        self.assertFalse(os.path.lexists(os.path.join(self.left, "new.txt")))

    def test_picker_cancel_does_not_fall_through_to_tk(self):
        with patch("treeweld.gui.file_picker.shutil.which", return_value="/bin/zenity"), \
             patch("treeweld.gui.file_picker.subprocess.run") as run, \
             patch("treeweld.gui.file_picker.filedialog.askdirectory") as fallback:
            run.return_value.returncode = 1
            self.assertEqual(pick_folder("Select left"), "")
            self.assertIn("--directory", run.call_args.args[0])
            fallback.assert_not_called()
            run.return_value.returncode = 0
            run.return_value.stdout = os.fsencode(self.left + " \n")
            self.assertEqual(pick_folder("Select left"), self.left + " ")
