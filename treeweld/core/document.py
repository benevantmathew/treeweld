"""Read and explicitly save UTF-8 text files."""

import codecs
import os
import stat
import tempfile
from dataclasses import dataclass

from treeweld.core.folder_diff import folder_target


@dataclass
class Document:
    path: str
    text: str
    raw: bytes | None
    newline: str
    encoding: str
    folder: str | None = None
    relative: str | None = None

    @classmethod
    def from_folder(cls, root, relative):
        root = os.path.realpath(root)
        path = folder_target(root, relative)
        if os.path.isfile(path):
            doc = cls.read(path)
            doc.folder, doc.relative = root, relative
            return doc
        return cls(path, "", None, "\n", "utf-8", root, relative)

    @classmethod
    def read(cls, path):
        path = os.path.realpath(path)
        if not os.path.isfile(path):
            raise OSError(f"Not a regular file: {path}")
        with open(path, "rb") as file:
            raw = file.read()
        encoding = "utf-8-sig" if raw.startswith(codecs.BOM_UTF8) else "utf-8"
        try:
            text = raw.decode(encoding)
        except UnicodeDecodeError as exc:
            raise ValueError(f"Not a UTF-8 text file: {path}") from exc
        if "\0" in text:
            raise ValueError(f"Not a text file (contains NUL bytes): {path}")
        endings = (text.count("\r\n"), text.count("\n") - text.count("\r\n"),
                   text.count("\r") - text.count("\r\n"))
        newline = max(zip(endings, ("\r\n", "\n", "\r")))[1] if any(endings) else "\n"
        return cls(path, text.replace("\r\n", "\n").replace("\r", "\n"), raw, newline, encoding)

    def save(self, text):
        if text == self.text and self.raw is not None:
            return
        if self.folder is not None and self.relative is not None:
            folder_target(self.folder, self.relative, make_parents=self.raw is None)
        raw = text.replace("\n", self.newline).encode(self.encoding)
        missing = self.raw is None
        mode = None
        if missing:
            if os.path.lexists(self.path):
                raise OSError(f"File was created on disk; not overwritten: {self.path}")
        else:
            if not stat.S_ISREG(os.lstat(self.path).st_mode):
                raise OSError(f"File was replaced on disk: {self.path}")
            with open(self.path, "rb") as file:
                if file.read() != self.raw:
                    raise OSError(f"File changed on disk; not overwritten: {self.path}")
                mode = stat.S_IMODE(os.fstat(file.fileno()).st_mode)
        fd, temporary = tempfile.mkstemp(prefix=".treeweld-", dir=os.path.dirname(self.path))
        try:
            with os.fdopen(fd, "wb") as file:
                file.write(raw)
                file.flush()
                if mode is not None:
                    os.fchmod(file.fileno(), mode)
                os.fsync(file.fileno())
            if missing:
                # Publish the complete file without replacing a destination created in the meantime.
                os.link(temporary, self.path)
            else:
                os.replace(temporary, self.path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        self.raw, self.text = raw, text
