"""Fictional local exports with the document and renderer interfaces stubbed."""

from contextlib import chdir, contextmanager
from copy import deepcopy
from hashlib import sha256
from html import unescape
from io import BytesIO
import json
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from xml.sax.saxutils import escape
from zipfile import ZipFile

import jobhawk
from jobhawk import cv_export, localfiles, reports, resume


DOCUMENT = {
    "version": 1,
    "header": ["Mira Quill", "mira@example.test | Montréal"],
    "sections": [
        {"heading": "Experience", "lines": ["Builder, Paper Kite", '- Built "A&B" <kits> for $5.']},
        {"heading": "Skills", "lines": [r"C++, C# and R\D"]},
    ],
}
TEXT = ('Mira Quill\nmira@example.test | Montréal\nExperience\nBuilder, Paper Kite\n'
        '- Built "A&B" <kits> for $5.\nSkills\nC++, C# and R\\D\n')


def lines(document):
    result = list(document["header"])
    for section in document["sections"]:
        result.extend([section["heading"], *section["lines"]])
    return result


def word(text):
    paragraphs = "".join(f"<w:p><w:r><w:t>{escape(line)}</w:t></w:r></w:p>" for line in text.splitlines())
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml",
                         '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                         f'<w:body>{paragraphs}</w:body></w:document>')
    return buffer.getvalue()


@contextmanager
def creation(**options):
    """Watch the private file creation without intercepting parent directory opens."""
    if os.name == "nt":
        with patch.object(reports, "_private", wraps=reports._private, **options) as create:
            yield create
        return
    original = os.open
    create = Mock(wraps=original, **options)

    def observe(path, flags, *args, **kwargs):
        opener = create if flags & os.O_CREAT else original
        return opener(path, flags, *args, **kwargs)

    with patch.object(os, "open", observe):
        yield create


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.document = deepcopy(DOCUMENT)
        self.lines = Mock(side_effect=lines)
        self.render = Mock(side_effect=AssertionError("Unexpected rendering"))
        self.enterContext(patch.object(jobhawk, "cv", SimpleNamespace(lines=self.lines), create=True))
        self.enterContext(patch.object(jobhawk, "cv_render", SimpleNamespace(render=self.render), create=True))

    def check_output(self, path, expected, pages=None):
        result = cv_export.export(self.document, "compact", path)
        self.assertEqual(path.read_bytes(), expected)
        self.assertEqual(result, {"format": path.suffix[1:].lower(), "pages": pages, "verified": True,
                                  "version": sha256(expected).hexdigest()[:10]})
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def refused(self, path, error=(ValueError, OSError), style="classic"):
        with self.assertRaises(error) as caught:
            cv_export.export(self.document, style, path)
        for token in ("Mira", "private", "example.test", str(self.root)):
            self.assertNotIn(token, str(caught.exception))

    def test_json_and_text_roundtrip_exactly_without_mutating_the_document(self):
        editable = self.root / "private.JSON"
        plain = self.root / "private.txt"
        with creation() as opener:
            self.check_output(editable, (json.dumps(DOCUMENT, ensure_ascii=False, indent=2) + "\n").encode())
            self.check_output(plain, TEXT.encode())
            self.assertEqual(opener.call_count, 2)
            if os.name == "posix":
                for call in opener.call_args_list:
                    name, flags, mode = call.args
                    self.assertEqual(Path(name).parent, Path("."))
                    self.assertIsNotNone(call.kwargs.get("dir_fd"))
                    self.assertTrue(flags & os.O_EXCL)
                    self.assertEqual(mode, 0o600)
        self.lines.assert_called_with(DOCUMENT)
        self.assertEqual(json.loads(editable.read_bytes()), DOCUMENT)
        self.assertEqual(resume.read_resume(plain), TEXT.rstrip())
        self.assertEqual(self.document, DOCUMENT)
        self.assertEqual(set(self.root.iterdir()), {plain, editable})

    def test_json_limit_counts_exact_utf8_bytes_including_formatting(self):
        header = self.document["header"]
        header.append("")
        remaining = 512 * 1024 - len((json.dumps(self.document, ensure_ascii=False, indent=2) + "\n").encode())
        header[-1] = "字" * (remaining // 3) + "x" * (remaining % 3)
        path = self.root / "limit.json"
        cv_export.export(self.document, "classic", path)
        self.assertEqual(path.stat().st_size, 512 * 1024)
        self.assertEqual(json.loads(path.read_bytes()), self.document)
        header[-1] += "x"
        with creation() as opener:
            self.refused(self.root / "private.json", ValueError)
            opener.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [path])

    def test_markdown_literal_headings_text_and_link_syntax(self):
        self.document["header"][0] = "Mira [Q](javascript:run) <img src=x>"
        self.document["sections"][1]["heading"] = "# <script> &lt; ![kit][1]"
        self.document["sections"][1]["lines"] += [
            "[1]: https://example.test", "www.example.test", r"\* _a_ | ~~~", "![a](//example.test/x)",
        ]
        path = self.root / "private.md"
        result = cv_export.export(self.document, "classic", path)
        data = path.read_bytes()
        self.assertEqual(result, dict(format="md", pages=None, verified=True, version=sha256(data).hexdigest()[:10]))
        markdown = data.decode()
        self.assertTrue(markdown.startswith("# Mira "))
        self.assertIn("\n## Experience\n", markdown)
        for syntax in ("<", "[", "![", "https:", "javascript:", "www.", "mira@", "~~~", "_a_"):
            self.assertNotIn(syntax, markdown)
        visible = [unescape(row.removeprefix("## ").removeprefix("# ").rstrip())
                   for row in markdown.splitlines() if row]
        self.assertEqual(visible, lines(self.document))

    def test_markdown_nested_bullets_are_paragraphs_outside_indented_code(self):
        self.document["header"] = ["Mira", "    C#"]
        self.document["sections"] = [{"heading": "Skills", "lines": ["- Tools", "    - C++", "        - C#"]}]
        path = self.root / "nested.md"
        cv_export.export(self.document, "classic", path)
        # Check the raw block starts before decoding any inline references.
        blocks = path.read_text(encoding="utf-8").removesuffix("\n").split("\n\n")
        indent = "&#32;" * 4
        self.assertEqual(blocks, ["# Mira", indent + "C&#35;", "## Skills", "&#45; Tools",
                                  indent + "&#45; C&#43;&#43;", indent * 2 + "&#45; C&#35;"])

    def test_binary_outputs_use_renderer_style_and_exact_bytes(self):
        self.render.side_effect = None
        for fmt, data, pages in (("docx", word(TEXT), None), ("pdf", b"%PDF-1.7\nfictional", 2)):
            self.render.return_value = data, dict(format=fmt, verified=True, pages=pages, extra="private")
            self.check_output(self.root / ("private." + fmt), data, pages)
            self.render.assert_called_with(DOCUMENT, "compact", fmt)
        self.assertEqual(self.document, DOCUMENT)

    def test_renderer_and_word_readback_fail_before_staging(self):
        pdf = dict(format="pdf", verified=True, pages=1)
        docx = dict(format="docx", verified=True, pages=None)
        data = b"%PDF-1.7\nfictional"
        self.render.side_effect = None
        cases = [
            ("docx", word(TEXT.replace("Kite", "Boat")), docx), ("docx", b"PK\x03\x04", docx),
            ("docx", word(TEXT), dict(docx, pages=1)), ("pdf", b"", pdf), ("pdf", b"private", pdf),
            ("pdf", data, docx), ("pdf", data, dict(pdf, verified=False)), ("pdf", data, {}),
            ("pdf", data, dict(pdf, pages=True)), ("pdf", data, dict(pdf, pages=0)),
            ("pdf", data, dict(pdf, pages=resume._MAX_PAGES + 1)),
        ]
        with creation() as opener:
            for fmt, content, details in cases:
                with self.subTest(fmt=fmt):
                    self.render.return_value = content, details
                    self.refused(self.root / ("private." + fmt), ValueError)
            for error in (ImportError, ValueError):
                self.render.side_effect = error("private Mira")
                self.refused(self.root / "private.pdf", error)
            opener.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_output_bounds_apply_before_publication(self):
        self.render.side_effect = None
        with creation() as opener:
            with patch.object(resume, "_MAX_FILE", 10):
                for fmt, data, pages in (("docx", word(TEXT), None), ("pdf", b"%PDF-1.7\nfictional", 1)):
                    self.render.return_value = data, dict(format=fmt, verified=True, pages=pages)
                    self.refused(self.root / ("private." + fmt), ValueError)
            with patch.object(resume, "_MAX_TEXT", 10):
                self.render.return_value = word(TEXT), dict(format="docx", verified=True, pages=None)
                for fmt in ("docx", "md", "txt"):
                    self.refused(self.root / ("private." + fmt), ValueError)
            opener.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_explicit_safe_path_supported_format_and_style_only(self):
        for name in ("private", ".txt", "private.rtf", "private.doc", "private.md.exe", "private.txt "):
            self.refused(self.root / name, ValueError)
        self.refused("private.txt", ValueError)
        self.refused(self.root / "private.txt", ValueError, style="private")
        self.refused(self.root / "missing" / "private.txt")
        self.refused(self.root / ".." / self.root.name / "private.txt")
        with patch.object(localfiles, "safe_path", return_value=False) as safe:
            self.refused(self.root / "private.txt", ValueError)
            safe.assert_called()
        if os.name == "nt":
            for name in ("private:data.txt", "NUL.txt", "aux/private.txt"):
                self.refused(self.root / name, ValueError)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_state_directories_refused_even_with_nested_or_relative_paths(self):
        for name in (".JobHawk", ".jobbird"):
            folder = self.root / name / "nested"
            folder.mkdir(parents=True)
            self.refused(folder / "private.json", ValueError)
            with chdir(folder):
                self.refused(Path("private.txt"), ValueError)
            self.assertEqual(list(folder.iterdir()), [])
        with chdir(self.root):
            self.check_output(Path("local.txt"), TEXT.encode())

    def test_existing_file_folder_and_pipe_are_untouched(self):
        path = self.root / "private.txt"
        path.write_bytes(b"original")
        self.refused(path)
        self.assertEqual(path.read_bytes(), b"original")
        folder = self.root / "folder.txt"
        folder.mkdir()
        self.refused(folder)
        expected = {folder, path}
        if hasattr(os, "mkfifo"):
            pipe = self.root / "pipe.txt"
            os.mkfifo(pipe)
            self.refused(pipe)
            self.assertTrue(stat.S_ISFIFO(pipe.lstat().st_mode))
            expected.add(pipe)
        self.assertEqual(set(self.root.iterdir()), expected)

    def test_existing_dangling_and_parent_links_are_untouched(self):
        actual = self.root / "actual"
        actual.mkdir()
        link = self.root / "alias"
        try:
            link.symlink_to(actual, target_is_directory=True)
        except OSError as error:
            if os.name == "nt" and error.winerror == 1314:
                self.skipTest("Windows symlink privilege required")  # check-tests: allow Windows without symlinks
            raise
        self.refused(link / "private.txt")
        self.assertEqual(list(actual.iterdir()), [])
        target = self.root / "private.txt"
        other = actual / "other"
        target.symlink_to(other)
        self.refused(target)
        self.assertTrue(target.is_symlink())
        self.assertFalse(other.exists())
        other.write_bytes(b"original")
        self.refused(target)
        self.assertEqual(other.read_bytes(), b"original")
        self.assertTrue(target.is_symlink())

        published = self.root / "published.txt"
        moved = actual / "saved"

        def redirect():
            published.rename(moved)
            published.symlink_to(moved)

        self.changed_after_link(published, redirect)
        self.assertTrue(published.is_symlink())
        self.assertEqual(moved.read_bytes(), TEXT.encode())

    def test_competing_writer_wins_at_publication(self):
        path = self.root / "private.txt"
        link = os.link

        def race(*args, **kwargs):
            path.write_bytes(b"winner")
            link(*args, **kwargs)

        with patch.object(os, "link", side_effect=race) as publish:
            self.refused(path, OSError)
            publish.assert_called_once()
        self.assertEqual(list(self.root.iterdir()), [path])
        self.assertEqual(path.read_bytes(), b"winner")

    def changed_after_link(self, path, change):
        link = os.link

        def race(*args, **kwargs):
            link(*args, **kwargs)
            change()

        with patch.object(os, "link", side_effect=race) as publish:
            self.refused(path)
            publish.assert_called_once()

    def test_changed_bytes_or_same_content_replacement_cannot_receive_a_receipt(self):
        changed = self.root / "changed.txt"
        altered = TEXT.replace("Kite", "Boat").encode()
        with self.subTest(change="same size"):
            self.changed_after_link(changed, lambda: changed.write_bytes(altered))
            self.assertEqual(changed.read_bytes(), altered)
        replacement = self.root / "replacement"
        replacement.write_bytes(TEXT.encode())
        replacement.chmod(0o600)
        before = replacement.stat()
        path = self.root / "private.txt"
        self.changed_after_link(path, lambda: replacement.replace(path))
        self.assertTrue(os.path.samestat(before, path.lstat()))
        self.assertEqual(path.read_bytes(), TEXT.encode())
        self.assertFalse(any(self.root.glob(".resume-*.tmp")))

    def test_publication_checks_private_access_and_single_link(self):
        path = self.root / "private.txt"
        with self.subTest(change="permissions"):
            if os.name == "posix":
                self.changed_after_link(path, lambda: path.chmod(0o640))
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o640)
            else:
                from jobhawk import windows_acl
                with patch.object(windows_acl, "check_file", side_effect=ValueError("private")) as acl:
                    self.refused(path)
                    acl.assert_called()
        link = os.link
        second = self.root / "second.txt"
        alias = self.root / "alias"
        self.changed_after_link(second, lambda: link(second, alias))
        self.assertEqual(alias.read_bytes(), TEXT.encode())

    def test_readback_is_bounded_and_rechecks_the_name_after_close(self):
        path = self.root / "private.txt"
        other = self.root / "other"
        other.write_bytes(b"winner")
        fdopen = os.fdopen

        @contextmanager
        def swap(fd, mode):
            with fdopen(fd, mode) as stream:
                reader = Mock(wraps=stream)
                yield reader
                reader.read.assert_called_once_with(len(TEXT.encode()) + 1)
            other.replace(path)

        with patch.object(os, "fdopen", side_effect=swap) as opened:
            self.refused(path)
            opened.assert_called_once()
        self.assertEqual(path.read_bytes(), b"winner")
        self.assertEqual(list(self.root.iterdir()), [path])

    @unittest.skipUnless(os.name == "posix", "POSIX dir_fd")  # check-tests: allow POSIX rename of an open directory
    def test_parent_swap_at_link_refuses_a_missing_or_redirected_destination(self):
        link = os.link
        for redirect in (False, True):
            parent = self.root / ("chosen" if redirect else "original")
            parent.mkdir(mode=0o700)
            moved = self.root / (parent.name + "-moved")

            def swap(*args, **kwargs):
                parent.rename(moved)
                if redirect:
                    parent.symlink_to(moved, target_is_directory=True)
                else:
                    parent.mkdir(mode=0o700)
                link(*args, **kwargs)

            with self.subTest(redirect=redirect), patch.object(os, "link", side_effect=swap) as publish:
                self.refused(parent / "private.txt")
                publish.assert_called_once()
                self.assertFalse(any(moved.glob(".resume-*.tmp")))
                self.assertEqual(parent.is_symlink(), redirect)
                if not redirect:
                    self.assertEqual(list(parent.iterdir()), [])

    def test_io_failures_leave_no_staging_files_or_private_diagnostics(self):
        for step in ("create", "fsync", "link"):
            error = OSError("private Mira")
            failure = creation(side_effect=error) if step == "create" else patch.object(os, step, side_effect=error)
            with self.subTest(step=step), failure as operation:
                self.refused(self.root / "private.txt", OSError)
                operation.assert_called_once()
                self.assertEqual(list(self.root.iterdir()), [])

    @unittest.skipUnless(os.name == "posix", "POSIX directory permissions and rename while open")  # check-tests: allow POSIX group write and rename while open
    def test_shared_parent_and_parent_swap_cannot_redirect_publication(self):
        parent = self.root / "chosen"
        parent.mkdir()
        parent.chmod(0o777)
        self.refused(parent / "private.txt")
        self.assertEqual(list(parent.iterdir()), [])
        parent.chmod(0o700)
        moved = self.root / "moved"
        other = self.root / "other"
        other.mkdir()

        def redirect(fd):
            parent.rename(moved)
            parent.symlink_to(other, target_is_directory=True)

        with patch.object(os, "fsync", side_effect=redirect) as sync:
            self.refused(parent / "private.txt")
            sync.assert_called_once()
        self.assertEqual(list(other.iterdir()), [])
        self.assertEqual(list(moved.iterdir()), [])

    @unittest.skipUnless(os.name == "posix", "POSIX dir_fd")  # check-tests: allow POSIX rename of an open directory
    def test_parent_swap_at_creation_leaves_neither_folder_with_a_temp_file(self):
        parent = self.root / "chosen"
        parent.mkdir(mode=0o700)
        moved = self.root / "moved"
        other = self.root / "other"
        other.mkdir(mode=0o700)
        original = os.open

        def redirect(*args, **kwargs):
            parent.rename(moved)
            parent.symlink_to(other, target_is_directory=True)
            return original(*args, **kwargs)

        with creation(side_effect=redirect) as create:
            self.refused(parent / "private.txt")
            create.assert_called_once()
        self.assertEqual([item.stat().st_size for item in other.iterdir()], [])
        self.assertEqual(list(moved.iterdir()), [])
