from contextlib import redirect_stdout
import io
import os
import tempfile
import unittest
from unittest.mock import patch

from treeweld.main import main


class CliTests(unittest.TestCase):
    def test_release_metadata_flags_exit_before_opening_gui(self):
        from treeweld.version import __author__, __email__, __release_date__

        for flag, value in (("--author", __author__), ("--email", __email__),
                            ("--release-date", __release_date__), ("--date", __release_date__)):
            output = io.StringIO()
            with self.subTest(flag=flag), redirect_stdout(output), patch("tkinter.Tk") as root:
                with self.assertRaises(SystemExit) as exc:
                    main([flag])
                self.assertEqual(exc.exception.code, 0)
                self.assertEqual(output.getvalue(), value + "\n")
                root.assert_not_called()

    def test_folder_arguments_and_zenity_route_use_one_window(self):
        with tempfile.TemporaryDirectory() as directory:
            folders = [os.path.join(directory, name) for name in ("first", "second")]
            for folder in folders:
                os.mkdir(folder)
            with patch("tkinter.Tk") as make_root, patch("treeweld.gui.folder_window.FolderWindow") as window, \
                 patch("treeweld.main.load_theme", return_value="dark"), \
                 patch("treeweld.gui.file_picker.pick_folder", side_effect=folders) as picker:
                self.assertEqual(main(folders), 0)
                window.assert_called_once_with(make_root.return_value, tuple(folders), theme="dark")
                picker.assert_not_called()
                window.reset_mock()
                self.assertEqual(main(["--folders"]), 0)
                window.assert_called_once_with(make_root.return_value, tuple(folders), theme="dark")
                self.assertEqual(picker.call_count, 2)

    def test_worktree_mode_uses_repository_root_and_schedules_startup(self):
        from test_git_worktree import make_repo

        with tempfile.TemporaryDirectory() as directory:
            repo = make_repo(os.path.join(directory, "repo with spaces"))
            nested = os.path.join(repo, "nested")
            os.mkdir(nested)
            for flag in ("--worktree", "--wt"):
                with (self.subTest(flag=flag), patch("tkinter.Tk") as make_root,
                      patch("treeweld.gui.folder_window.FolderWindow") as window,
                      patch("treeweld.main.load_theme", return_value="dark")):
                    self.assertEqual(main([flag, nested]), 0)
                    window.assert_called_once_with(make_root.return_value, (repo, None), theme="dark")
                    make_root.return_value.after_idle.assert_called_once_with(window.return_value.start_worktree_comparison)

    def test_cancel_folder_picker_exits_without_comparison(self):
        with patch("tkinter.Tk") as make_root, patch("treeweld.gui.folder_window.FolderWindow") as window, \
             patch("treeweld.gui.file_picker.pick_folder", return_value="") as picker:
            self.assertEqual(main(["--folders"]), 0)
            picker.assert_called_once()
            window.assert_not_called()
            make_root.return_value.destroy.assert_called_once()
