"""Run the optional server over a real stdio connection, without network use."""

import asyncio
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest


@unittest.skipUnless(importlib.util.find_spec("mcp"), "Install the mcp extra to test stdio")  # check-tests: allow optional SDK, required in CI
class McpTests(unittest.IsolatedAsyncioTestCase):
    def test_cli_and_mcp_select_the_same_config_at_startup(self):
        from contextlib import chdir
        from unittest.mock import patch
        from jobhawk import cli, mcp

        folder = self.enterContext(tempfile.TemporaryDirectory())
        with chdir(folder), patch.object(mcp, "make_server") as create:
            for add, args, expected in (
                (None, [], "jobhawk.toml"),
                ("jobbird.toml", [], "jobhawk.toml"),
                (None, ["--config", "jobhawk.toml"], "jobhawk.toml"),
                ("jobhawk.toml", [], "jobhawk.toml"),
                (None, ["--config", "jobbird.toml"], "jobbird.toml"),
                (None, ["--config", "custom.toml"], "custom.toml"),
            ):
                if add:
                    Path(add).touch()
                with self.subTest(add=add, args=args), patch.object(sys, "argv", ["jobhawk-mcp", *args]):
                    mcp.main()
                    self.assertEqual(create.call_args.args[0], Path(expected).absolute())
                    self.assertEqual(cli._arguments(["search", *args]).config, Path(expected))

    def test_server_startup_requires_the_complete_opt_in_flag(self):
        from contextlib import redirect_stderr
        from io import StringIO
        from unittest.mock import patch
        from jobhawk import mcp

        with patch.object(mcp, "make_server") as create:
            for option in ("--a", "--agent", "--agent-rea"):
                with self.subTest(option=option), patch.object(sys, "argv", ["jobhawk-mcp", option]):
                    with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as failure:
                        mcp.main()
                    self.assertEqual(failure.exception.code, 2)
            create.assert_not_called()
            for args, enabled in (([], False), (["--agent-reach"], True)):
                with patch.object(sys, "argv", ["jobhawk-mcp", *args]):
                    mcp.main()
                self.assertIs(create.call_args.kwargs["use_reach"], enabled)

    async def test_legacy_history_refuses_mcp_search_before_providers(self):
        from unittest.mock import patch
        from jobhawk.mcp import make_server

        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        config = folder / "jobhawk.toml"
        config.write_text('titles = ["Designer"]\n[[boards]]\nprovider = "lever"\n'
                          'slug = "example"\ncompany = "Example"\n', encoding="utf-8")
        (folder / ".jobbird").mkdir()
        server = make_server(config)
        with patch("jobhawk.boards.read", return_value=[]) as read:
            async with asyncio.timeout(10):
                result = await server.call_tool("search_jobs", {})
            self.assertTrue(result.is_error)
            self.assertIn(".jobbird", result.structured_content["errors"][0])
            self.assertEqual(result.structured_content["jobs"], [])
            read.assert_not_called()
        self.assertFalse((folder / ".jobhawk").exists())

    async def test_offline_preferences(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        root = Path(__file__).resolve().parents[1] / "jobhawk" / "examples"
        server = StdioServerParameters(command=sys.executable, args=["-m", "jobhawk.mcp"])
        async with asyncio.timeout(30), stdio_client(server) as (reader, writer):
            async with ClientSession(reader, writer) as client:
                await client.initialize()
                for track in ("email", "ranking"):
                    spec = json.loads((root / f"{track}.json").read_text(encoding="utf-8"))
                    spec["train"][0]["id"] = "label_to_omit"
                    report = await client.call_tool("autoresearch", {"feedback": spec})
                    self.assertFalse(report.is_error)
                    self.assertNotIn("label_to_omit", report.content[0].text)
                    result = report.structured_content["results"][0]
                    self.assertEqual(result["track"], track)
                    self.assertEqual(result["promoted"], track == "ranking")
                    ranked = await client.call_tool("rank_jobs", {
                        "feedback": spec, "resume_text": "Data Analyst SQL", "openings": [
                            {"company": "Example", "title": "Data Analyst", "url": "https://example.org/a"}]})
                    if track == "email":
                        self.assertTrue(ranked.is_error)
                    else:
                        self.assertFalse(ranked.is_error)
                        self.assertEqual(ranked.structured_content["experiment"], result)
                invalid = await client.call_tool("autoresearch", {"feedback": {"text": "do_not_echo"}})
                self.assertTrue(invalid.is_error)
                self.assertNotIn("do_not_echo", invalid.content[0].text)

    async def test_search_feedback_checked_before_every_provider(self):
        from unittest.mock import call, patch
        from jobhawk import cli
        from jobhawk.mcp import make_server

        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        config = folder / "jobhawk.toml"
        config.write_text('titles = ["Data Analyst"]\n[[boards]]\nprovider = "lever"\n'
                          'slug = "example"\ncompany = "Example"\n', encoding="utf-8")
        resume = folder / "sample.txt"
        resume.write_text("Data Analyst\nSQL Excel", encoding="utf-8")
        server = make_server(config, resume)
        examples = Path(__file__).resolve().parents[1] / "jobhawk" / "examples"
        email = json.loads((examples / "email.json").read_text(encoding="utf-8"))
        ranking = json.loads((examples / "ranking.json").read_text(encoding="utf-8"))
        providers = [self.enterContext(patch(name, return_value=[])) for name in
                     ("jobhawk.boards.read", "jobhawk.discovery.read_himalayas", "jobhawk.webindex.lookup")]
        self.enterContext(patch("jobhawk.scout.sleep"))
        commands = {"search": ["--config", config], "discover": [resume], "watch": [resume, "--once"]}
        for mode, args in commands.items():
            for spec, message in ((email, "ranking feedback"), ({"text": "do_not_echo"}, "Invalid experiment")):
                with self.subTest(mode=mode, message=message):
                    result = await server.call_tool(mode + "_jobs", {"feedback": spec})
                    self.assertTrue(result.is_error)
                    self.assertIn(message, result.structured_content["errors"][0])
                    self.assertNotIn("do_not_echo", result.content[0].text)
                    file = folder / "bad.json"
                    file.write_text(json.dumps(spec), encoding="utf-8")
                    report = {}
                    argv = [mode, *map(str, args), "--feedback", str(file)]
                    self.assertEqual(cli.main(argv, on_report=report.update), 2)
                    self.assertEqual(report["errors"], result.structured_content["errors"])
        for provider in providers:
            provider.assert_not_called()
        self.assertFalse((folder / ".jobhawk").exists())

        for mode, args in commands.items():
            with self.subTest(mode=mode):
                result = await server.call_tool(mode + "_jobs", {"feedback": ranking})
                self.assertFalse(result.is_error)
                report = {}
                argv = [mode, *map(str, args), "--feedback", str(examples / "ranking.json")]
                self.assertEqual(cli.main(argv, on_report=report.update), 0)
                self.assertEqual(report["experiment"]["selected"], 3)
                self.assertEqual(report["experiment"], result.structured_content["experiment"])
        self.assertEqual(providers[-1].call_args_list, [call("Data Analyst", k) for k in ("job", "post", "web")] * 2)

    async def test_review_resume_is_inline_only_and_preserves_arguments(self):
        from unittest.mock import patch
        import jobhawk
        from jobhawk import cli
        from jobhawk.mcp import make_server

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        server = make_server(root / "private.toml", root / "private_cv.txt")
        core = self.enterContext(patch.object(jobhawk, "cv", create=True))
        exporter = self.enterContext(patch.object(jobhawk, "cv_export", create=True))
        report = {"mode": "resume", "errors": [], "style": "classic", "source_ats": {}, "ats": {}}
        for target in ("jobhawk.config.load", "jobhawk.resume.read_document", "jobhawk.cli._guidance_text",
                       "pathlib.Path.home", "sqlite3.connect", "socket.getaddrinfo", "socket.socket.connect"):
            self.enterContext(patch(target, side_effect=AssertionError(target)))
        text = "Data Analyst\nExperience\n- Built private_reports."
        job = "SQL for private_project"
        async with asyncio.timeout(10):
            for options in ({}, {"style": "compact", "first": "projects", "job_text": job, "tailor": True}):
                expected = dict(report, style=options.get("style", "classic"))
                core.build.return_value = {"header": ["private_name"]}, expected
                reply = await server.call_tool("review_resume", dict(options, resume_text=text))
                self.assertFalse(reply.is_error)
                self.assertEqual(reply.structured_content, expected)
                self.assertEqual(json.loads(reply.content[0].text), expected)
                core.build.assert_called_with(text, options.get("job_text", ""), style=expected["style"],
                                              tailor=bool(options), first=options.get("first"), attachment=None)
            core.build.reset_mock()
            invalid = [{}, {"resume_text": None}, {"resume_text": ["private_text"]}, {"resume_text": " "},
                       {"resume_text": "x" * 100001}, {"job_text": ""}, {"job_text": "x" * 100001},
                       {"job_text": None}, {"first": None}, {"first": "null"}, {"first": "private_section"},
                       {"style": "private_style"}, {"tailor": True},
                       {"out": "private_copy.pdf"}, {"--out": "private_copy.md"}, {"out": None},
                       {"out": {"path": "private_copy.pdf"}}, {"export": True},
                       *({"job_text": job, "tailor": bad} for bad in (1, 0, None, "true", "false")),
                       *({key: "private_value"} for key in ("source", "resume_path", "text_path", "demo",
                                                           "history", "output", "attachment", "unknown"))]
            for options in invalid:
                args = dict({"resume_text": text}, **options) if options else {}
                reply = await server.call_tool("review_resume", args)
                self.assertTrue(reply.is_error)
                self.assertEqual(reply.structured_content, cli.guidance_error("resume"))
                self.assertEqual(json.loads(reply.content[0].text), reply.structured_content)
            core.build.assert_not_called()
            core.build.side_effect = ValueError("private_exception")
            reply = await server.call_tool("review_resume", {"resume_text": text})
            self.assertTrue(reply.is_error)
            self.assertEqual(reply.structured_content, cli.guidance_error("resume"))
            self.assertEqual(json.loads(reply.content[0].text), reply.structured_content)
        exporter.export.assert_not_called()
        self.assertEqual(list(root.iterdir()), [])

    async def test_stdio_tools(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        with tempfile.TemporaryDirectory() as folder:
            missing = str(Path(folder) / "no profile.toml")
            server = StdioServerParameters(
                command=sys.executable, args=["-m", "jobhawk.mcp", "--config", missing]
            )
            async with asyncio.timeout(30), stdio_client(server) as (reader, writer):
                async with ClientSession(reader, writer) as client:
                    info = await client.initialize()
                    self.assertEqual(info.server_info.name, "JobHawk")
                    tools = {t.name: t for t in (await client.list_tools()).tools}
                    self.assertEqual(set(tools), {"search_jobs", "demo_jobs", "discover_jobs",
                                                  "inspect_job", "linkedin_scout", "rank_jobs", "watch_jobs", "autoresearch",
                                                  "prepare_application", "scout_jobs", "profile_dna",
                                                  "practice_interview", "review_pipeline", "review_resume"})
                    resume = tools["review_resume"]
                    self.assertTrue(resume.annotations.read_only_hint)
                    self.assertFalse(resume.annotations.open_world_hint)
                    self.assertEqual(set(resume.input_schema["properties"]),
                                     {"resume_text", "job_text", "style", "first", "tailor"})
                    self.assertEqual(resume.input_schema["required"], ["resume_text"])
                    self.assertEqual(resume.input_schema["properties"]["style"]["default"], "classic")
                    self.assertIs(resume.input_schema["properties"]["tailor"]["default"], False)
                    rejected = await client.call_tool("review_resume", {"resume_path": missing})
                    self.assertTrue(rejected.is_error)
                    self.assertEqual(rejected.structured_content["mode"], "resume")
                    self.assertNotIn(missing, rejected.content[0].text)
                    practice = tools["practice_interview"].input_schema
                    self.assertEqual(set(practice["properties"]), {"resume_text", "title", "job_text", "minutes"})
                    self.assertEqual(set(practice["required"]), {"resume_text", "title", "job_text"})
                    self.assertEqual(practice["properties"]["minutes"]["default"], 20)
                    pipeline = tools["review_pipeline"].input_schema
                    self.assertEqual(set(pipeline["properties"]), {"records", "as_of"})
                    self.assertEqual(pipeline["required"], ["records"])
                    self.assertEqual(pipeline["properties"]["records"]["maxItems"], 500)
                    self.assertIn("required channel", tools["review_pipeline"].description)
                    profile = await client.call_tool("profile_dna", {
                        "resume_text": "Systems Analyst\nSkills\nSQL", "roles": ["Project Manager"]})
                    self.assertFalse(profile.is_error)
                    self.assertEqual(profile.structured_content["roles"][0]["title"], "Project Manager")
                    self.assertNotIn("resume_path", tools["profile_dna"].input_schema["properties"])
                    self.assertEqual(set(tools["scout_jobs"].input_schema["properties"]),
                                     {"resume_text", "index_hits", "limit"})
                    scouted = await client.call_tool("scout_jobs", {
                        "resume_text": "Data Analyst SQL",
                        "index_hits": {"linkedin": [{"title": "Data Analyst",
                                                    "url": "https://www.linkedin.com/jobs/view/123/"}]}})
                    self.assertFalse(scouted.is_error)
                    self.assertEqual(scouted.structured_content["jobs"][0]["application"]["mode"], "verify")
                    from jobhawk import coach
                    self.assertEqual(scouted.structured_content["trends"], coach.trends(scouted.structured_content["jobs"]))
                    prompts = {p.name: p for p in (await client.list_prompts()).prompts}
                    for name, rules in {
                        "hunter_contact": ("Email Finder", "Domain Search", "Email Verifier", "Email Count",
                                           "same address", "local part", "consent", "credits", "save", "accept_all", "Never send"),
                        "linkedin_lab": ("Easy Apply", "draft", "permanent", "Never submit", "manually",
                                         "applications --check", "cooldown", "unchecked", "Stop on a block"),
                    }.items():
                        self.assertFalse(prompts[name].arguments)
                        response = await client.get_prompt(name, {})
                        for rule in rules:
                            self.assertIn(rule, response.messages[0].content.text)
                    self.assertIn("application_draft", prompts)
                    guidance = await client.get_prompt("application_draft", {})
                    for rule in ("Never submit", "cover letter", "gaps", "resume", "untrusted", "in chat"):
                        self.assertIn(rule, guidance.messages[0].content.text)
                    schema = tools["prepare_application"].input_schema["properties"]
                    self.assertEqual(set(schema), {"url", "job_text", "resume_text", "letter_text", "fields"})
                    inputs = {"url": "https://job-boards.greenhouse.io/example/jobs/123",
                              "job_text": "Data Analyst SQL, Excel and Tableau. Cover letter required.",
                              "letter_text": "Tableau used on a private_trial.", "fields": [
                                  {"label": "Cover letter", "required": True, "type": "file"}]}
                    missing_resume = await client.call_tool("prepare_application", inputs)
                    self.assertTrue(missing_resume.is_error)
                    inputs["resume_text"] = "Data Analyst\nSQL Excel private_name"
                    prep = await client.call_tool("prepare_application", inputs)
                    self.assertFalse(prep.is_error)
                    self.assertEqual(prep.structured_content["mode"], "prepare")
                    self.assertEqual(prep.structured_content["source"], "supplied")
                    self.assertIn("Tableau", json.dumps(prep.structured_content["preparation"]))
                    self.assertNotIn("private_trial", prep.content[0].text)
                    self.assertNotIn("private_name", prep.content[0].text)
                    self.assertEqual(json.loads(prep.content[0].text), prep.structured_content)
                    self.assertIn("cold_email", prompts)
                    self.assertFalse(prompts["cold_email"].arguments)
                    prompt = await client.get_prompt("cold_email", {})
                    self.assertEqual(len(prompt.messages), 1)
                    content = prompt.messages[0].content.text
                    for rule in ("in chat", "Never send", "source", "another employer", "one question", "promoted"):
                        self.assertIn(rule, content)
                    watch_fields = tools["watch_jobs"].input_schema["properties"]
                    self.assertEqual(set(watch_fields), {"limit", "resume_text", "alert_links", "feedback"})
                    for value in (True, 0, 101):
                        invalid_watch = await client.call_tool("watch_jobs", {"limit": value})
                        self.assertTrue(invalid_watch.is_error)
                        self.assertIn("limit", invalid_watch.content[0].text.lower())
                    empty_watch = await client.call_tool("watch_jobs", {})
                    self.assertTrue(empty_watch.is_error)
                    self.assertIn("resume_text", empty_watch.structured_content["errors"][0])
                    self.assertEqual(set(tools["search_jobs"].input_schema["properties"]),
                                     {"limit", "new_only", "resume_text", "feedback"})
                    fields = tools["discover_jobs"].input_schema["properties"]
                    self.assertEqual(set(fields), {"resume_text", "alert_links", "limit", "new_only", "feedback"})
                    empty = await client.call_tool("discover_jobs", {})
                    self.assertTrue(empty.is_error)
                    self.assertIn("resume_text", empty.structured_content["errors"][0])
                    invalid = await client.call_tool("discover_jobs", {
                        "resume_text": "Software Engineer", "alert_links": ["https://example.com/mail"]})
                    self.assertTrue(invalid.is_error)
                    url = "https://www.linkedin.com/jobs/view/987654?trackingId=discard"
                    text = "Data Analyst SQL"
                    scout = await client.call_tool("linkedin_scout", {
                        "resume_text": text, "saved": [{"url": url, "text": "SQL and Power BI"}]})
                    self.assertFalse(scout.is_error)
                    self.assertFalse(scout.structured_content["verified"])
                    self.assertEqual(scout.structured_content["leads"][0]["matches"], 1)
                    self.assertNotIn("discard", scout.content[0].text)
                    indexed = await client.call_tool("linkedin_scout", {
                        "resume_text": text, "index_hits": [{"url": url, "title": "Data Analyst"}]})
                    self.assertFalse(indexed.is_error)
                    self.assertEqual(indexed.structured_content["source"], "assistant_index")
                    self.assertEqual(indexed.structured_content["coverage"]["job"]["accepted"], 1)
                    self.assertNotIn("discard", indexed.content[0].text)
                    report = await client.call_tool("inspect_job", {
                        "url": url, "resume_text": text, "job_text": "SQL and Power BI",
                        "fields": [{"label": "Resume", "type": "file", "required": True}]})
                    self.assertFalse(report.is_error)
                    self.assertEqual(report.structured_content["form"]["required"], 1)
                    self.assertEqual(report.structured_content["skills"]["not_seen"], ["Power BI"])
                    self.assertEqual(report.structured_content, json.loads(report.content[0].text))
                    self.assertNotIn("resume_path", tools["inspect_job"].input_schema["properties"])
                    ranked = await client.call_tool("rank_jobs", {
                        "resume_text": "Data Analyst SQL", "openings": [{
                            "company": "Example", "url": "https://example.org/role",
                            "title": "Data Analyst", "description": "SQL", "status": "open",
                            "routes": [{"kind": "email", "minutes": 7}]}]})
                    self.assertFalse(ranked.is_error)
                    decision = ranked.structured_content["jobs"][0]["decision"]
                    self.assertEqual(decision["route"], "email")
                    self.assertEqual(decision["priority"], "opportunistic")
                    self.assertEqual(ranked.structured_content, json.loads(ranked.content[0].text))
                    self.assertEqual(ranked.structured_content["trends"], coach.trends(ranked.structured_content["jobs"]))
                    self.assertNotIn("resume_path", tools["rank_jobs"].input_schema["properties"])
                    demo = await client.call_tool("demo_jobs", {})
                    self.assertFalse(demo.is_error)
                    from jobhawk import cli
                    expected = {}
                    self.assertEqual(cli.main(["demo"], on_report=expected.update), 0)
                    self.assertEqual(demo.structured_content, expected)
                    self.assertTrue(demo.structured_content["sample"])
                    self.assertTrue(demo.structured_content["jobs"])
                    self.assertNotIn("trends", demo.structured_content)
                    self.assertEqual(json.loads(demo.content[0].text), demo.structured_content)
                    failed = await client.call_tool("search_jobs", {"new_only": True, "limit": 1})
                    self.assertTrue(failed.is_error)
                    self.assertTrue(json.loads(failed.content[0].text)["errors"])
                    for bad in (0, -1, 101, True, "all"):
                        invalid = await client.call_tool("search_jobs", {"limit": bad})
                        self.assertTrue(invalid.is_error)
                        self.assertIn("limit", invalid.content[0].text.lower())
            self.assertEqual(list(Path(folder).iterdir()), [])

    async def test_reach_is_a_server_choice_and_offline_requests_keep_priority(self):
        from unittest.mock import patch, call
        from jobhawk.mcp import make_server

        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        resume = folder / "sample.md"
        resume.write_text("Data Analyst\nSQL Excel", encoding="utf-8")
        server = make_server(folder / "absent.toml", resume, use_reach=True)
        self.enterContext(patch("jobhawk.scout.sleep"))
        self.enterContext(patch("jobhawk.discovery.read_himalayas", return_value=[]))
        self.enterContext(patch("jobhawk.webindex.lookup", side_effect=AssertionError("wrong backend")))
        lookup = self.enterContext(patch("jobhawk.reach.lookup", return_value=[]))
        for args in ({"offline": True}, {"saved": []}, {"index_hits": []}):
            offline = await server.call_tool("linkedin_scout", args)
            self.assertFalse(offline.is_error)
        lookup.assert_not_called()
        scout = await server.call_tool("linkedin_scout", {})
        self.assertFalse(scout.is_error)
        self.assertEqual(scout.structured_content["source"], "agent_reach")
        watch = await server.call_tool("watch_jobs", {})
        self.assertFalse(watch.is_error)
        self.assertEqual(watch.structured_content["linkedin_source"], "agent_reach")
        self.assertEqual(lookup.call_args_list, [call("Data Analyst", k)
                                                 for k in ("job", "post", "job", "post", "web")])

    async def test_watch_runs_one_pass_and_shares_new_results_with_cli(self):
        from unittest.mock import call, patch
        from jobhawk import cli
        from jobhawk.mcp import make_server

        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        resume = folder / "private.md"
        resume.write_text("Data Analyst\nSQL Excel\npat@example.test", encoding="utf-8")
        server = make_server(folder / "absent.toml", resume)
        self.enterContext(patch("jobhawk.discovery.read_himalayas", return_value=[]))
        self.enterContext(patch("jobhawk.scout.sleep"))
        lookup = self.enterContext(patch("jobhawk.webindex.lookup"))
        hit = {"url": "https://www.linkedin.com/jobs/view/123/", "title": "Data Analyst",
               "snippet": "Excel and SQL", "published": ""}
        web = dict(hit, url="https://careers.example.org/jobs/data-analyst-123", snippet="Excel")
        lookup.side_effect = [[hit], [], [web]] * 2 + [[], [], []]
        async with asyncio.timeout(10):
            bad = await server.call_tool("watch_jobs", {"alert_links": ["https://example.org/private"]})
            self.assertTrue(bad.is_error)
            lookup.assert_not_called()
            report = await server.call_tool("watch_jobs", {})
            self.assertFalse(report.is_error)
            data = report.structured_content
            self.assertEqual(json.loads(report.content[0].text), data)
            self.assertNotIn("pat@example.test", report.content[0].text)
            self.assertEqual(data["mode"], "watch")
            self.assertTrue(data["new_only"])
            self.assertEqual([j["url"] for j in data["jobs"]], [hit["url"], web["url"]])
            self.assertEqual(data["coverage"]["web"], {"status": "ok", "accepted": 1})
            self.assertEqual(data["jobs"][0]["decision"]["priority"], "verify_opening")
            again = {}
            self.assertEqual(cli.main(["watch", str(resume), "--once"], on_report=again.update), 0)
            self.assertEqual(again["jobs"], [])
            inline = await server.call_tool("watch_jobs", {"resume_text": "Data Analyst\nExcel"})
            self.assertFalse(inline.is_error)
            self.assertEqual(inline.structured_content["jobs"], [])
            self.assertEqual(lookup.call_args_list, [call("Data Analyst", k) for k in ("job", "post", "web")] * 3)

    async def test_search_and_history_match_cli(self):
        from unittest.mock import patch
        from jobhawk import cli
        from jobhawk.mcp import make_server

        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "jobhawk.toml"
            config.write_text(
                'titles = ["Designer"]\n[[boards]]\nprovider = "lever"\n'
                'slug = "example"\ncompany = "Example"\n', encoding="utf-8"
            )
            server = make_server(config)
            jobs = [{"text": "Designer", "hostedUrl": f"https://example.com/{n}"}
                    for n in (1, 2)]
            self.enterContext(patch("jobhawk.boards.fetch", return_value=jobs))
            async with asyncio.timeout(10):
                first = await server.call_tool("search_jobs", {"limit": 1})
                self.assertFalse(first.is_error)
                self.assertEqual(first.structured_content["jobs"][0]["url"], jobs[0]["hostedUrl"])
                doc = {}
                code = cli.main(["search", "--config", str(config), "--limit", "1"],
                                on_report=doc.update)
                self.assertEqual(code, 0)
                self.assertEqual(doc, first.structured_content)
                more = await server.call_tool("search_jobs", {"new_only": True})
                self.assertEqual([j["url"] for j in more.structured_content["jobs"]],
                                 [jobs[1]["hostedUrl"]])

    async def test_discovery_uses_local_file_or_supplied_text_and_public_alerts(self):
        from unittest.mock import patch
        from jobhawk.mcp import make_server

        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        resume = folder / "resume.md"
        resume.write_text("Data Analyst\nSQL Excel", encoding="utf-8")
        server = make_server(folder / "missing.toml", resume)
        self.enterContext(patch("jobhawk.boards._fetch_json", side_effect=OSError("network disabled")))
        feed = self.enterContext(patch("jobhawk.discovery.read_himalayas", return_value=[]))
        board = self.enterContext(patch("jobhawk.boards.fetch", return_value={"jobs": [{
            "title": "Data Analyst", "id": 12, "absolute_url": "https://example.com/12"}]}))
        args = {"alert_links": ["https://boards.greenhouse.io/sample/jobs/12"]}
        async with asyncio.timeout(10):
            first = await server.call_tool("discover_jobs", args)
            self.assertFalse(first.is_error)
            self.assertEqual(first.structured_content["jobs"][0]["title"], "Data Analyst")
            self.assertEqual(board.call_count, 1)
            self.assertEqual(feed.call_args_list[0].args[0], "Data Analyst")
            repeat = dict(args, new_only=True, resume_text="Data Analyst SQL Excel")
            second = await server.call_tool("discover_jobs", repeat)
            self.assertFalse(second.is_error)
            self.assertEqual(second.structured_content["jobs"], [])
            self.assertEqual(second.structured_content["alerts_found"], 1)

    async def test_review_refuses_private_inputs_and_honors_each_offline_option(self):
        from unittest.mock import patch
        from jobhawk.mcp import make_server

        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        server = make_server(folder / "jobhawk.toml")
        url = "https://job-boards.greenhouse.io/example/jobs/123"
        fields = [{"label": "Portfolio", "type": "url"}]
        network = self.enterContext(patch("jobhawk.boards._fetch_json",
                                          side_effect=AssertionError("unexpected request")))
        async with asyncio.timeout(10):
            for args in [{"url": "http://example.com/private"}, {
                    "url": url, "fields": [{"label": "Email", "value": "private@example.org"}]}]:
                rejected = await server.call_tool("inspect_job", args)
                self.assertTrue(rejected.is_error)
                self.assertNotIn("private", rejected.content[0].text)
            bad_lead = await server.call_tool("linkedin_scout", {
                "resume_text": "Data Analyst", "saved": [{"url": "https://linkedin.com/in/private"}]})
            self.assertTrue(bad_lead.is_error)
            self.assertNotIn("private", bad_lead.content[0].text)
            for supplied in [{"fields": fields}, {"job_text": "Excel and SQL"}]:
                result = await server.call_tool("inspect_job", {"url": url, **supplied})
                self.assertFalse(result.is_error)
                self.assertEqual(result.structured_content["source"], "supplied")
        network.assert_not_called()
        self.assertEqual(list(folder.iterdir()), [])

    async def test_automatic_linkedin_search_uses_startup_resume(self):
        from unittest.mock import call, patch
        from jobhawk.mcp import make_server

        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        resume = folder / "resume.txt"
        resume.write_text("Data Analyst\nExcel", encoding="utf-8")
        server = make_server(folder / "no.toml", resume)
        lookup = self.enterContext(patch("jobhawk.webindex.lookup", return_value=[]))
        self.enterContext(patch("jobhawk.scout.sleep"))
        async with asyncio.timeout(10):
            scout = await server.call_tool("linkedin_scout", {})
            self.assertFalse(scout.is_error)
            self.assertEqual(scout.structured_content["source"], "exa")
            self.assertEqual(lookup.call_args_list, [call("Data Analyst", "job"), call("Data Analyst", "post")])
            offline = await server.call_tool("linkedin_scout", {"offline": True})
            self.assertFalse(offline.is_error)
            self.assertTrue(offline.structured_content["searches"])
            self.assertEqual(lookup.call_count, 2)
