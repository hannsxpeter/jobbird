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
    async def test_stdio_tools(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        with tempfile.TemporaryDirectory() as folder:
            missing = str(Path(folder) / "no profile.toml")
            server = StdioServerParameters(
                command=sys.executable, args=["-m", "jobbird.mcp", "--config", missing]
            )
            async with asyncio.timeout(30), stdio_client(server) as (reader, writer):
                async with ClientSession(reader, writer) as client:
                    await client.initialize()
                    tools = {t.name: t for t in (await client.list_tools()).tools}
                    self.assertEqual(set(tools), {"search_jobs", "demo_jobs"})
                    self.assertEqual(set(tools["search_jobs"].input_schema["properties"]),
                                     {"limit", "new_only"})
                    demo = await client.call_tool("demo_jobs", {})
                    self.assertFalse(demo.is_error)
                    self.assertTrue(demo.structured_content["sample"])
                    self.assertTrue(demo.structured_content["jobs"])
                    self.assertEqual(json.loads(demo.content[0].text), demo.structured_content)
                    failed = await client.call_tool("search_jobs", {"new_only": True, "limit": 1})
                    self.assertTrue(failed.is_error)
                    self.assertTrue(json.loads(failed.content[0].text)["errors"])
                    for bad in (0, -1, 101, True, "all"):
                        invalid = await client.call_tool("search_jobs", {"limit": bad})
                        self.assertTrue(invalid.is_error)
                        self.assertIn("limit", invalid.content[0].text.lower())
            self.assertEqual(list(Path(folder).iterdir()), [])

    async def test_search_and_history_match_cli(self):
        from unittest.mock import patch
        from jobbird import cli
        from jobbird.mcp import make_server

        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "jobbird.toml"
            config.write_text(
                'titles = ["Designer"]\n[[boards]]\nprovider = "lever"\n'
                'slug = "example"\ncompany = "Example"\n', encoding="utf-8"
            )
            server = make_server(config)
            jobs = [{"text": "Designer", "hostedUrl": f"https://example.com/{n}"}
                    for n in (1, 2)]
            self.enterContext(patch("jobbird.boards.fetch", return_value=jobs))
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
