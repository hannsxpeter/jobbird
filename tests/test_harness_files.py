"""The copyable versions for chat users must match the installed templates."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import unittest

from jobhawk import cli


class HarnessFiles(unittest.TestCase):
    def render(self, *options):
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(cli.main(["harness", *options]), 0)
        return out.getvalue()

    def test_downloadable_instructions_are_current(self):
        root = Path(__file__).resolve().parents[1]
        guide = (root / "docs" / "harnesses.md").read_text(encoding="utf-8")
        for host in json.loads(self.render("--json")):
            option, name = ("--skill", "SKILL.md") if host["skill_path"] else ("--prompt", "TASK.md")
            relative = Path("integrations", host["slug"], name)
            with self.subTest(host=host["slug"]):
                self.assertIn(relative.as_posix(), guide)
                self.assertIn(host["official_url"], guide)
                self.assertEqual((root / relative).read_text(encoding="utf-8"), self.render(host["slug"], option))
