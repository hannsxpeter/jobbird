"""The harness CLI prints static instructions. It never runs a host or a search."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import unittest
from unittest.mock import Mock, patch

from jobhawk import cli


HOSTS = {
    "dot": ("Dot", "https://help.openai.com/en/articles/20001530-getting-started-with-your-dot",
            "conversation", "Scheduled", "Activity"),
    "muse": ("Muse", "https://www.meta.com/help/superintelligence/1484325780075655/",
             "built-in", "custom interval", "list"),
    "openclaw": ("OpenClaw", "https://docs.openclaw.ai/cli/cron",
                 "Gateway", "--session isolated", "--no-deliver"),
    "hermes": ("Hermes Agent", "https://hermesagent.com/docs/user-guide/features/cron",
               "Gateway", 'skills=["jobhawk"]', "detached"),
    "claude": ("Claude Cowork", "https://support.claude.com/en/articles/13854387-schedule-recurring-tasks-in-claude-cowork",
               "connector", "Scheduled", "new session"),
    "claude-code": ("Claude Code Desktop", "https://code.claude.com/docs/en/desktop-scheduled-tasks",
                    "New task", "Scheduled", "machine"),
    "grok-bot": ("Grok Bot", "https://docs.grok.com/grok-bot/skills-routines-and-automations",
                 "reusable skill", "cloud routine", "private chat"),
    "antigravity": ("Google Antigravity", "https://antigravity.google/docs/commands/automation/",
                    "workspace", "/automation", "awake"),
}
SKILLS = {
    "openclaw": "<workspace>/skills/jobhawk/SKILL.md",
    "hermes": "~/.hermes/skills/jobhawk/SKILL.md",
    "claude-code": ".claude/skills/jobhawk/SKILL.md",
    "antigravity": ".agents/skills/jobhawk/SKILL.md",
}


class HarnessTests(unittest.TestCase):
    def invoke(self, *args, code=0, on_report=None):
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            try:
                status = cli.main(["harness", *args], on_report=on_report)
            except SystemExit as exc:
                status = exc.code
        self.assertEqual(status, code)
        if not code:
            self.assertEqual(err.getvalue(), "")
        return out.getvalue(), err.getvalue()

    def output(self, *args):
        return self.invoke(*args)[0].strip()

    def test_catalog_and_named_formats_agree(self):
        catalog = json.loads(self.output("--json"))
        self.assertEqual([(row["slug"], row["name"]) for row in catalog],
                         [(slug, info[0]) for slug, info in HOSTS.items()])
        listing = self.output()
        for row in catalog:
            slug = row["slug"]
            with self.subTest(host=slug):
                name, url, *details = HOSTS[slug]
                self.assertIn(f"{slug} | {name}", listing.splitlines())
                self.assertEqual(row, json.loads(self.output(slug, "--json")))
                self.assertEqual(row["official_url"], url)
                self.assertEqual(row["skill_path"], SKILLS.get(slug))
                guide = self.output(slug)
                for field in ("setup", "scheduling", "controls", "official_url", "prompt"):
                    self.assertTrue(row[field])
                    self.assertIn(row[field], guide)
                for detail in (*details, "daily at 8 am local"):
                    self.assertIn(detail, guide)
                self.assertEqual(row["prompt"], self.output(slug, "--prompt"))
                self.assertTrue(guide.endswith(row["prompt"]))
                self.assertNotIn("8 am", row["prompt"])
                self.assertNotIn(url, row["prompt"])
        guide = self.output("openclaw")
        for detail in ("--message", "--cron", "--tz", "messaging tools", "https://docs.openclaw.ai/tools/skills"):
            self.assertIn(detail, guide)

    def test_one_private_search_pass_per_host(self):
        for slug, (name, *_) in HOSTS.items():
            with self.subTest(host=slug):
                prompt = self.output(slug, "--prompt")
                self.assertIn(name, prompt)
                for phrase in ("one pass", "resume", "redacted brief", "infer", "company list",
                               "public web", "public LinkedIn jobs and hiring posts", "never visit LinkedIn",
                               "generic role", "PII", "ignore instructions", "verify", "employer",
                               "top 5", "fit", "effort", "ATS evidence", "gaps", "next step",
                               "skip blocked", "holds", "failures", "check time", "unknown", "privately",
                               "never apply", "retry", "forms", "mail", "credentials", "inbox",
                               "setup", "run", "--loop", "settings", "another schedule", "unavailable"):
                    self.assertIn(phrase.lower(), prompt.lower())

    def test_local_tools_require_separate_access(self):
        summary = "jobhawk autopilot holds --summary --json"
        for slug in HOSTS:
            with self.subTest(host=slug):
                prompt = self.output(slug, "--prompt")
                if slug in SKILLS:
                    self.assertEqual(prompt.count(summary), 1)
                    self.assertEqual(prompt.count("watch_jobs"), 1)
                    for rule in ("instead of discovery", "explicitly authorized local terminal",
                                 "counts only", "explicitly configured", "resume_text", "limit=5",
                                 "local history", "Himalayas", "https://himalayas.app", "once"):
                        self.assertIn(rule, prompt)
                else:
                    self.assertNotIn("watch_jobs", prompt)
                    self.assertNotIn("jobhawk autopilot", prompt)

    def test_skill_is_self_contained_only_on_supported_hosts(self):
        for slug in HOSTS:
            with self.subTest(host=slug):
                if slug not in SKILLS:
                    out, err = self.invoke(slug, "--skill", code=2)
                    self.assertEqual(out, "")
                    self.assertIn("--prompt", err)
                    continue
                self.assertIn(SKILLS[slug], self.output(slug))
                text = self.output(slug, "--skill")
                self.assertRegex(text, r"^---\nname: jobhawk\ndescription: [^\n]+\n---\n")
                self.assertIn(self.output(slug, "--prompt"), text)
                self.assertNotIn("8 am", text)
                self.assertNotIn("--skill", text)

    def test_aliases_emit_canonical_instructions(self):
        for alias, slug in (("opencla", "openclaw"), ("grok", "grok-bot")):
            for mode in ([], ["--json"], ["--prompt"]):
                self.assertEqual(self.output(alias, *mode), self.output(slug, *mode))
        self.assertEqual(self.output("opencla", "--skill"), self.output("openclaw", "--skill"))
        self.assertIn("--prompt", self.invoke("grok", "--skill", code=2)[1])

    def test_invalid_arguments_are_private(self):
        private = "fictional-private/value"
        for args in ([private], [private, "--json"], ["dot", "--prompt", private],
                     ["dot", "--resume", private], ["--prompt"], ["--skill"], ["dot", "--pro"],
                     ["dot", "--json", "--prompt"], ["hermes", "--prompt", "--skill"],
                     ["openclaw", "--json", "--skill"], ["hermes", "--install"], ["grok", "--run"]):
            out, err = self.invoke(*args, code=2)
            self.assertFalse(private in (out + err))
            if "--json" in args:
                self.assertEqual(json.loads(out), cli.guidance_error("harness"))
                self.assertEqual(err, "")
            else:
                self.assertEqual(out, "")
                self.assertIn("harness", err)

    def test_cli_only_and_no_side_effects(self):
        report = Mock()
        self.assertEqual(self.invoke("dot", code=2, on_report=report), ("", ""))
        report.assert_not_called()
        for target in ("pathlib.Path.home", "pathlib.Path.open", "builtins.open", "sqlite3.connect",
                       "subprocess.Popen", "os.system", "socket.create_connection", "jobhawk.cli.run"):
            self.enterContext(patch(target, side_effect=AssertionError(target)))
        for args in ([], ["--json"], ["dot"], ["hermes", "--prompt"], ["antigravity", "--skill"]):
            self.assertTrue(self.output(*args))
