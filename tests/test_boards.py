import http.client
import io
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from jobbird import boards, config, search
from jobbird.boards import BoardError, Posting
from jobbird.config import Board


def read(provider, payload):
    with patch.object(boards, "fetch", return_value=payload):
        return list(boards.read(Board(provider, "abc", "ABC")))


class ListingsTests(unittest.TestCase):
    def test_markup_attributes_never_count_as_matching_keywords(self):
        board = Board("greenhouse", "abc", "ABC")
        settings = config.Config(("Engineer",), (board,), keywords=("SQL", "Python"))
        for tag in ("center", "font", "svg", "job-section"):
            for content in (f'<{tag} class="SQL">Python</{tag}>',
                            f'<{tag} title="x > SQL">Python</{tag}>',
                            f'<{tag} title="x < SQL">Python</{tag}>',
                            f"<{tag} title='x < SQL'>Python</{tag}>",
                            f'&lt;{tag} class="SQL"&gt;Python&lt;/{tag}&gt;'):
                with self.subTest(content=content):
                    row = {"title": "Engineer", "absolute_url": "https://example.com/job",
                           "content": content}
                    job, = read("greenhouse", {"jobs": [row]})
                    self.assertEqual(job.description, "Python")
                    self.assertEqual(search.match(settings, board, job)[1]["score"], 1)

    def test_encoded_void_elements_with_boolean_attributes(self):
        for tag in ("input disabled", "hr hidden", "img hidden", "br hidden"):
            with self.subTest(tag=tag):
                row = {"title": "Engineer", "absolute_url": "https://example.com/job",
                       "content": f"&lt;{tag}&gt;Python"}
                job, = read("greenhouse", {"jobs": [row]})
                self.assertEqual(job.description, "Python")

    def test_greenhouse_letter_comparisons_match_plain_text_and_score(self):
        plain = "Keep p99 latency <SLO and SQL throughput >1000 QPS. Python."
        encoded = "Keep p99 latency &lt;SLO and SQL throughput &gt;1000 QPS. Python."
        row = {"title": "Engineer", "absolute_url": "https://example.com/job"}
        board = Board("greenhouse", "abc", "ABC")
        settings = config.Config(("Engineer",), (board,), keywords=("SQL", "Python"))
        expected, = read("greenhouse", {"jobs": [dict(row, contentPlain=plain)]})
        expected_match = search.match(settings, board, expected)
        self.assertEqual(expected_match[1]["score"], 2)
        for content in (
            encoded,
            f"&lt;P class=&quot;intro&quot;&gt;{encoded}&lt;/P&gt;",
            f"&lt;p&gt;{encoded.replace('&', '&amp;')}&lt;/p&gt;",
        ):
            with self.subTest(content=content):
                job, = read("greenhouse", {"jobs": [dict(row, content=content)]})
                self.assertEqual(search.match(settings, board, job), expected_match)
                self.assertEqual(job, expected)

    def test_html_comparisons_match_plain_text_and_score(self):
        plain = "Team size <10. SQL and Python. Experience >3 years."
        html = "<p>Team size &lt;10. SQL and Python. Experience &gt;3 years.</p>"
        encoded = "&lt;p&gt;Team size &amp;lt;10. SQL and Python. Experience &amp;gt;3 years.&lt;/p&gt;"
        url = "https://example.com/job"
        for provider, row in [
            ("greenhouse", {"title": "Engineer", "absolute_url": url, "content": html}),
            ("greenhouse", {"title": "Engineer", "absolute_url": url, "content": encoded.replace("&amp;", "&")}),
            ("greenhouse", {"title": "Engineer", "absolute_url": url, "content": encoded}),
            ("ashby", {"title": "Engineer", "jobUrl": url, "descriptionHtml": html}),
            ("lever", {"text": "Engineer", "hostedUrl": url, "description": html}),
        ]:
            with self.subTest(provider=provider, row=row):
                board = Board(provider, "abc", "ABC")
                settings = config.Config(("Engineer",), (board,), keywords=("SQL", "Python"))
                expected = Posting("Engineer", "", url, plain)
                job, = read(provider, [row] if provider == "lever" else {"jobs": [row]})
                self.assertEqual((job, search.match(settings, board, job)),
                                 (expected, search.match(settings, board, expected)))

    def test_ashby_public_only_secondary_locations_and_html(self):
        row = {"title": "Developer", "jobUrl": "https://jobs.ashbyhq.com/abc/1",
               "location": "NY", "secondaryLocations": [{"location": "Washington, DC"}, None],
               "isRemote": True, "descriptionHtml": "<p>C++ &amp; SQL</p>", "isListed": True}
        hidden = dict(row, title="Hidden", isListed=False)
        self.assertEqual(read("ashby", {"jobs": [hidden, row, dict(hidden, isListed="false")]}),
                         [Posting("Developer", "NY / Washington, DC / Remote", row["jobUrl"], "C++ & SQL")])
        self.assertEqual(read("ashby", {"jobs": [hidden]}), [])

    def test_lever_sections_and_missing_fields(self):
        row = {"id": "p1", "text": "Sales", "hostedUrl": "https://jobs.lever.co/abc/1",
               "categories": {"location": "Paris", "allLocations": ["Paris", "Lyon"]},
               "descriptionPlain": "Partner", "description": "ignore",
               "lists": [None, {"text": "Skills", "content": "<li>SQL</li>"}],
               "additionalPlain": "Travel"}
        minimal = {"text": "Designer", "hostedUrl": "https://jobs.lever.co/abc/2", "categories": None}
        self.assertEqual(read("lever", [None, row, {}, minimal]), [
            Posting("Sales", "Paris / Lyon", row["hostedUrl"], "Partner Skills SQL Travel", "p1"),
            Posting("Designer", "", minimal["hostedUrl"]),
        ])

    def test_greenhouse_safe_fields_and_links(self):
        safe = "https://stripe.com/jobs/listing/abc/1?gh_jid=123"
        row = {"title": "\x1b[31mEngineer\x1b[0m\nII\u202e", "absolute_url": safe, "id": 42,
               "location": {"name": "US\x07\nCA"}, "content": "&lt;p&gt;C++&lt;/p&gt;"}
        bad = ["http://example.com", "https://", "javascript:alert(1)", "https://user@example.com",
               "https://example.com/\x1b[0m", "https://example.com\\evil", "https://[",
               "https://example.com/\u202e", "https://example.com/a b", None]
        jobs = [dict(row, absolute_url=url) for url in bad] + [row]
        self.assertEqual(read("greenhouse", {"jobs": jobs}),
                         [Posting("Engineer II", "US CA", safe, "C++", "42")])

    def test_invalid_shape_or_too_many_jobs_is_a_board_failure(self):
        for payload in [None, [], {}, {"jobs": True}, {"jobs": [None, {}]},
                        {"jobs": [{}] * (boards.MAX_JOBS + 1)}]:
            with self.subTest(payload_type=type(payload)), self.assertRaises(BoardError):
                read("greenhouse", payload)


def response(data, status=200, headers=b""):
    wire = b"HTTP/1.1 %d Status\r\n" % status + headers + b"\r\n" + data
    sock = Mock()
    sock.makefile.return_value = io.BytesIO(wire)
    reply = http.client.HTTPResponse(sock)
    reply.begin()
    return reply


class RequestTests(unittest.TestCase):
    def setUp(self):
        factory = patch("http.client.HTTPSConnection")
        self.https = factory.start()
        self.addCleanup(factory.stop)
        self.connection = self.https.return_value
        self.board = Board("lever", "abc", "ABC")

    def test_example_config_gets_only_fixed_endpoints(self):
        path = Path(__file__).resolve().parents[1] / "jobbird.example.toml"
        settings = config.load(path)
        expected = [
            ("boards-api.greenhouse.io", "/v1/boards/stripe/jobs?content=true"),
            ("api.ashbyhq.com", "/posting-api/job-board/linear"),
            ("api.lever.co", "/v0/postings/matchgroup?mode=json"),
        ]
        for board, (host, route) in zip(settings.boards, expected, strict=True):
            self.https.reset_mock()
            data = b"[]" if board.provider == "lever" else b'{"jobs":[]}'
            self.connection.getresponse.return_value = response(data)
            self.assertEqual(list(boards.read(board)), [])
            self.https.assert_called_once_with(host, timeout=8)
            self.connection.request.assert_called_once_with("GET", route, headers={"Accept": "application/json"})
            self.connection.close.assert_called_once_with()

    def test_no_redirect_and_bounded_payload(self):
        for reply, reason in [
            (response(b"", 302, b"Location: https://example.com\r\n"), "HTTP 302"),
            (response(b"[]", headers=b"Content-Length: 3\r\n"), "Incomplete"),
            (response(b"[]", headers=b"Content-Length: 8\r\n"), "exceeds"),
            (response(b"[      ]"), "exceeds"),
            (response(b"bad"), "Invalid JSON"),
        ]:
            self.https.reset_mock()
            self.connection.getresponse.return_value = reply
            with patch.object(boards, "MAX_BYTES", 7), self.assertRaisesRegex(BoardError, reason):
                boards.fetch(self.board)
            self.https.assert_called_once()
            self.connection.request.assert_called_once()
            self.connection.close.assert_called_once()

    def test_deadline_and_network_failure(self):
        self.connection.getresponse.return_value = response(b"[]")
        with patch.object(boards, "monotonic", side_effect=[0, 16]):
            with self.assertRaisesRegex(BoardError, "timed out"):
                boards.fetch(self.board)
        self.connection.getresponse.side_effect = OSError("private diagnostic")
        with self.assertRaisesRegex(BoardError, "^Could not read board$"):
            boards.fetch(self.board)
