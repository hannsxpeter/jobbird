"""Offline profile libraries under disposable fictional homes."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from jobhawk import cli, context, dna, profiles, resume


CV = """Experience
Business Analyst at Violetfern Logistics
2017 - 2021
Managed a documentation rollout.
Education
Larchmere University
Bachelor of Science, Computer Science
"""
TITLE = "Parcel Flow Curator"
TRACK = {"title": "Senior Web Developer", "cv": {"sha256": "ac" * 32}}


class SavedProfiles(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        for name in ("socket.getaddrinfo", "socket.socket", "jobhawk.profiles._lookup",
                     "jobhawk.research_sources.search", "jobhawk.engine.submit"):
            self.enterContext(patch(name, side_effect=AssertionError(name)))
        self.root = self.home / "private records"
        self.root.mkdir(mode=0o700)
        self.cv = self.home / "example.txt"
        self.cv.write_text(CV, encoding="utf-8")
        self.state = self.home / ".jobhawk" / "autopilot"
        self.registry = self.state / "profile-refresh.json"

    def invoke(self, *args, code=0):
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            try:
                result = cli.main(["profile", *map(str, args)])
            except SystemExit as exc:
                result = exc.code
        self.assertEqual(result, code, err.getvalue())
        return out.getvalue(), err.getvalue()

    def refresh(self, *args, folder=None, code=0):
        out, err = self.invoke("--refresh-saved", folder or self.root, *args, "--json", code=code)
        for private in (str(self.home), "private records", TITLE, "Violetfern", "confidential"):
            self.assertNotIn(private, out + err)
        if not code:
            self.assertEqual(err, "")
            return json.loads(out)

    def saved(self, folder=None):
        folder = folder or self.root
        folder.mkdir(mode=0o700, exist_ok=True)
        profile = dna.build(CV, roles=[TITLE])
        profile.pop("search_titles", None)
        profile.update(research_plan=[{"topic": "obsolete"}], ats={"status": "check"},
                       confirmed=[{"line": 2, "answer": "Reconciled 16 orders."}],
                       context=[{"summary": "confidential", "url": "https://fake.invalid/about"}],
                       past={"status": "done"}, prospective={"cursor": 2}, salary={"min": 43000},
                       employer_cache={"private": [1, False]}, searched=["old topic"],
                       custom={"edited": "Do not remove", "scores": [1.5, 2]})
        profile["work"][0]["dates"] = "Summer 2017 to July 2021"
        profile["roles"][0]["focus"] = ["My own example"]
        return dna.save(folder, profile), profile

    def test_new_profiles_use_first_three_distinct_canonical_titles(self):
        roles = ["Senior Web Developer", "Software Developer", TITLE, "RN", "Chef", "Systems Analyst"]
        profile = dna.build(CV, roles=roles)
        self.assertEqual(profile["search_titles"], ["Software Engineer", "Registered Nurse", "Chef"])
        self.assertEqual(profile["research_plan"], context.plan(profile))
        self.assertNotIn(TITLE, json.dumps(dna.queries(profile)))
        self.assertEqual(dna.build("Skills: Marqueterie", roles=[TITLE])["search_titles"], [])

    def test_dry_run_nested_refresh_and_second_pass_preserve_whole_records(self):
        first, old = self.saved()
        second, _ = self.saved(self.root / "private copy")
        other = {second.with_name("profile.txt"): b"Chef\xff", self.root / "applications.sqlite3": b"history",
                 self.root / "details.sqlite3": b"confirmed answers", self.root / "other.json": b"not DNA"}
        for path, data in other.items():
            path.write_bytes(data)
        before = {path: path.read_bytes() for path in (first, second)}
        expected = dict(old, search_titles=["Business Analyst", "Project Manager"],
                        research_plan=context.plan(old))
        with (patch.object(dna, "build", side_effect=AssertionError("extracted")),
              patch.object(resume, "read_document", side_effect=AssertionError("read CV"))):
            with patch.object(os, "replace", side_effect=AssertionError("wrote during preview")):
                self.assertEqual(self.refresh("--dry-run", "--auto-refresh", "on"),
                                 dict(would_update=2, unchanged=0, skipped=0))
            self.assertEqual({p: p.read_bytes() for p in before}, before)
            self.assertEqual(self.refresh(), dict(updated=2, unchanged=0, skipped=0))
            for path in before:
                self.assertEqual(json.loads(path.read_bytes()), expected)
                os.utime(path, (1000000000, 1000000000))
            times = [path.stat().st_mtime_ns for path in before]
            with patch.object(dna, "save", side_effect=AssertionError("rewrote current snapshot")):
                self.assertEqual(self.refresh(), dict(updated=0, unchanged=2, skipped=0))
            self.assertEqual([path.stat().st_mtime_ns for path in before], times)
        self.assertFalse(self.state.parent.exists())
        self.assertEqual({p: p.read_bytes() for p in self.root.rglob("*") if p.is_file() and p not in before},
                         other)

    def test_enrollment_save_review_and_autopilot_follow_vocabulary_only_on_writes(self):
        path, old = self.saved()
        self.invoke(self.cv, "--save", "--json")
        self.assertEqual(json.loads(path.read_bytes()), old)
        self.assertFalse(self.registry.exists())
        self.assertEqual(self.refresh("--auto-refresh", "on"), dict(updated=1, unchanged=0, skipped=0, enrolled=1))
        initial = path.read_bytes()
        self.assertNotIn("Violetfern", self.registry.read_text(encoding="utf-8"))
        extra, extra_old = self.saved(self.root / "later")
        with patch.dict(resume._OCCUPATIONS, {TITLE.casefold(): "Logistics Coordinator"}):
            self.invoke(self.cv, "--json")
            self.assertEqual(path.read_bytes(), initial)
            out, _ = self.invoke(self.cv, "--role", TRACK["title"], "--save", "--json")
            native = json.loads(out)
            self.assertEqual(native["search_titles"][0], "Software Engineer")
            self.assertEqual(native["research_plan"], context.plan(native))
            self.assertEqual(json.loads(path.read_bytes()), dict(
                old, research_plan=context.plan(old),
                search_titles=["Logistics Coordinator", "Business Analyst", "Project Manager"]))
            self.assertEqual(json.loads(extra.read_bytes()), extra_old)
            with patch("jobhawk.apply._terminal", return_value=True), patch("builtins.input", return_value=""):
                self.saved()
                self.invoke(self.cv, "--review")
            self.assertEqual(json.loads(path.read_bytes())["search_titles"][0], "Logistics Coordinator")
        result = profiles.refresh(CV, TRACK, jobs=[], prospects=[])
        self.assertEqual(result["search_titles"][0], "Software Engineer")
        self.assertEqual(json.loads(path.read_bytes()), dict(
            old, research_plan=context.plan(old), search_titles=["Business Analyst", "Project Manager"]))
        self.assertEqual(self.refresh("--auto-refresh", "off"), dict(removed=1))
        self.saved()
        profiles.refresh(CV, TRACK)
        self.assertEqual(json.loads(path.read_bytes()), old)

    def test_options_refused_before_access(self):
        with patch.object(resume, "read_document", side_effect=AssertionError("read CV")):
            for flags in (("--review",), ("--save",), ("--job", self.cv), ("--draft", self.cv),
                          ("--role", "Chef"), ("--location", ""), ("--salary-profile", self.cv), (self.cv,),
                          ("--auto-refresh", "yes")):
                with self.subTest(flags=flags):
                    self.refresh(*flags, code=2)
            self.invoke(self.cv, "--dry-run", code=2)
            self.invoke(self.cv, "--auto-refresh", "on", code=2)
            self.invoke(code=2)
        self.assertFalse(self.state.parent.exists())

    def test_walk_and_file_limits_stop_before_decoding_or_writing(self):
        path, old = self.saved()
        other, _ = self.saved(self.root / "next")
        with patch.object(dna, "derived", side_effect=AssertionError("decoded past the budget")):
            for limit in ("_ENTRIES", "_FILES"):
                with self.subTest(limit=limit), patch("jobhawk.profile_refresh." + limit, 1):
                    self.refresh("--auto-refresh", "on", code=2)
            for limit in ("_BYTES", "_TOTAL"):
                with self.subTest(limit=limit), patch("jobhawk.profile_refresh." + limit, 1):
                    self.assertEqual(self.refresh(), dict(updated=0, unchanged=0, skipped=2))
        self.assertFalse(self.registry.exists())
        for file in (path, other):
            self.assertEqual(json.loads(file.read_bytes()), old)

    def test_registration_limit_is_checked_before_refresh(self):
        self.saved()
        self.refresh("--auto-refresh", "on")
        other, old = self.saved(self.home / "second")
        before = self.registry.read_bytes()
        with patch("jobhawk.profile_refresh._FILES", 1):
            self.refresh("--auto-refresh", "on", folder=other.parent, code=2)
        self.assertEqual(json.loads(other.read_bytes()), old)
        self.assertEqual(self.registry.read_bytes(), before)
        self.assertEqual(self.refresh("--auto-refresh", "off", "--dry-run"), dict(would_remove=1))
        self.assertEqual(self.registry.read_bytes(), before)

    def test_alternate_spelling_cannot_duplicate_enrollment(self):
        self.saved()
        self.refresh("--auto-refresh", "on")
        before = self.registry.read_bytes()
        # A case-only rename also gives the same directory two spellings on Linux.
        alias = self.home / "Private Records"
        self.root.rename(self.home / "moving").rename(alias)
        path, old = self.saved(alias)
        self.refresh("--auto-refresh", "on", folder=alias, code=2)
        self.assertEqual(self.registry.read_bytes(), before)
        self.assertEqual(json.loads(path.read_bytes()), old)

    def test_off_by_identity_removes_every_old_alias_and_keeps_other_roots(self):
        self.saved()
        self.refresh("--auto-refresh", "on")
        other, _ = self.saved(self.home / "other")
        self.refresh("--auto-refresh", "on", folder=other.parent)
        state = json.loads(self.registry.read_bytes())
        libraries = state["libraries"]
        libraries[str(self.home / "PRIVATE RECORDS")] = libraries[str(self.root)]
        self.registry.write_bytes(json.dumps(state).encode())
        before = self.registry.read_bytes()
        alias = self.home / "Private Records"
        self.root.rename(self.home / "moving").rename(alias)
        path, old = self.saved(alias)
        self.assertEqual(self.refresh("--auto-refresh", "off", "--dry-run", folder=alias), dict(would_remove=2))
        self.assertEqual(self.registry.read_bytes(), before)
        self.assertEqual(self.refresh("--auto-refresh", "off", folder=alias), dict(removed=2))
        self.assertEqual(json.loads(self.registry.read_bytes()), dict(
            version=1, libraries={str(other.parent): libraries[str(other.parent)]}))
        alias.rename(self.home / "moving").rename(self.root)
        profiles.refresh(CV, TRACK)
        self.assertEqual(json.loads((self.root / path.name).read_bytes()), old)

    def test_offline_exact_path_also_revokes_aliases_of_the_stored_identity(self):
        self.saved()
        self.refresh("--auto-refresh", "on")
        state = json.loads(self.registry.read_bytes())
        state["libraries"][str(self.home / "old name")] = state["libraries"][str(self.root)]
        self.registry.write_bytes(json.dumps(state).encode())
        self.root.rename(self.home / "offline")
        self.assertEqual(self.refresh("--auto-refresh", "off"), dict(removed=2))
        self.assertEqual(json.loads(self.registry.read_bytes()), dict(version=1, libraries={}))

    def test_swapped_roots_revoke_only_the_exact_registration(self):
        other = self.home / "other"
        for folder in (self.root, other):
            self.saved(folder)
            self.refresh("--auto-refresh", "on", folder=folder)
        before = self.registry.read_bytes()
        moving = self.root.rename(self.home / "moving")
        other.rename(self.root)
        moving.rename(other)

        preview = self.refresh("--auto-refresh", "off", "--dry-run")
        self.assertEqual(self.registry.read_bytes(), before)
        result = self.refresh("--auto-refresh", "off")
        self.assertEqual((preview, result), (dict(would_remove=1), dict(removed=1)))
        expected = json.loads(before)
        del expected["libraries"][str(self.root)]
        self.assertEqual(json.loads(self.registry.read_bytes()), expected)

    def test_ancestor_and_nested_enrollments_cannot_share_a_profile(self):
        nested = self.root / "nested"
        self.saved(nested)
        for first, second in ((nested, self.root), (self.root, nested)):
            with self.subTest(first=first):
                self.refresh("--auto-refresh", "on", folder=first)
                before = self.registry.read_bytes()
                path, old = self.saved(nested)
                self.refresh("--auto-refresh", "on", folder=second, code=2)
                self.assertEqual(self.registry.read_bytes(), before)
                self.assertEqual(json.loads(path.read_bytes()), old)
                self.refresh("--auto-refresh", "off", folder=first)

    def test_partial_reenrollment_retains_missing_and_locked_pins_only(self):
        self.saved()
        locked, _ = self.saved(self.root / "busy")
        missing, _ = self.saved(self.root / "away")
        self.refresh("--auto-refresh", "on")
        before = json.loads(self.registry.read_bytes())
        locked, old = self.saved(locked.parent)
        self.saved(missing.parent)
        offline = missing.parent.rename(self.home / "offline")
        added, _ = self.saved(self.root / "new")
        denied, _ = self.saved(self.root / "also busy")
        with dna._locked(locked.parent), dna._locked(denied.parent):
            counts = self.refresh("--auto-refresh", "on")
        self.assertEqual(counts, dict(updated=1, unchanged=1, skipped=2, enrolled=4))
        info = added.parent.stat()
        before["libraries"][str(self.root)]["folders"]["new"] = [info.st_dev, info.st_ino]
        self.assertEqual(json.loads(self.registry.read_bytes()), before)
        self.assertEqual(json.loads(locked.read_bytes()), old)
        offline.rename(missing.parent)
        profiles.refresh(CV, TRACK)
        for path in (missing, locked, added):
            self.assertEqual(json.loads(path.read_bytes()), dict(
                old, research_plan=context.plan(old), search_titles=["Business Analyst", "Project Manager"]))
        self.assertEqual(json.loads(denied.read_bytes()), old)

    def test_retained_pins_count_toward_capacity_before_any_write(self):
        previous, _ = self.saved(self.root / "previous")
        self.refresh("--auto-refresh", "on")
        before = self.registry.read_bytes()
        previous.parent.rename(self.home / "offline")
        added, old = self.saved(self.root / "new")
        with patch("jobhawk.profile_refresh._FILES", 1):
            self.refresh("--auto-refresh", "on", code=2)
        self.assertEqual(json.loads(added.read_bytes()), old)
        self.assertEqual(self.registry.read_bytes(), before)

    def test_reenrollment_does_not_transfer_pins_to_replacement_directories(self):
        path, _ = self.saved(self.root / "original")
        self.refresh("--auto-refresh", "on")
        before = self.registry.read_bytes()
        for directory in (path.parent, self.root):
            with self.subTest(directory=directory):
                directory.rename(self.home / ("moved " + directory.name))
                replacement, old = self.saved(directory)
                self.refresh("--auto-refresh", "on", code=2)
                self.assertEqual(json.loads(replacement.read_bytes()), old)
                self.assertEqual(self.registry.read_bytes(), before)

    def test_bad_schema_duplicates_numbers_and_insecure_inputs_are_skipped(self):
        path, old = self.saved()
        malformed = [b"{}", b"\xff", b"{", b"[]", b'{"unknown":{"a":1,"a":2},' + path.read_bytes()[1:],
                     b'{"unknown":1e400,' + path.read_bytes()[1:],
                     b'{"unknown":0.123456789012345678912,' + path.read_bytes()[1:],
                     b'{"unknown":' + b'[' * 40 + b']' * 40 + b',' + path.read_bytes()[1:],
                     b'{"unknown":NaN,' + path.read_bytes()[1:]]
        for changes in (dict(schema_version=2), dict(schema_version=True), dict(roles=[{"title": 4}]),
                        dict(work=[{}]), dict(education=None), dict(skills="wrong")):
            malformed.append(json.dumps(dict(old, **changes)).encode())
        for data in malformed:
            with self.subTest(data=data[:28]):
                path.write_bytes(data)
                self.assertEqual(self.refresh(), dict(updated=0, unchanged=0, skipped=1))
                self.assertEqual(path.read_bytes(), data)
        self.saved()
        original = path.read_bytes()
        if os.name == "posix":
            path.chmod(0o644)
            self.assertEqual(self.refresh()["skipped"], 1)
            path.chmod(0o600)
            self.root.chmod(0o755)
            self.refresh(code=2)
            self.root.chmod(0o700)
        os.link(path, self.home / "unrelated")
        self.assertEqual(self.refresh()["skipped"], 1)
        self.assertEqual(path.read_bytes(), original)

    def test_legacy_and_native_locks_are_off_limits(self):
        profiles.refresh(CV, TRACK)
        native = next((self.state / "profiles").rglob("dna.json"))
        before = {p: p.read_bytes() for p in self.state.rglob("*") if p.is_file()}
        self.refresh(folder=native.parent, code=2)
        self.refresh(folder=self.state, code=2)
        self.assertEqual({p: p.read_bytes() for p in self.state.rglob("*") if p.is_file()}, before)
        legacy, old = self.saved(self.root / ".jobbird")
        self.refresh(folder=legacy.parent, code=2)
        self.refresh()
        self.assertEqual(json.loads(legacy.read_bytes()), old)
        (self.home / ".jobbird").mkdir(mode=0o700)
        path, old = self.saved()
        self.refresh("--auto-refresh", "on", code=2)
        self.assertEqual(json.loads(path.read_bytes()), old)
        self.assertFalse(self.registry.exists())

    def test_exact_inventory_skip_unsafe_paths_and_never_refresh_new_files(self):
        for folder in (self.home, self.home.parent, Path("relative"), self.root / "..", Path(self.root.anchor)):
            with self.subTest(folder=folder):
                self.refresh(folder=folder, code=2)
        path, old = self.saved()
        nested, _ = self.saved(self.root / "nested")
        self.refresh("--auto-refresh", "on")
        before = self.registry.read_bytes()
        self.assertEqual(self.refresh("--auto-refresh", "on"), dict(updated=0, unchanged=2, skipped=0, enrolled=2))
        self.assertEqual(self.registry.read_bytes(), before)
        self.saved()
        self.saved(nested.parent)
        lock = nested.parent / "snapshot.sqlite3"
        lock.write_bytes(b"unrelated lock")
        _, err = self.invoke(self.cv, "--save", "--json")
        self.assertIn("1", err)
        self.assertEqual(json.loads(nested.read_bytes()), old)
        self.assertEqual(lock.read_bytes(), b"unrelated lock")
        self.assertEqual(json.loads(path.read_bytes()), dict(
            old, research_plan=context.plan(old), search_titles=["Business Analyst", "Project Manager"]))

    def test_links_are_never_followed(self):
        outside, old = self.saved(self.home / "other")
        try:
            (self.root / "alias").symlink_to(outside.parent, target_is_directory=True)
            (self.root / "dna.json").symlink_to(outside)
        except OSError:
            if os.name == "nt":
                self.skipTest("Windows symlinks unavailable")  # check-tests: allow Windows without symlinks
            raise
        self.refresh(folder=self.root / "alias", code=2)
        self.assertGreaterEqual(self.refresh()["skipped"], 1)
        self.assertEqual(json.loads(outside.read_bytes()), old)
        self.assertTrue((self.root / "dna.json").is_symlink())

    def test_auto_skips_replaced_parent_and_missing_root_without_breaking_native_save(self):
        folder = self.root / "one"
        path, old = self.saved(folder)
        self.refresh("--auto-refresh", "on")
        folder.rename(self.root / "moved")
        self.saved(folder)
        _, notice = self.invoke(self.cv, "--save", "--json")
        self.assertIn("1", notice)
        self.assertNotIn(str(self.home), notice)
        self.assertEqual(json.loads(path.read_bytes()), old)
        moved = self.home / "disconnected"
        self.root.rename(moved)
        _, notice = self.invoke(self.cv, "--save", "--json")
        self.assertIn("1", notice)
        self.assertFalse(self.root.exists())
        replacement, _ = self.saved()
        _, notice = self.invoke(self.cv, "--save", "--json")
        self.assertIn("1", notice)
        self.assertEqual(json.loads(replacement.read_bytes()), old)
        self.root.rename(self.home / "replacement")
        self.assertEqual(self.refresh("--auto-refresh", "off"), dict(removed=1))

    def test_corrupt_registration_is_never_replaced_or_used(self):
        path, old = self.saved()
        self.refresh("--auto-refresh", "on")
        self.saved()
        for raw in (b"[]", b'{"version":1,"libraries":{},"libraries":{}}', b'{"version":1,"libraries":{"a":0}}'):
            self.registry.write_bytes(raw)
            self.refresh("--auto-refresh", "on", code=2)
            self.refresh("--auto-refresh", "off", code=2)
            _, notice = self.invoke(self.cv, "--save", "--json")
            self.assertTrue(notice)
            self.assertEqual(self.registry.read_bytes(), raw)
            self.assertEqual(json.loads(path.read_bytes()), old)

    def test_atomic_failure_and_edit_between_read_and_replace(self):
        path, old = self.saved()
        before = path.read_bytes()
        for name in ("fsync", "replace"):
            with patch.object(os, name, side_effect=OSError("confidential")):
                self.assertEqual(self.refresh()["skipped"], 1)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(list(self.root.iterdir()), [path])
        change = dict(old, custom={"edited": "a newer answer"})
        sync = os.fsync

        def edit(fd):
            path.write_bytes(json.dumps(change).encode())
            sync(fd)

        with patch.object(os, "fsync", edit):
            self.assertEqual(self.refresh()["skipped"], 1)
        self.assertEqual(json.loads(path.read_bytes()), change)
        self.assertEqual(list(self.root.iterdir()), [path])

    @unittest.skipUnless(os.name == "posix", "POSIX directory sync")  # check-tests: allow POSIX directory descriptors
    def test_directory_sync_failure_counts_published_change_and_warns_on_automatic_refresh(self):
        path, old = self.saved()
        expected = dict(old, research_plan=context.plan(old), search_titles=["Business Analyst", "Project Manager"])
        sync, parent = os.fsync, self.root.stat()

        def fail_directory(fd):
            if os.path.samestat(os.fstat(fd), parent):
                self.assertEqual(json.loads(path.read_bytes()), expected)
                raise OSError("confidential")
            sync(fd)

        with patch.object(os, "fsync", fail_directory):
            out, warning = self.invoke("--refresh-saved", self.root, "--auto-refresh", "on", "--json")
        self.assertEqual(json.loads(out), dict(updated=1, skipped=0, unchanged=0, enrolled=1, unsynced=1))
        self.assertEqual(json.loads(path.read_bytes()), expected)
        self.saved()
        with patch.object(os, "fsync", fail_directory):
            _, automatic = self.invoke(self.cv, "--save", "--json")
        self.assertEqual(json.loads(path.read_bytes()), expected)
        for message in (warning, automatic):
            self.assertIn("1", message)
            self.assertIn("published", message.lower())
            self.assertIn("directory sync failed", message.lower())
            self.assertNotIn("skipped", message.lower())
            self.assertNotIn(str(self.home), message)
            self.assertNotIn("confidential", message)

    @unittest.skipUnless(os.name == "posix", "POSIX directory sync")  # check-tests: allow POSIX directory descriptors
    def test_registry_sync_failure_preserves_publication_warning_once(self):
        path, old = self.saved()
        sync, failed = os.fsync, []

        def fail_both_directories(fd):
            for folder in (self.root, self.state):
                if os.path.samestat(os.fstat(fd), folder.stat()):
                    failed.append(folder)
                    raise OSError("confidential")
            sync(fd)

        with patch.object(os, "fsync", fail_both_directories):
            out, err = self.invoke("--refresh-saved", self.root, "--auto-refresh", "on", "--json", code=2)
        self.assertEqual(failed, [self.root, self.state])
        self.assertEqual(json.loads(path.read_bytes()), dict(
            old, research_plan=context.plan(old), search_titles=["Business Analyst", "Project Manager"]))
        self.assertEqual(out, "")
        self.assertEqual(err.count("Published 1 saved profile update. Directory sync failed."), 1)
        self.assertNotIn(str(self.home), err)
        self.assertNotIn("confidential", err)

    @unittest.skipUnless(os.name == "posix", "POSIX directory permissions")  # check-tests: allow POSIX modes
    def test_parent_must_still_be_private_at_commit(self):
        path, old = self.saved(self.root / "nested")
        sync = os.fsync

        def expose(fd):
            path.parent.chmod(0o755)
            sync(fd)

        with patch.object(os, "fsync", expose):
            self.assertEqual(self.refresh()["skipped"], 1)
        self.assertEqual(json.loads(path.read_bytes()), old)
        self.assertEqual(list(path.parent.iterdir()), [path])

    def test_exclusive_from_read_through_publication(self):
        path, old = self.saved()
        plan, publish = context.plan, os.replace
        seen = []

        def competitor(phase, function, *args, **kwargs):
            seen.append(phase)
            if len(seen) <= 2:
                self.assertEqual(self.refresh(), dict(updated=0, unchanged=0, skipped=1))
            return function(*args, **kwargs)

        with (patch.object(context, "plan", lambda *a: competitor("plan", plan, *a)),
              patch.object(os, "replace", lambda *a, **kw: competitor("commit", publish, *a, **kw))):
            self.assertEqual(self.refresh()["updated"], 1)
        self.assertEqual(seen, ["plan", "commit"])
        self.assertEqual(json.loads(path.read_bytes()), dict(
            old, research_plan=context.plan(old), search_titles=["Business Analyst", "Project Manager"]))
