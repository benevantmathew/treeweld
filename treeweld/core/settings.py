"""Persistent UI preferences and per-run theme overrides."""

import json
import os
import tempfile

DEFAULT_THEME = "dark"
THEMES = ("dark", "light")
DEFAULT_FONT_SIZE = 11
MIN_FONT_SIZE, MAX_FONT_SIZE = 6, 72


def _config_home():
    base = os.environ.get("XDG_CONFIG_HOME")
    if not base or not os.path.isabs(base):
        base = os.path.join(os.path.expanduser("~"), ".config")
    return base


def settings_path():
    return os.path.join(_config_home(), "treeweld", "settings.json")


def _font_size(value):
    try:
        size = round(float(value))
    except (ValueError, TypeError, OverflowError):
        return None
    return size if MIN_FONT_SIZE <= size <= MAX_FONT_SIZE else None


def _foot_font():
    """Read the primary font from the user's Foot [main] section."""
    path = os.path.join(_config_home(), "foot", "foot.ini")
    section = "main"
    pattern = ""
    try:
        with open(path, encoding="utf-8") as stream:
            for line in stream:
                line = line.split("#", 1)[0].strip()
                if line.startswith("[") and line.endswith("]"):
                    section = line[1:-1].strip().lower()
                if section == "main":
                    key, _, value = line.partition("=")
                    if key.strip() == "font":
                        pattern = value.split(",", 1)[0].strip()
    except (OSError, UnicodeError):
        pass
    family, *attributes = pattern.split(":")
    size = next((_font_size(value) for key, _, value in
                 (attribute.partition("=") for attribute in attributes) if key.strip() == "size"), None)
    return family.strip() or None, size


def load_editor_font(path=None):
    try:
        ui = _read(path or settings_path()).get("ui")
    except OSError:
        ui = None
    ui = ui if isinstance(ui, dict) else {}
    family, size = _foot_font()
    override = ui.get("font_family")
    if isinstance(override, str) and override.strip():
        family = override.strip()
    return family, _font_size(ui.get("font_size")) or size or DEFAULT_FONT_SIZE


def _read(path):
    try:
        with open(path, encoding="utf-8") as stream:
            data = json.load(stream)
    except (ValueError, FileNotFoundError):
        return {}
    return data if isinstance(data, dict) else {}


def load_theme(path=None, override=None):
    path = os.path.abspath(path or settings_path())
    try:
        data = _read(path)
        if not os.path.exists(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "x", encoding="utf-8") as stream:
                json.dump({"ui": {"theme": DEFAULT_THEME, "font_family": None, "font_size": None}},
                          stream, indent=4)
                stream.write("\n")
    except OSError:
        # A read-only home should not prevent opening the editor.
        data = {}
    ui = data.get("ui")
    chosen = override if override in THEMES else (ui.get("theme") if isinstance(ui, dict) else None)
    return chosen if chosen in THEMES else DEFAULT_THEME


def save_theme(theme, path=None):
    if theme not in THEMES:
        raise ValueError(f"Unknown theme: {theme}")
    path = os.path.abspath(path or settings_path())
    data = _read(path)
    ui = data.get("ui")
    data["ui"] = {**(ui if isinstance(ui, dict) else {}), "theme": theme}
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".settings-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, indent=4)
            stream.write("\n")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
