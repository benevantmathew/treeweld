"""Compare file contents by relative path, without following symlinks."""

import os
import stat
import subprocess


def _files(root):
    def fail(error):
        raise error

    result = {}
    for directory, folders, filenames in os.walk(root, onerror=fail):
        folders[:] = [name for name in folders if name != ".git"
                      and not os.path.islink(os.path.join(directory, name))]
        for name in filenames:
            if name == ".git":
                continue
            path = os.path.join(directory, name)
            info = os.lstat(path)
            if stat.S_ISREG(info.st_mode):
                result[os.path.relpath(path, root)] = info.st_size
    return result


def _same_contents(left, right):
    with open(left, "rb") as first, open(right, "rb") as second:
        while block := first.read(128 * 1024):
            if block != second.read(len(block)):
                return False
        return second.read(1) == b""


def _ignored_paths(root, files):
    if not files:
        return set()
    paths = b"".join(os.fsencode(name) + b"\0" for name in files)
    try:
        result = subprocess.run(["git", "-C", root, "check-ignore", "-z", "--stdin"],
                                input=paths, capture_output=True, check=False)
    except OSError:
        return set()
    if result.returncode != 0:
        return set()  # No matches, no Git repository, or unavailable rules.
    return {os.fsdecode(name) for name in result.stdout.split(b"\0") if name}


def scan_folders(left, right, *, hide_ignored=False):
    for folder in (left, right):
        if not os.path.isdir(folder):
            raise OSError(f"Not a directory: {folder}")
    a, b = _files(left), _files(right)
    hidden = set()
    if hide_ignored:
        left_ignored, right_ignored = _ignored_paths(left, a), _ignored_paths(right, b)
        # Hide only when every existing copy is ignored, never a tracked counterpart.
        hidden = (left_ignored - b.keys()) | (right_ignored - a.keys()) | (left_ignored & right_ignored)
    changes = []
    for name in sorted((a.keys() | b.keys()) - hidden, key=lambda name: (name.casefold(), name)):
        if name not in a:
            status = "Added"
        elif name not in b:
            status = "Deleted"
        elif a[name] != b[name] or not _same_contents(os.path.join(left, name), os.path.join(right, name)):
            status = "Modified"
        else:
            continue
        changes.append((name, status))
    return changes


def folder_target(root, relative, *, make_parents=False):
    """Resolve an in-root regular file or a missing destination."""
    parts = relative.split(os.sep)
    if os.path.isabs(relative) or any(part in ("", ".", "..", ".git") for part in parts):
        raise ValueError(f"Invalid relative filename: {relative!r}")
    if os.path.realpath(root) != root or not os.path.isdir(root):
        raise OSError(f"Folder was moved or replaced: {root}")
    parent = root
    for part in parts[:-1]:
        parent = os.path.join(parent, part)
        if not os.path.lexists(parent) and make_parents:
            os.mkdir(parent)
        if os.path.lexists(parent) and (os.path.islink(parent) or not os.path.isdir(parent)):
            raise OSError(f"Not a regular folder: {parent}")
    target = os.path.join(parent, parts[-1])
    if os.path.lexists(target) and not stat.S_ISREG(os.lstat(target).st_mode):
        raise OSError(f"Not a regular file: {target}")
    return target
