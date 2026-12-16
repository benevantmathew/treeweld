"""Line-level comparison and numbered chunk operations."""

from dataclasses import dataclass
from difflib import SequenceMatcher


@dataclass(frozen=True)
class Chunk:
    number: int
    ranges: tuple[tuple[int, int], tuple[int, int]]


@dataclass
class Comparison:
    lines: tuple[list[str], list[str]]
    chunks: list[Chunk]
    gaps: tuple[dict[int, int], dict[int, int]]

    def _replace(self, number, side, replacement):
        if not 1 <= number <= len(self.chunks):
            raise ValueError("Chunk number is out of range")
        start, stop = self.chunks[number - 1].ranges[side]
        lines = self.lines[side]
        return "\n".join(lines[:start] + replacement + lines[stop:])

    def copy(self, number, source):
        if not 1 <= number <= len(self.chunks):
            raise ValueError("Chunk number is out of range")
        start, stop = self.chunks[number - 1].ranges[source]
        return self._replace(number, 1 - source, self.lines[source][start:stop])

    def remove(self, number, side):
        return self._replace(number, side, [])


def compare(left, right):
    # Keep the final empty row, so a missing trailing newline is a real difference.
    lines = left.split("\n"), right.split("\n")
    chunks = []
    gaps = {}, {}
    for kind, a, b, c, d in SequenceMatcher(None, *lines).get_opcodes():
        if kind == "equal":
            continue
        chunks.append(Chunk(len(chunks) + 1, ((a, b), (c, d))))
        difference = (b - a) - (d - c)
        if difference > 0:
            gaps[1][d] = difference
        elif difference < 0:
            gaps[0][b] = -difference
    return Comparison(lines, chunks, gaps)
