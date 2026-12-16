import json
import os
import tempfile
import unittest
from unittest.mock import patch

from treeweld.core.settings import load_theme, save_theme, settings_path


class SettingsTests(unittest.TestCase):
    def test_default_persists_and_override_is_only_for_this_run(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_CONFIG_HOME": directory}):
            path = os.path.join(directory, "treeweld", "settings.json")
            self.assertEqual(settings_path(), path)
            self.assertEqual(load_theme(), "dark")
            with open(path, encoding="utf-8") as file:
                self.assertEqual(json.load(file), {"ui": {"theme": "dark", "font_family": None, "font_size": None}})
            save_theme("light")
            self.assertEqual(load_theme(), "light")
            self.assertEqual(load_theme(override="dark"), "dark")
            self.assertEqual(load_theme(), "light")

    def test_editor_font_uses_foot_defaults_and_treeweld_overrides(self):
        from treeweld.core.settings import load_editor_font

        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_CONFIG_HOME": directory}):
            os.mkdir(os.path.join(directory, "foot"))
            with open(os.path.join(directory, "foot", "foot.ini"), "w", encoding="utf-8") as file:
                file.write("[main]\nfont=JetBrainsMonoNL Nerd Font:size=16, fallback:size=14\n")
            self.assertEqual(load_editor_font(), ("JetBrainsMonoNL Nerd Font", 16))
            os.makedirs(os.path.dirname(settings_path()))
            with open(settings_path(), "w", encoding="utf-8") as file:
                json.dump({"ui": {"font_family": "Liberation Mono", "font_size": 13}}, file)
            self.assertEqual(load_editor_font(), ("Liberation Mono", 13))

    def test_invalid_theme_falls_back_without_overwriting_other_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "settings.json")
            with open(path, "w", encoding="utf-8") as file:
                json.dump({"ui": {"theme": "invalid", "other": 42}}, file)
            self.assertEqual(load_theme(path=path), "dark")
            save_theme("light", path=path)
            with open(path, encoding="utf-8") as file:
                self.assertEqual(json.load(file), {"ui": {"theme": "light", "other": 42}})
