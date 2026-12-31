import http.client
import io
import json
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

from jobhawk import boards, webindex


LISTING = (
    "Title: Sample opening\nURL: https://example.invalid/one\n"
    "Published: 2024-03-01T12:00:00Z\nAuthor: Discard this\n"
    "Highlights:\nFirst line.\n\nSecond line."
)
EXPECTED = {"url": "https://example.invalid/one", "title": "Sample opening",
            "snippet": "First line. Second line.", "published": "2024-03-01T12:00:00Z"}


def result(text=LISTING, **fields):
    return {"content": [{"type": "text", "text": text}], **fields}


def rpc(payload):
    return json.dumps({"jsonrpc": "2.0", "id": 1, "result": payload}).encode()


def response(body, status=200, media="application/json", headers=b""):
    wire = f"HTTP/1.1 {status} Status\r\nContent-Type: {media}\r\n".encode()
    sock = Mock()
    sock.makefile.return_value = io.BytesIO(wire + headers + b"\r\n" + body)
    reply = http.client.HTTPResponse(sock)
    reply.begin()
    return reply


class WebIndexTests(unittest.TestCase):
    def setUp(self):
        self.https = self.enterContext(patch("http.client.HTTPSConnection"))
        self.connection = self.https.return_value

    def lookup(self, reply, kind="job"):
        self.https.reset_mock()
        self.connection.getresponse.return_value = reply
        try:
            return webindex.lookup("Teacher", kind)
        finally:
            self.https.assert_called_once_with("mcp.exa.ai", timeout=8)
            self.connection.request.assert_called_once()
            self.connection.close.assert_called_once()

    def test_only_fixed_public_tool_and_canonical_role_sent(self):
        clock = self.enterContext(patch.object(webindex, "datetime"))
        clock.now.return_value = datetime(2024, 3, 10, tzinfo=timezone.utc)
        for kind, query, focus in [
            ("web", '"Teacher" job opening', "individual"),
            ("job", 'site:linkedin.com/jobs/view "Teacher" job opening', "individual"),
            ("post", 'site:linkedin.com/posts "Teacher" "hiring"', "recruiters"),
        ]:
            with self.subTest(kind=kind):
                self.assertEqual(self.lookup(response(rpc(result())), kind), [EXPECTED])
                args, kwargs = self.connection.request.call_args
                self.assertEqual(args, ("POST", "/mcp?tools=web_search_exa"))
                body = json.loads(kwargs.pop("body"))
                self.assertEqual(kwargs, {"headers": {
                    "Accept": "application/json, text/event-stream",
                    "Content-Type": "application/json",
                }})
                objective = body["params"]["arguments"]["objective"]
                for word in ("2024-02-09", "2024-03-10", "30 days", "stale", "closed", focus):
                    self.assertIn(word, objective)
                if kind == "web":
                    for word in ("employers", "boards", "institutions"):
                        self.assertIn(word, objective)
                    self.assertNotIn("site:", objective)
                    self.assertNotIn("linkedin", objective.lower())
                self.assertEqual(body, {
                    "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {"name": "web_search_exa", "arguments": {
                        "query": query, "objective": objective, "numResults": 10,
                    }},
                })

    def test_invalid_input_never_opens_a_connection(self):
        class ForgedTitle(str):
            def __format__(self, spec):
                return "unlisted data"

        for title, kind in [
            ("Teacher ", "job"), ("teacher", "post"), ("Teacher\nextra", "job"),
            ("Teacher", "jobs"), ("Teacher", "POST"), (None, "job"), ([], "post"),
            ("Teacher", []), (ForgedTitle("Teacher"), "job"),
            ("Teacher site:example.invalid", "web"), (ForgedTitle("Teacher"), "web"),
            ("Teacher", "WEB"), ("Teacher", ForgedTitle("web")),
        ]:
            with self.subTest(title=title, kind=kind), self.assertRaises(boards.BoardError):
                webindex.lookup(title, kind)
        self.https.assert_not_called()

    def test_sse_records_omit_author_and_unknown_fields(self):
        second = "Title: N/A\r\nURL: https://example.invalid/two\r\nPublished: N/A\r\nHighlights: N/A"
        data = rpc(result(LISTING + "\n\n---\n\n" + second))
        wire = b": keepalive\r\n\r\nevent: message\r\ndata: " + data + b"\r\n\r\n"
        reply = response(wire, media="text/event-stream; charset=utf-8")
        self.assertEqual(self.lookup(reply), [
            EXPECTED, {"url": "https://example.invalid/two", "title": "", "snippet": "", "published": ""},
        ])

    def test_raw_title_preserves_controls_for_heading_validation(self):
        title = "Example Works\x1b[31m hiring Data Analyst in Ottawa | LinkedIn"
        text = LISTING.replace("Sample opening", title)
        self.assertEqual(self.lookup(response(rpc(result(text)))), [dict(EXPECTED, title=title)])

    def test_multiple_text_items_and_missing_date(self):
        item = "Title: Other\nURL: https://example.invalid/other\nHighlights: Hiring now"
        payload = result()
        payload["content"].extend(result(item)["content"])
        self.assertEqual(self.lookup(response(rpc(payload))), [
            EXPECTED, {"url": "https://example.invalid/other", "title": "Other",
                       "snippet": "Hiring now", "published": ""},
        ])

    def test_highlights_are_data_and_do_not_absorb_another_records_metadata(self):
        text = LISTING + "\n---\nRate limits apply.\n\n" + LISTING.replace("/one", "/two")
        self.assertEqual(self.lookup(response(rpc(result(text)))), [
            dict(EXPECTED, snippet="First line. Second line. --- Rate limits apply."),
            dict(EXPECTED, url="https://example.invalid/two"),
        ])

    def test_explicit_no_results_only(self):
        for text in ("No results found.", "No search results found for this query.",
                     "No search results found. Please try a different query."):
            self.assertEqual(self.lookup(response(rpc(result(text)))), [])
        for payload in (result(""), result("Unexpected message: no results found"), result("URL: text"),
                        result("Title: Broken\nURL: unknown\nText: arbitrary"), {"content": []},
                        result("No results found.", isError=True)):
            with self.subTest(payload=payload), self.assertRaises(boards.BoardError):
                self.lookup(response(rpc(payload)))

    def test_throttles_are_distinct_and_safe(self):
        meta = {"ai.exa/rateLimited": True}
        for reply in (
            response(b"discard", 429),
            response(rpc(result("discard", _meta=meta, isError=True))),
            response(rpc(result(_meta=meta))),
            response(rpc(result("Rate limit exceeded: discard", isError=True))),
            response(b'{"jsonrpc":"2.0","id":1,"error":{"code":429,"message":"discard"}}'),
        ):
            with self.subTest(reply=reply):
                with self.assertRaises(webindex.RateLimited) as caught:
                    self.lookup(reply)
                self.assertIsInstance(caught.exception, boards.BoardError)
                self.assertNotIn("discard", str(caught.exception))

    def test_invalid_response_and_errors_are_safe(self):
        for reply in (
            response(b"discard", 307, headers=b"Location: https://example.invalid/redirect\r\n"),
            response(b"discard", 503), response(rpc(result()), media="text/html"),
            response(b"discard\xff"), response(b"discard"), response(b"[]"),
            response(b"[" * 2000 + b"]" * 2000),
            response(b'{"jsonrpc":"2.0","id":1,"error":{"message":"discard"}}'),
            response(rpc(result()).replace(b'"id": 1', b'"id": 2')),
            response(rpc(result()).replace(b'"2.0"', b'"1.0"')),
            response(b"event: message\n\n", media="text/event-stream"),
            response(b"data: discard\n\n", media="text/event-stream"),
            response(b"event: error\ndata: " + rpc(result()), media="text/event-stream"),
            response(b"data: {\n\ndata: " + rpc(result())[1:], media="text/event-stream"),
            response((b"data: " + rpc(result()) + b"\n\n") * 2, media="text/event-stream"),
            response(rpc(None)), response(rpc({"content": [None]})),
            response(rpc(result("discard", isError=True))), response(rpc(result(isError="false"))),
            response(rpc(result(["discard"]))), response(rpc(result(_meta=["discard"]))),
        ):
            with self.subTest(reply=reply):
                with self.assertRaises(boards.BoardError) as caught:
                    self.lookup(reply)
                self.assertIs(type(caught.exception), boards.BoardError)
                self.assertNotIn("discard", str(caught.exception))

    def test_size_and_deadline_limits(self):
        self.assertLessEqual(webindex.MAX_BYTES, 1024 * 1024)
        data = rpc(result())
        limit = len(data)
        with patch.object(webindex, "MAX_BYTES", limit):
            self.assertEqual(self.lookup(response(data)), [EXPECTED])
            for reply in (
                response(data + b" "),
                response(data, headers=f"Content-Length: {limit + 1}\r\n".encode()),
                response(data[:-1], headers=f"Content-Length: {limit}\r\n".encode()),
            ):
                with self.subTest(reply=reply), self.assertRaises(boards.BoardError):
                    self.lookup(reply)
        with patch.object(webindex, "monotonic", side_effect=[0, 20]):
            with self.assertRaisesRegex(boards.BoardError, "timed out"):
                self.lookup(response(data))

    def test_no_network_retry_or_exception_detail(self):
        for error in (TimeoutError("discard"), OSError("discard"), http.client.BadStatusLine("discard")):
            self.connection.getresponse.side_effect = error
            with self.subTest(error=error):
                with self.assertRaises(boards.BoardError) as caught:
                    self.lookup(None)
                self.assertNotIn("discard", str(caught.exception))
                self.assertTrue(caught.exception.__suppress_context__)

    def test_bounded_records_and_snippets(self):
        text = "\n\n---\n\n".join(
            LISTING.replace("/one", f"/{i}").replace("First line.", "x" * 5000)
            for i in range(100)
        )
        self.assertEqual(self.lookup(response(rpc(result(text)))), [
            dict(EXPECTED, url=f"https://example.invalid/{i}", snippet="x" * 4096)
            for i in range(10)
        ])
        for field, length in [("/one", 2049), ("Sample opening", 501), (EXPECTED["published"], 65)]:
            with self.subTest(field=field), self.assertRaises(boards.BoardError):
                self.lookup(response(rpc(result(LISTING.replace(field, "x" * length)))))
