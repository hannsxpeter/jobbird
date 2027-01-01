"""Fictional local pay estimates. No runner enrollment, accounts or network."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from jobhawk import boards, cli, dna, hunt, pay, pilot, pipeline, plans, reports, shortlist


TITLE = "Systems Analyst"
CV = TITLE + "\nBuilt fictional SQL dashboards.\nPrivateCanary"
LOCATION = "Ottawa, ON"
URL = "https://jobs.lever.co/museum/aa000000-11bb-22cc-33dd-000000000000"
BAND = "Base salary CAD 90,000 to 120,000 per year."
ASK = dict(expected=173291, minimum=150000, currency="CAD")
REFERENCE = dict(role=TITLE, location="London, UK", currency="GBP", low=35000, median=48000,
                 high=56000, source="Fictional survey 2025")


class PayTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}))
        self.enterContext(patch("pathlib.Path.home", return_value=self.home))
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError))

    def test_annual_market_and_fallback(self):
        result = pay.estimate(TITLE, LOCATION)
        self.assertEqual((result["basis"], result["currency"], result["range"], result["expected"]),
                         ("market", "CAD", [88005, 133848], 112008))
        market = result["market"]
        self.assertEqual((market["code"], market["region"], market["fallback"], market["hours_per_week"]),
                         ("21222", "Ottawa", False, 40))
        for part in ("Job Bank", "2024-2025", "Ottawa", "40", "52"):
            self.assertIn(part, pay.describe(result))
        result = pay.estimate("ServiceNow Business Analyst", "Ottawa, Ontario, Canada",
                              profile={"hours_per_week": 37.5})
        self.assertEqual(result["market"]["code"], "21221")
        self.assertEqual(result["expected"], round(48.72 * 37.5 * 52))
        for role, location, region, code in (
            ("Software Engineer", "Toronto", "Toronto", "21231"),
            ("Software Developer", "Montréal, QC", "Montréal", "21232"),
            ("Web Designer", "Ottawa, ON", "Ontario", "21233"),
            ("Web Designer", "Halifax, NS", "Canada", "21233"),
            ("Electrician", "Alberta", "Alberta", "72200"),
            ("Registered Nurse", "Remote (Canada)", "Canada", "31301"),
            ("Carpenter", "Winnipeg, MB", "Winnipeg", "72310"),
        ):
            with self.subTest(role=role, location=location):
                result = pay.estimate(role, location)
                m = result["market"]
                self.assertEqual((m["code"], m["region"], m["fallback"]), (code, region, role == "Web Designer"))
                if m["fallback"]:
                    self.assertIn("fallback", pay.describe(result).lower())

    def test_exact_it_roles_in_both_markets(self):
        for title, noc, soc in (
            ("IT Project Manager", "21222", "13-1082"),
            ("Information Technology Project Manager", "21222", "13-1082"),
            ("IT Support Analyst", "22221", "15-1232"),
            ("Desktop Support Analyst", "22221", "15-1232"),
            ("ServiceNow Business Systems Analyst", "21221", "15-1211"),
            ("Business Analyst - ServiceNow", "21221", "15-1211"),
            ("Business Analyst (ServiceNow)", "21221", "15-1211"),
            ("Software Engineering Lead", "21231", "15-1252"),
        ):
            with self.subTest(title=title):
                self.assertEqual([pay.estimate(title, place)["market"]["code"] for place in (LOCATION, "USA")],
                                 [noc, soc])
        for title in ("Product Manager", "Technology Lead", "Business Analyst - Sales",
                      "Business Analyst (ServiceNow) Recruiter"):
            for place in (LOCATION, "USA"):
                self.assertIsNone(pay.estimate(title, place)["market"])

    def test_us_and_unsupported_markets(self):
        for location in ("United States", "Seattle, WA", "New York, NY, USA", "Austin, Texas",
                         "San Francisco, CA", "US Remote", "California", "Denver, USA", "Chicago IL"):
            with self.subTest(location=location):
                result = pay.estimate("Software Engineer", location, profile={"hours_per_week": 30})
                self.assertEqual((result["currency"], result["range"], result["expected"]),
                                 ("USD", [105210, 171980], 135980))
                for part in ("BLS", "2025", "United States", "15-1252"):
                    self.assertIn(part, pay.describe(result))
        for location in ("", "CA", "Remote", "London", "London UK", "London, UK", "Ontario CA",
                         "Berlin, DE", "Toronto, BC", "Toronto, ON, USA", "Canada / USA", "Seattle, ON",
                         "Perth WA", "Amsterdam, NL", "Lima, PE", "Toronto, US", "Ottawa, ON, Seattle, WA",
                         "Toronto, ON / London, UK", "Paris, France", "Vancouver, BC / Seattle, WA"):
            with self.subTest(location=location):
                self.assertIsNone(pay.estimate(TITLE, location)["expected"])
        for role in ("Manager", "Piano Teacher", "Industrial Electrician", "Software Engineer Recruiter"):
            self.assertIsNone(pay.estimate(role, LOCATION)["expected"])
        self.assertEqual(pay.estimate(TITLE, "Remote", profile={"location": LOCATION})["expected"], 112008)
        self.assertIsNone(pay.estimate(TITLE, "London UK", profile={"location": LOCATION})["expected"])

    def test_ambiguous_regions_need_a_matching_city_or_country(self):
        for place in ("Tbilisi, Georgia", "Bratislava, SK", "SK", "Paperford, NU", "Paperford, YT",
                      "Paperford, NT", "Regina, SK, USA", "Toronto, SK, Canada", "Atlanta, Georgia, Canada",
                      "Seattle, Georgia, USA", "Paperford, Georgia, Canada", "Paperford, SK, USA"):
            with self.subTest(place=place):
                result = pay.estimate(TITLE, place)
                self.assertEqual((result["market"], result["expected"], result["range"]), (None, None, None))
                override = pay.estimate(TITLE, place, profile=ASK)
                self.assertEqual((override["currency"], override["expected"], override["market"]),
                                 ("CAD", 173291, None))
        for place, currency, region in (
            ("Regina, SK", "CAD", "Regina-Moose Mountain"),
            ("Toronto, Ontario, Canada", "CAD", "Toronto"),
            ("Paperford, SK, Canada", "CAD", "Saskatchewan"),
            ("SK, Canada", "CAD", "Saskatchewan"),
            ("Canada", "CAD", "Canada"),
            ("Atlanta, Georgia", "USD", "United States (national)"),
            ("Paperford, Georgia, USA", "USD", "United States (national)"),
            ("United States", "USD", "United States (national)"),
        ):
            with self.subTest(place=place):
                market = pay.estimate(TITLE, place)["market"]
                self.assertEqual((market["currency"], market["region"]), (currency, region))

    def test_city_names_shared_by_multiple_states(self):
        national = pay.estimate(TITLE, "United States")
        for place in ("Columbus, GA, USA", "Albany, Georgia, USA", "Columbus, Georgia", "Albany, GA",
                      "Columbus, OH", "Columbus, Ohio, USA", "Albany, NY", "Albany, New York, USA"):
            with self.subTest(place=place):
                self.assertEqual(pay.estimate(TITLE, place), national)
        for place in ("Paperford, Georgia", "Paperford, GA", "Seattle, GA, USA",
                      "Columbus, GA, Canada", "Albany, Georgia, Canada"):
            with self.subTest(place=place):
                self.assertIsNone(pay.estimate(TITLE, place)["market"])

    def test_relevant_experience_only(self):
        for text in ("I am 52 years old", "22 years of experience", "8 years as a Chef",
                     "No 8 years as a Systems Analyst", "8 years as a Systems Analyst required",
                     "1992-2025 Systems Analyst", "8 years as a Systems Analyst\n1 year as a Systems Analyst"):
            with self.subTest(text=text):
                self.assertEqual(pay.estimate(TITLE, LOCATION, text=text)["expected"], 112008)
        senior = pay.estimate("Senior Systems Analyst", LOCATION)
        self.assertEqual(senior["expected"], 122928)
        self.assertIn("senior", senior["method"].lower())
        experienced = pay.estimate(TITLE, LOCATION, text="8 years of experience as a Systems Analyst.")
        self.assertEqual(experienced["expected"], 122928)
        self.assertIn("CV", experienced["method"])
        self.assertEqual(pay.estimate(TITLE, LOCATION, text="Systems Analyst with 8 years of experience")["expected"],
                         experienced["expected"])
        novice = pay.estimate(TITLE, LOCATION, text="8 years as a Systems Analyst", profile={"years": 1})
        self.assertEqual(novice["expected"], round((88005 + 112008) / 2))
        self.assertIn("1", novice["method"])
        self.assertLess(pay.estimate("Junior Systems Analyst", LOCATION)["expected"], 112008)

    def test_annual_base_only_and_median_clamp(self):
        result = pay.estimate(TITLE, LOCATION, verified=BAND)
        self.assertEqual((result["basis"], result["expected"], result["range"], result["range_currency"]),
                         ("posted", 112008, [90000, 120000], "CAD"))
        self.assertIn("median", result["method"])
        self.assertEqual(pay.estimate(TITLE, LOCATION, verified=BAND.replace("120,000", "94,000"))["expected"],
                         94000)
        us = pay.estimate(TITLE, "Remote", verified="Annual base salary range: USD $80,000 - $105,000.")
        self.assertEqual((us["expected"], us["currency"]), (92500, "USD"))
        self.assertIn("midpoint", us["method"])
        for body in ("Bonus CAD 90,000 to 120,000 per year", BAND.replace("CAD ", "$"),
                     BAND.replace("CAD ", ""), BAND.replace("to ", "to USD "),
                     BAND.replace(" per year", ""), BAND.replace("per year", "per month"),
                     BAND.replace("90,000", "90,000 hourly"), BAND.replace("90,000", "190,000"),
                     BAND.replace("90,000", "90,0"), BAND.replace("per year", "per year plus bonus"),
                     "No " + BAND, BAND + " " + BAND, BAND + " Base salary EUR 40,000 to 50,000 per year.",
                     BAND + " USD 60,000 to 95,000 per year.", BAND + " $45 per hour.",
                     BAND.replace("90,000", "90k"), BAND.replace("CAD", "USD CAD"),
                     BAND + "x" * 100001):
            with self.subTest(body=body[:80]):
                self.assertIsNone(pay.estimate(TITLE, verified=body)["expected"])

    def test_override_conflicts_and_currencies(self):
        result = pay.estimate(TITLE, LOCATION, profile=ASK, verified=BAND)
        self.assertEqual((result["expected"], result["range"]), (173291, [90000, 120000]))
        self.assertIn("minimum", " ".join(result["warnings"]))
        self.assertIn("outside", " ".join(result["warnings"]))
        self.assertEqual(pay.estimate(TITLE, profile=ASK)["expected"], 173291)
        floor = dict(minimum=150000, currency="CAD")
        self.assertEqual(pay.estimate(TITLE, LOCATION, profile=floor)["expected"], 150000)
        self.assertEqual(pay.estimate(TITLE, LOCATION, profile=floor, verified=BAND)["expected"], 150000)
        opted = dict(floor, allow_below_minimum=True)
        self.assertEqual(pay.estimate(TITLE, LOCATION, profile=opted, verified=BAND)["expected"], 120000)
        self.assertEqual(pay.estimate(TITLE, LOCATION, profile=opted)["expected"], 150000)
        foreign = BAND.replace("CAD", "USD")
        result = pay.estimate(TITLE, LOCATION, verified=foreign)
        self.assertEqual((result["currency"], result["expected"]), ("USD", 105000))
        result = pay.estimate(TITLE, LOCATION, verified=foreign, profile=ASK)
        self.assertEqual((result["expected"], result["currency"], result["range_currency"]),
                         (173291, "CAD", "USD"))
        self.assertNotIn("outside", " ".join(result["warnings"]))
        self.assertIn("currenc", " ".join(result["warnings"]).lower())

    def test_explicit_expectation_wins_even_when_lower_automatic_suggestions_are_allowed(self):
        explicit = dict(ASK, allow_below_minimum=True)
        for source in (dict(verified=BAND), dict(supplied=BAND)):
            with self.subTest(source=source):
                result = pay.estimate(TITLE, LOCATION, profile=explicit, **source)
                self.assertEqual((result["expected"], result["minimum"], result["method"]),
                                 (173291, 150000, "explicit expectation"))
                self.assertEqual(result["warnings"], ["Range below your minimum.", "Expectation outside range."])

    def test_labelled_local_market_is_scoped(self):
        profile = {"market": REFERENCE}
        result = pay.estimate(TITLE, "London, UK", profile=profile)
        self.assertEqual((result["expected"], result["currency"]), (48000, "GBP"))
        self.assertIn(REFERENCE["source"], pay.describe(result))
        for title, location in (("Chef", "London, UK"), (TITLE, "Paris, France"), (TITLE, "Remote")):
            self.assertIsNone(pay.estimate(title, location, profile=profile)["expected"])

    def test_strict_profile_and_plan(self):
        cv = self.home / "cv.txt"
        cv.write_text(CV, encoding="utf-8")
        track = dict(cv=cv.name, title=TITLE)
        plain = plans.configure({"tracks": [track]}, self.home)
        configured = plans.configure({"tracks": [dict(track, salary=ASK)]}, self.home)
        self.assertEqual(configured["tracks"][0].pop("salary"), ASK)
        self.assertEqual(plain, configured)
        for invalid in (None, [], {"expected": 120000}, {"minimum": 50000}, {"currency": "ZZZ"},
                        {"years": -1}, {"years": True}, {"years": float("nan")}, {"years": 1000},
                        {"hours_per_week": 0}, {"hours_per_week": 169}, {"hours_per_week": "40"},
                        {"allow_below_minimum": 1}, {"allow_below_minimum": True}, {"location": "NY\nCA"},
                        dict(ASK, submit=True), dict(ASK, expected=True), dict(ASK, minimum=180000),
                        dict(ASK, minimum=float("inf")), dict(ASK, expected=-1), dict(ASK, currency=[]),
                        dict(market=dict(REFERENCE, source="")), dict(market=dict(REFERENCE, median=60000))):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    pay.validate(invalid)
                with self.assertRaises(ValueError):
                    plans.configure({"tracks": [dict(track, salary=invalid)]}, self.home)

    def test_missing_or_corrupt_benchmark_and_bad_display(self):
        for data in (b"{}", b"[" * 5000, b"x" * 70000, None):
            with self.subTest(size=len(data or b"")), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                if data:
                    (root / "wages.json").write_bytes(data)
                pay._wages.cache_clear()
                self.addCleanup(pay._wages.cache_clear)
                with patch("jobhawk.pay.resources.files", return_value=root):
                    self.assertIsNone(pay.estimate(TITLE, LOCATION)["expected"])
                    self.assertEqual(pay.estimate(TITLE, LOCATION, profile=ASK)["expected"], ASK["expected"])
                    self.assertEqual(pay.estimate(TITLE, LOCATION, verified=BAND)["expected"], 105000)
        for bad in (True, 1.0, [], {"expected": [], "method": "\x1b[31m"}):
            self.assertNotIn("\x1b", reports.render(dict(jobs=[dict(status="held", salary=bad)])))

    def test_verified_pairs_are_exact_and_unambiguous(self):
        jobs = [dict(title=TITLE, location="", url=URL), dict(title=TITLE, location="", url=URL + "x")]
        for evidence, amount in (([(BAND, URL)], 105000), ([(BAND, URL + "/")], None),
                                 ([(BAND, URL), ("different", URL)], None), ([(BAND, URL), (BAND, [])], None)):
            enriched = pay.annotate(jobs, CV, {}, evidence)
            self.assertEqual([j["salary"]["expected"] for j in enriched], [amount, None])
            self.assertNotIn("salary", jobs[0])
            self.assertNotIn("PrivateCanary", str(enriched))
        lead = dict(jobs[0], decision=dict(status="unverified"))
        self.assertIsNone(pay.annotate([lead], CV, {}, [(BAND, URL)])[0]["salary"]["expected"])

    def invoke(self, *args, code=0):
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            self.assertEqual(cli.main(list(map(str, args))), code, err.getvalue())
        return out.getvalue()

    def profile_report(self, text, *flags):
        cv = self.home / "fiction.txt"
        cv.write_text(text, encoding="utf-8")
        return json.loads(self.invoke("profile", cv, "--location", LOCATION, "--json", *flags))

    def test_profile_uses_exact_title_without_changing_dna(self):
        for text, title, expected in (
            ("River Quill\nWeb Developer\nBuilt fictional sites.", "Web Developer", 92997),
            ("Senior Systems Analyst", "Senior Systems Analyst", 122928),
            ("Experience\nWeb Developer | Paper Studio | 2021 - present", "Web Developer", 92997),
            ("Experience\nTitle: Web Developer\nCompany: Paper Labs", "Web Developer", 92997),
            ("Experience\nWeb Developer at Paper Museum", "Web Developer", 92997),
            ("Experience\nSenior Systems Analyst | 2024 - present", "Senior Systems Analyst", 122928),
            ("Experience\nTitle: Senior Systems Analyst\nCompany: Paper Labs", "Senior Systems Analyst", 122928),
            ("Systems Analyst\nTarget role: Web Developer", "Web Developer", 92997),
        ):
            with self.subTest(text=text):
                report = self.profile_report(text)
                self.assertEqual(report["roles"], dna.build(text)["roles"])
                self.assertEqual(report["salary"]["expected"], expected)
                self.assertEqual(report["salary"], pay.estimate(title, LOCATION, text=text))

    def test_profile_abstains_on_broad_or_ambiguous_evidence(self):
        for text in ("Marketing Coordinator", "Industrial Electrician", "Experience\nTitle: Industrial Electrician",
                     "Skills: SQL, Excel", "Skills\nWeb Developer",
                     "I assisted as a Web Developer", "Never worked as a Senior Systems Analyst",
                     "Web Developer Assistant", "Assistant Web Developer", "Web Developer - Trainee",
                     "Web Developer | Part Time", "Senior Systems Analyst (training)",
                     "Title: Web Developer | Assistant", "Experience\nWeb Developer | Paper Studio | Assistant",
                     "Web Developer\nSystems Analyst", "Target roles: Web Developer and Systems Analyst",
                     "Target role: Marketing Coordinator\nExperience\nSystems Analyst | Paper Labs | 2020-2024"):
            with self.subTest(text=text):
                salary = self.profile_report(text)["salary"]
                self.assertEqual((salary["expected"], salary["market"], salary["range"]), (None, None, None))

    def test_profile_title_is_local_and_explicit_inputs_win(self):
        report = self.profile_report("Web Developer", "--save")
        self.assertEqual(report["salary"]["expected"], 92997)
        saved, = self.home.rglob("dna.json")
        snapshot = json.loads(saved.read_text(encoding="utf-8"))
        self.assertEqual(snapshot["roles"][0]["title"], "Software Engineer")
        self.assertNotIn("salary", snapshot)
        explicit = self.profile_report("Target role: Web Developer", "--role", TITLE)
        self.assertEqual(explicit["salary"]["expected"], 112008)
        prefs = self.home / "salary.json"
        prefs.write_text(json.dumps(ASK), encoding="utf-8")
        unknown = self.profile_report("Marketing Coordinator", "--salary-profile", prefs)
        self.assertEqual((unknown["salary"]["expected"], unknown["salary"]["market"]), (173291, None))

    def test_profile_cli_keeps_saved_dna_clean(self):
        cv, body, prefs = (self.home / name for name in ("cv.txt", "job.txt", "pay.json"))
        cv.write_text(CV, encoding="utf-8")
        body.write_text(BAND, encoding="utf-8")
        prefs.write_text(json.dumps(ASK), encoding="utf-8")
        args = ["profile", cv, "--role", TITLE, "--location", LOCATION]
        self.assertIn("112,008", self.invoke(*args))
        result = json.loads(self.invoke(*args, "--job", body, "--salary-profile", prefs, "--save", "--json"))
        self.assertEqual((result["salary"]["expected"], result["salary"]["basis"]), (173291, "supplied"))
        self.assertIn("unverified", result["salary"]["source"].lower())
        self.assertNotIn("PrivateCanary", str(result["salary"]))
        saved, = self.home.rglob("dna.json")
        self.assertNotIn("173291", saved.read_text(encoding="utf-8"))
        self.assertNotIn("salary", dna.build(CV, roles=[TITLE]))
        for invalid in ('{"years":1,"years":2}', '{"years":NaN}', '{"expected":173291}', 'null', '{}' + ' ' * 131072):
            prefs.write_text(invalid, encoding="utf-8")
            self.invoke(*args, "--salary-profile", prefs, code=2)
            with patch.object(hunt, "report") as discover:
                self.invoke("scout", cv, "--salary-profile", prefs, code=2)
                discover.assert_not_called()

    def test_scout_after_ranking_and_shared_entry_without_pay(self):
        cv = self.home / "cv.txt"
        cv.write_text(CV, encoding="utf-8")
        prefs = self.home / "pay.json"
        prefs.write_text(json.dumps(ASK), encoding="utf-8")
        jobs = shortlist.rank(CV, [dict(title=TITLE, company="Museum", location=LOCATION, url=URL)])
        result = dict(mode="scout", role=TITLE, jobs=jobs, coverage=dict(web=dict(status="ok", accepted=1)),
                      errors=[], source="exa", ranking="Fit")
        with patch.object(hunt, "report", return_value=result) as discovery:
            self.assertIn("112,008", self.invoke("scout", cv))
            local = json.loads(self.invoke("scout", cv, "--salary-profile", prefs, "--json"))
            self.assertEqual(local["jobs"][0].pop("salary")["expected"], ASK["expected"])
            shared = {}
            self.assertEqual(cli.scout_command(shared.update, resume_text=CV), 0)
            self.assertEqual(local, shared)
            self.assertNotIn("salary", str(shared))
            self.assertNotIn("173291", str(discovery.call_args_list))

    def test_scout_verified_crawl_and_offline_index(self):
        cv = self.home / "cv.txt"
        cv.write_text(CV, encoding="utf-8")
        index = self.home / "saved.json"
        index.write_text(json.dumps({"lever": [dict(title=TITLE, url=URL, snippet=BAND)]}), encoding="utf-8")
        local = json.loads(self.invoke("scout", cv, "--index", index, "--json"))
        self.assertIsNone(local["jobs"][0]["salary"]["expected"])

        def discover(text, *, evidence, **kwargs):
            evidence.append((BAND, URL))
            jobs = shortlist.rank(text, [dict(title=TITLE, company="Museum", url=URL, status="open")])
            return dict(mode="scout", role=TITLE, jobs=jobs, coverage=dict(web=dict(status="ok", accepted=1)),
                        errors=[], source="exa", ranking="Fit")

        with patch.object(hunt, "report", side_effect=discover):
            local = json.loads(self.invoke("scout", cv, "--crawlee", "--json"))
        self.assertEqual(local["jobs"][0]["salary"]["expected"], 105000)

    def test_provider_crawl_prefers_verified_board_band(self):
        cv = self.home / "cv.txt"
        cv.write_text(CV, encoding="utf-8")
        posting = boards.Posting(TITLE, LOCATION, URL, BAND, URL.rsplit("/", 1)[1])
        self.enterContext(patch("jobhawk.directory.select", return_value=dict(eligible=1, selected=["lever:museum"])))
        self.enterContext(patch.object(hunt, "find_spec", return_value=True))
        self.enterContext(patch.object(boards, "read", return_value=[posting]))
        for flags in (("--discover-companies", "--crawlee"), ("--provider", "directory", "--crawlee"),
                      ("--provider", "directory")):
            with self.subTest(flags=flags):
                result = json.loads(self.invoke("scout", cv, *flags, "--json"))
                job, = result["jobs"]
                verified = "--crawlee" in flags
                self.assertEqual((job["url"], job["decision"]["status"]), (URL, "open" if verified else "unverified"))
                self.assertEqual((job["salary"]["basis"], job["salary"]["range"]),
                                 ("posted", [90000, 120000]) if verified else ("market", [88005, 133848]))

    def test_local_report_imports_project_only_outcomes(self):
        job = dict(status="submitted", approach="Automatic Lever application")
        report = dict(mode="automatic", run_id="1" * 24, checked_at="2024-01-01T09:00:00Z", jobs=[job])
        enriched = dict(report, jobs=[dict(job, salary=pay.estimate(TITLE, LOCATION, profile=ASK))])
        self.assertEqual(pipeline.analyze(report), pipeline.analyze(enriched))
        path = self.home / "report.json"
        path.write_text(json.dumps(enriched), encoding="utf-8")
        output = self.invoke("timeline", "import", path, "--json")
        self.assertEqual(json.loads(output)["receipts"], [dict(id="T1", row=1, date="2024-01-01")])
        self.assertNotIn("173291", output + (plans.root() / "timeline.json").read_text(encoding="utf-8"))

    def test_pilot_private_report_only(self):
        cv = self.home / "cv.txt"
        cv.write_text(CV, encoding="utf-8")
        plan = plans.configure({"tracks": [dict(title=TITLE, cv=cv.name, salary=ASK)]}, self.home)
        plan.update(mail=dict(account="sample", service="gmail", report_to="user@example.test"),
                    sheet=dict(account="sample", spreadsheet_id="a" * 40, tab="Jobs"))
        job, = shortlist.rank(CV, [dict(title=TITLE, company="museum", location=LOCATION, url=URL, status="open")])
        job["application"] = dict(mode="manual", instructions="Check.")

        def discover(text, *, evidence, **kwargs):
            evidence.extend([(BAND, URL), (BAND.replace("CAD", "EUR"), URL + "x")])
            return dict(source="exa", jobs=[job], errors=[], coverage={"web": {"status": "ok"}})

        claim = self.enterContext(patch.object(plans, "claim", return_value=("fictional", plan, 0, 4_000_000_000)))
        self.enterContext(patch.object(plans, "current", return_value=("fictional", None, 1, 4_000_000_000, None)))
        self.enterContext(patch.object(plans, "allowed", return_value=True))
        self.enterContext(patch.object(plans, "remember"))
        self.enterContext(patch.object(hunt, "report", side_effect=discover))
        actions = self.enterContext(patch.object(pilot, "_actions"))
        email = self.enterContext(patch.object(reports, "email", return_value=True))
        # Run the real Sheets projection and intercept the connector payload.
        sheet = self.enterContext(patch.object(reports, "_append", return_value=True))
        for crawl in (True, False):
            with patch.object(hunt, "find_spec", return_value=True if crawl else None):
                report = pilot.once()
            row, = report["jobs"]
            self.assertEqual(row["salary"]["basis"], "posted" if crawl else "market")
            self.assertEqual(row["salary"]["expected"], ASK["expected"])
            self.assertNotIn("salary", str(actions.call_args.args[1:3]))
            self.assertNotIn("salary", str(actions.call_args.args[0]))
            plain = dict(report, jobs=[{k: v for k, v in row.items() if k != "salary"}])
            self.assertEqual(sheet.call_args.args[3], reports.rows(plain))
            self.assertNotIn("salary", str(sheet.call_args))
            self.assertNotIn("173291", str(sheet.call_args))
            self.assertEqual(email.call_args.args[4], reports.render(plain, local=False))
            self.assertNotIn("173,291", email.call_args.args[4])
            self.assertIn("173,291", reports.render(report))
            self.assertNotIn("173,291", reports.render(report, local=False))
            self.assertNotIn("173291", str(reports.rows(report)))
            self.assertLessEqual(len(reports.render(dict(report, jobs=[row] * 100))), 4000)
            path = plans.root() / "reports" / report["run_id"]
            self.assertEqual(json.loads(path.with_suffix(".json").read_text(encoding="utf-8")), report)
            self.assertNotIn(b"173291", path.with_suffix(".csv").read_bytes())
            reports.export(report, path.with_suffix(".xlsx"))
            with ZipFile(path.with_suffix(".xlsx")) as archive:
                self.assertNotIn(b"173291", b"".join(archive.read(name) for name in archive.namelist()))
        self.assertNotIn("173291", next(self.home.rglob("dna.json")).read_text(encoding="utf-8"))
        with patch.object(pay, "estimate", side_effect=RuntimeError("private")):
            report = pilot.once()
        self.assertIsNone(report["jobs"][0]["salary"])
        self.assertNotIn("private", email.call_args.args[4])

        # The same URL can recur on different tracks after the first directory pass.
        tracks = [dict(title=TITLE, cv=cv.name, salary=ASK),
                  dict(title="IT Project Manager", cv=cv.name, salary=dict(expected=184562, currency="CAD"))]
        rotated = plans.configure(dict(tracks=tracks, search_providers=["directory"]), self.home)
        rotated.update(mail=plan["mail"], sheet=plan["sheet"], files=["csv", "xlsx"])
        result = dict(source="fallback", jobs=[job], errors=[], coverage={"directory": dict(status="ok", accepted=1)})
        with patch.object(hunt, "report", return_value=result) as search:
            for slot, expected in ((2, 173291), (3, 184562)):
                claim.return_value = ("fictional", rotated, slot, 4_000_000_000)
                report = pilot.once()
                self.assertEqual((search.call_args.kwargs["directory_round"], report["target"],
                                  report["jobs"][0]["salary"]["expected"]), (1, tracks[slot % 2]["title"], expected))
                path = plans.root() / "reports" / report["run_id"]
                self.assertEqual(json.loads(path.with_suffix(".json").read_text(encoding="utf-8")), report)
                with ZipFile(path.with_suffix(".xlsx")) as archive:
                    workbook = b"".join(archive.read(name) for name in archive.namelist())
                public = str((email.call_args, sheet.call_args, actions.call_args, search.call_args,
                              path.with_suffix(".csv").read_bytes(), workbook))
                for amount in ("173291", "173,291", "184562", "184,562"):
                    self.assertNotIn(amount, public)
