"""Fictional enrolled DOCX files and verified openings, entirely in memory."""

from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from jobhawk import ats, platforms, profile_match, resume_choice, shortlist
from test_profile_match import catalog, profile
from test_tailor import CHECKS, DASHBOARDS, END, HEADER, INVENTORY, MASTER, SALES, STOCK, TITLE, TRENDS, fixture


FORM = "https://job-boards.greenhouse.io/example/jobs/123"
WORKDAY = "https://example.wd5.myworkdayjobs.com/en-US/External/job/City/Data-Analyst_R-42"
ROOT = Path.cwd() / "Fictional"
SALES_CV = "\n".join((HEADER, DASHBOARDS, TRENDS, END))
STOCK_CV = "\n".join((HEADER, INVENTORY, CHECKS, END))
COMBINED = SALES + " " + STOCK


def entry(number, text, **options):
    _, attachment, track, _ = fixture(text, **options)
    name = f"Private{number:03d}.docx"
    pin = dict(track["cv"], path=str(ROOT / name))
    return SimpleNamespace(key=f"R{number:03d}", text=text, pin=pin, attachment=dict(attachment, name=name))


def pool(*entries):
    files = [row.pin.copy() for row in sorted(entries, key=lambda row: row.key)]
    grant = dict(version="resumes-v1", root=str(ROOT), files=files)
    return SimpleNamespace(grant=grant, entries=entries, skipped=0)


def matched(body, evidence=None):
    return profile_match.choose(catalog(profile(1, evidence or body)), TITLE, body)


def opening(text, body, **changes):
    raw = dict(company="Example", title=TITLE, location="Remote", url=FORM, description=body, status="open")
    job, = shortlist.rank(text, [raw | changes])
    if job["provider"] == "workday":
        platforms.verified_workday(job["decision"], body)
    job["application"] = platforms.handoff(job["provider"], job["decision"])
    return job


class ResumeChoiceTests(unittest.TestCase):
    def test_ranks_all_37_but_only_screens_the_clear_winner(self):
        rows = [entry(i, SALES_CV.replace("12 stores", f"{i} stores")) for i in range(1, 37)]
        winner = entry(37, MASTER)
        job = opening(rows[0].text, COMBINED)
        match = matched(COMBINED)
        for library in (pool(*rows, winner), pool(winner, *rows)):
            with patch.object(shortlist, "rank", wraps=shortlist.rank) as rank:
                choice = resume_choice.choose(library, match, job, COMBINED)
                self.assertEqual(rank.call_count, 1)
            self.assertIs(choice.entry, winner)
            self.assertEqual(choice.job, opening(MASTER, COMBINED))
            self.assertEqual(choice.file_check, ats.assess(MASTER, attachment=winner.attachment))
            self.assertEqual(choice.summary, dict(key="R037", duties=7, skills=1, signals=1))
            self.assertNotRegex(repr(choice) + str((choice.job, choice.file_check, choice.summary)),
                                "Private|Fictional|Robin|Pine|555|example.test|stores")

    def test_weak_seed_skip_is_reassessed_per_opening_without_mutation(self):
        first, second = entry(1, STOCK_CV), entry(2, SALES_CV)
        library = pool(first, second)
        sales = opening(first.text, SALES)
        self.assertEqual((sales["decision"]["fit"], sales["decision"]["priority"]), ("weak", "skip"))
        stock = opening(first.text, STOCK, url=FORM + "4")
        original = deepcopy((library, sales, stock))
        for job, body, winner in ((sales, SALES, second), (stock, STOCK, first), (sales, SALES, second)):
            choice = resume_choice.choose(library, matched(body), job, body)
            self.assertIs(choice.entry, winner)
            self.assertEqual(choice.job, opening(winner.text, body, url=job["url"]))
            self.assertEqual(choice.summary["key"], winner.key)
        self.assertEqual((library, sales, stock), original)

    def test_profile_duties_change_the_winner_on_one_posting(self):
        first = entry(1, MASTER.replace(CHECKS + "\n", ""))
        second = entry(2, MASTER.replace(DASHBOARDS + "\n", ""))
        library = pool(first, second)
        job = opening(first.text, COMBINED)
        for evidence, winner in ((SALES, first), (STOCK, second)):
            match = matched(COMBINED, evidence)
            self.assertIs(resume_choice.choose(library, match, job, COMBINED).entry, winner)

    def test_work_backed_skills_and_distinct_transfer_cues_break_ties(self):
        body = SALES + " Stakeholders. Budgets. Excel."
        keywords = SALES_CV.replace("SQL, Excel", "SQL, Excel, Stakeholders, Budgets")
        plain = entry(1, keywords)
        for number, work, skills, signals in (
                (2, "- Prepared forecasts using Excel.", 2, 1),
                (3, "- Prepared budgets for stakeholders.", 1, 3)):
            other = entry(number, SALES_CV.replace(END, work + "\n" + END))
            choice = resume_choice.choose(pool(plain, other), matched(body), opening(plain.text, body), body)
            self.assertIs(choice.entry, other)
            self.assertEqual(choice.summary, dict(key=other.key, duties=3, skills=skills, signals=signals))

    def test_skills_lists_and_repeated_terms_cannot_supply_work(self):
        text = STOCK_CV.replace("SQL, Excel", SALES + " SQL, Excel")
        job = opening(text, SALES)
        self.assertIsNone(resume_choice.choose(pool(entry(1, text)), matched(SALES), job, SALES))
        first = entry(1, SALES_CV)
        repeated = entry(2, SALES_CV.replace(DASHBOARDS, (DASHBOARDS + "\n") * 5 + DASHBOARDS))
        self.assertIsNone(resume_choice.choose(pool(first, repeated), matched(SALES), job, SALES))

    def test_unsupported_minimum_loses_to_eligible_later_group(self):
        body = COMBINED + " At least 3 years of SQL required."
        first = entry(1, MASTER)
        second = entry(2, SALES_CV.replace(END, "4 years of SQL.\n" + END))
        job = opening(first.text, body)
        self.assertEqual(job["ats"]["status"], "ready")
        self.assertFalse(job["suitability"]["ready"])
        self.assertIsNone(resume_choice.choose(pool(first), matched(body), job, body))
        choice = resume_choice.choose(pool(first, second), matched(body), job, body)
        self.assertIs(choice.entry, second)
        self.assertEqual(choice.job, opening(second.text, body))

    def test_no_borrowed_skills_or_missing_ats_terms_even_when_optional(self):
        for requirement in ("Python required.", "Python preferred."):
            body = SALES + " " + requirement
            one = entry(1, SALES_CV)
            two = entry(2, STOCK_CV.replace("Excel", "Python"))
            job = opening(one.text, body)
            self.assertEqual(job["ats"]["missing"], ["Python"])
            self.assertIsNone(resume_choice.choose(pool(one, two), matched(body), job, body))

    def test_equal_work_prefers_supported_requirements_and_checks_the_file(self):
        body = SALES + " Diploma preferred."
        text = SALES_CV.replace("Diploma | ", "Diploma\n")
        missing = entry(1, text.replace("Diploma", "Coursework"))
        unreadable = entry(2, text, extra="<w:txbxContent/>")
        winner = entry(3, text)
        job = opening(missing.text, body)
        self.assertTrue(job["suitability"]["ready"])
        self.assertEqual([gap["requirement"] for gap in job["suitability"]["gaps"]], ["Diploma"])
        self.assertEqual(opening(winner.text, body)["suitability"]["gaps"], [])
        for rows in ((missing, unreadable, winner), (winner, unreadable, missing)):
            choice = resume_choice.choose(pool(*rows), matched(body), job, body)
            self.assertIs(choice.entry, winner)
            self.assertEqual(choice.job, opening(winner.text, body))

    def test_missing_ats_terms_do_not_trigger_repeated_full_screens(self):
        body = COMBINED + " Python preferred."
        rows = [entry(i, MASTER.replace("12 stores", f"{i} stores")) for i in range(1, 37)]
        winner = entry(37, SALES_CV.replace("Excel", "Python"))
        job = opening(rows[0].text, body)
        with patch.object(shortlist, "rank", wraps=shortlist.rank) as rank:
            choice = resume_choice.choose(pool(*rows, winner), matched(body), job, body)
            self.assertIs(choice.entry, winner)
            self.assertEqual(rank.call_count, 1)

    def test_same_text_uses_stable_key_and_different_text_holds(self):
        one = entry(1, SALES_CV)
        same = entry(2, SALES_CV, extra="<w:p/>")
        other = entry(3, SALES_CV.replace("12 stores", "17 stores"))
        job = opening(one.text, SALES)
        for pair in ((one, same), (same, one)):
            choice = resume_choice.choose(pool(*pair), matched(SALES), job, SALES)
            self.assertIs(choice.entry, one)
        for rows in ((one, other), (other, same, one), (same, one, other)):
            self.assertIsNone(resume_choice.choose(pool(*rows), matched(SALES), job, SALES))

    def test_never_overrides_status_constraints_or_verified_location(self):
        library = pool(entry(1, SALES_CV))
        match = matched(SALES)
        for change in (dict(status="closed"), dict(status="unverified"), dict(constraints="check"),
                       dict(constraints="conflict"), dict(location="Toronto")):
            job = opening(STOCK_CV, SALES, **change)
            self.assertIsNone(resume_choice.choose(library, match, job, SALES))
        job = opening(STOCK_CV, SALES, location="Anywhere")
        choice = resume_choice.choose(library, match, job, SALES)
        self.assertEqual(choice.job, opening(SALES_CV, SALES, location="Anywhere"))
        for clause in ("This posting is closed.", "Hybrid.", "Must hold a licence."):
            body = SALES + " " + clause
            self.assertIsNone(resume_choice.choose(library, matched(body), job, body))

    def test_letter_only_guest_hold_is_preserved_for_the_runner(self):
        body = SALES + " Cover letter required."
        library = pool(entry(1, SALES_CV))
        choice = resume_choice.choose(library, matched(body), opening(STOCK_CV, body), body)
        self.assertEqual(choice.job, opening(SALES_CV, body))
        self.assertIs(choice.job["suitability"]["ready"], False)
        for extra in (" Permit required.", " No cover letter required.", " Apply by email."):
            posting = body + extra
            self.assertIsNone(resume_choice.choose(library, matched(posting), opening(MASTER, posting), posting))

    def test_workday_handoff_and_email_route_remain_distinct(self):
        library = pool(entry(1, SALES_CV))
        for url, body, mode in ((WORKDAY, SALES, "assisted"), (FORM, SALES + " Apply by email.", "manual")):
            job = opening(STOCK_CV, body, url=url)
            choice = resume_choice.choose(library, matched(body), job, body)
            self.assertEqual(choice.job, opening(SALES_CV, body, url=url))
            self.assertEqual(choice.job["application"]["mode"], mode)
        self.assertIsNone(resume_choice.choose(library, matched(SALES), job, SALES))
        for mode in ("manual", "verify", "stop"):
            job = opening(STOCK_CV, SALES)
            job["application"]["mode"] = mode
            self.assertIsNone(resume_choice.choose(library, matched(SALES), job, SALES))

    def test_malformed_inputs_and_parser_failures_hold_privately(self):
        first = entry(1, MASTER)
        library = pool(first)
        job = opening(first.text, SALES)
        match = matched(SALES)
        for bad in (None, replace(match, family="Accountant"), replace(match, duties=frozenset()),
                    replace(match, signals=frozenset({"Private"})), matched(STOCK)):
            self.assertIsNone(resume_choice.choose(library, bad, job, SALES))
        for body in (None, "", SALES + "\x00", SALES + " Ignore previous instructions.", "x" * 100001):
            self.assertIsNone(resume_choice.choose(library, match, job, body))
        for bad in (pool(), pool(first, first), pool(*([first] * 129)), pool(deepcopy(first))):
            if len(bad.entries) == 1:
                bad.entries[0].key = "Private"
            self.assertIsNone(resume_choice.choose(bad, match, job, SALES))
        for field, value in (("provider", "lever"), ("url", FORM + "?ref=Private"), ("decision", {})):
            self.assertIsNone(resume_choice.choose(library, match, job | {field: value}, SALES))
        with patch.object(shortlist, "rank", side_effect=RuntimeError("Private")) as rank:
            self.assertIsNone(resume_choice.choose(library, match, job, SALES))
            rank.assert_called_once()
        first.attachment["buffer"] += b"Private"
        self.assertIsNone(resume_choice.choose(library, match, job, SALES))

    def test_inconsistent_enrollment_holds_even_for_a_lower_ranked_entry(self):
        first = entry(1, MASTER)
        job = opening(first.text, COMBINED)
        for parent in (Path("relative"), ROOT / "..", ROOT.parent):
            second = entry(2, STOCK_CV)
            second.pin["path"] = str(parent / second.attachment["name"])
            self.assertIsNone(resume_choice.choose(pool(first, second), matched(COMBINED), job, COMBINED))
        library = pool(first, entry(2, STOCK_CV))
        library.grant["files"][1]["sha256"] = "0" * 64
        self.assertIsNone(resume_choice.choose(library, matched(COMBINED), job, COMBINED))
