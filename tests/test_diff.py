import os
import tempfile
import unittest

from treeweld.core.diff import compare
from treeweld.core.document import Document


class DiffTests(unittest.TestCase):
    def test_numbered_chunks_and_gaps(self):
        diff = compare('same\nold\nshared\ntail\n', 'same\nnew\nextra\nshared\n')
        self.assertEqual([h.number for h in diff.chunks], [1, 2])
        self.assertEqual(diff.chunks[0].ranges, ((1, 2), (1, 3)))
        self.assertEqual(diff.gaps[0], {2: 1})
        self.assertEqual(diff.gaps[1], {4: 1})

    def test_copy_replaces_chunk_in_either_direction_and_keeps_other_changes(self):
        diff = compare('head\nleft\ncommon\nend', 'head\nright\ncommon\nother')
        self.assertEqual(diff.copy(1, 0), 'head\nleft\ncommon\nother')
        self.assertEqual(diff.copy(1, 1), 'head\nright\ncommon\nend')
        self.assertEqual(diff.remove(1, 0), 'head\ncommon\nend')

    def test_newline_only_changes_and_empty_destinations(self):
        for left, right in [('', 'alpha\n'), ('alpha', 'alpha\n'), ('alpha\n', ''), ('one\ntwo', 'one')]:
            with self.subTest(left=left, right=right):
                diff = compare(left, right)
                self.assertEqual(len(diff.chunks), 1)
                self.assertEqual(diff.copy(1, 0), left)
                self.assertEqual(diff.copy(1, 1), right)


class DocumentTests(unittest.TestCase):
    def test_save_preserves_bom_crlf_and_checks_external_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, 'source.txt')
            with open(path, 'wb') as file:
                file.write(b'\xef\xbb\xbfhello\r\nthere')
            doc = Document.read(path)
            self.assertEqual(doc.text, 'hello\nthere')
            doc.save('one\ntwo\n')
            with open(path, 'rb') as file:
                self.assertEqual(file.read(), b'\xef\xbb\xbfone\r\ntwo\r\n')
            with open(path, 'wb') as file:
                file.write(b'external edit')
            with self.assertRaisesRegex(OSError, 'changed on disk'):
                doc.save('do not overwrite')
            with open(path, 'rb') as file:
                self.assertEqual(file.read(), b'external edit')
