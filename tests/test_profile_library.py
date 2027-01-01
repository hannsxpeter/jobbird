"""Read-only selection inputs under disposable fictional homes."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from jobhawk import dna, fit, profile_refresh as refresh, resume
from jobhawk import profile_library as library


CV = """Experience
Chef at Cloudfern Bakery
Designed copper kettles for hearths.
Skills: Embercraft
"""
ERROR = "Saved profiles are unavailable or changed. Run a fresh setup."


class ProfileLibrary(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        for name in ("socket.getaddrinfo", "socket.socket", "jobhawk.resume.read_document",
                     "jobhawk.profile_refresh.automatic"):
            self.enterContext(patch(name, side_effect=AssertionError(name)))
        self.root = self.home / "private collection"
        self.registry = self.home / ".jobhawk" / "autopilot" / "profile-refresh.json"
        self.libraries = {}

    def save(self, relative="private folder", *, root=None, profile=None):
        root = root or self.root
        root.mkdir(mode=0o700, exist_ok=True)
        folder = root / relative
        folder.mkdir(mode=0o700, exist_ok=True)
        data = profile if profile is not None else dna.build(CV)
        path = dna.save(folder, data)
        entry = self.libraries.setdefault(str(root), dict(identity=refresh._pin(root.stat()), folders={}))
        entry["folders"][relative] = refresh._pin(folder.stat())
        return path

    def register(self):
        with refresh._registry(create=True) as libraries:
            libraries.clear()
            libraries.update(self.libraries)

    def refused(self, expected=None):
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            with self.assertRaises(ValueError) as caught:
                library.load(expected)
        self.assertEqual(str(caught.exception), ERROR)
        self.assertIsNone(caught.exception.__context__)
        self.assertEqual(out.getvalue() + err.getvalue(), "")

    def test_missing_registration_and_legacy_state_never_create_history(self):
        self.refused()
        self.assertEqual(list(self.home.iterdir()), [])
        self.save()
        self.register()
        before = self.registry.read_bytes()
        (self.home / ".jobbird").mkdir(mode=0o700)
        self.refused()
        self.assertEqual(self.registry.read_bytes(), before)

    def test_sorted_complete_catalog_and_grant_use_only_controlled_fields(self):
        target = dna.build(CV, roles=["Parcel Ember Curator", "Senior Pharmacy Technician",
                                      "CMS Developer", "Web Developer", "Chef", "Data Scientist"])
        inferred = dna.build(CV)
        adjacent = dna.build("Skills: sql, Excel, Embercraft")
        self.assertEqual([p["roles"][0]["origin"] for p in (target, inferred, adjacent)],
                         ["target", "inferred", "adjacent"])
        roots = [self.home / "first", self.home / "second"]
        for i in reversed(range(33)):
            profile = (target, inferred, adjacent)[i % 3]
            profile.update(search_titles=["Nurse", "not public"], research_plan=[{"title": "Nurse"}],
                           confirmed=[{"answer": "Managed dragons with Python."}],
                           context=[{"summary": "Built rockets with Java."}],
                           location="React", notes="Delivered meteors with Java.", score=100)
            self.save(f"private {i:02}", root=roots[i // 17], profile=profile)
        self.register()
        self.save("extra", profile=dna.build(CV, roles=["Teacher"]), root=roots[0])
        before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.home.rglob("*") if p.is_file()}
        scandir = os.scandir

        def check_access(path):
            # storage.directory checks Windows access by opening the state directory.
            if os.name == "nt" and path == self.home / ".jobhawk":
                return scandir(path)
            raise AssertionError("scan")

        with (patch.object(os, "scandir", check_access),
              patch.object(os, "mkdir", side_effect=AssertionError("create")),
              patch.object(dna, "_locked", side_effect=AssertionError("lock")),
              patch.object(dna, "save", side_effect=AssertionError("write")),
              patch.object(refresh, "_read", wraps=refresh._read) as read):
            catalog = library.load()
        self.assertEqual(read.call_count, 33)
        self.assertEqual({p: (p.read_bytes(), p.stat().st_mtime_ns)
                          for p in self.home.rglob("*") if p.is_file()}, before)
        self.assertIs(type(catalog.profiles), tuple)
        self.assertIs(type(catalog.grant), dict)
        self.assertRegex(catalog.grant["digest"], r"^[0-9a-f]{64}$")
        self.assertEqual(catalog.grant, dict(version="profiles-v1", count=33, digest=catalog.grant["digest"],
                                             families=["Pharmacy Technician", "Software Engineer",
                                                       "Chef", "Data Analyst"]))
        duties = fit._duties("designed copper kettles for hearths.")
        self.assertTrue(duties)
        for i, profile in enumerate(catalog.profiles):
            self.assertEqual(profile.key, f"P{i + 1:03}")
            self.assertEqual(profile.families, (("Pharmacy Technician", "Software Engineer", "Chef"),
                                                ("Chef",), ("Data Analyst",))[i % 3])
            self.assertEqual(profile.skills, frozenset(("SQL", "Excel")) if i % 3 == 2 else frozenset())
            self.assertEqual(profile.duties, frozenset() if i % 3 == 2 else duties)
            self.assertEqual(profile.signals, frozenset(("data analysis",)) if i % 3 == 2 else frozenset())
            for field in (profile.skills, profile.duties, profile.signals):
                self.assertIs(type(field), frozenset)
        report = repr(catalog) + repr(catalog.profiles) + json.dumps(catalog.grant)
        for token in ("copper", "SQL", "data analysis", "Embercraft", "Parcel", "private", str(self.home)):
            self.assertNotIn(token, report)
        # The registry's insertion order and unregistered files have no effect.
        state = json.loads(self.registry.read_bytes())
        self.registry.write_text(json.dumps(state, sort_keys=True), encoding="utf-8")
        self.assertEqual(library.load(json.loads(json.dumps(catalog.grant))), catalog)

    def test_expected_is_a_strict_bounded_json_grant_before_library_access(self):
        self.save(".")
        self.register()
        grant = library.load().grant
        invalid = [False, [], {}, dict(grant, extra=1), dict(grant, version="profiles-v2"),
                   dict(grant, families=("Chef",)), dict(grant, families=[]),
                   dict(grant, families=[{}]), dict(grant, families=["Chef", "Chef"]),
                   dict(grant, families=["CMS Developer"]), dict(grant, families=["private"]),
                   dict(grant, families=["Chef", "Teacher", "Data Analyst", "Business Analyst"])]
        invalid.extend(dict(grant, count=n) for n in (True, 1.0, 0, -1, 513, "1"))
        invalid.extend(dict(grant, digest=s) for s in (None, "A" * 64, "g" * 64, "a" * 63, "a" * 65))
        with patch.object(refresh, "_registry", side_effect=AssertionError("invalid grant read state")):
            for i, candidate in enumerate(invalid):
                with self.subTest(case=i):
                    self.refused(candidate)
        with patch.object(refresh, "_decode", side_effect=AssertionError("decoded unapproved corpus")):
            self.refused(dict(grant, digest="0" * 64))
            self.refused(dict(grant, count=2))
        self.refused(dict(grant, families=["Teacher"]))

    def test_byte_changes_and_identical_replacements_invalidate_approval(self):
        path = self.save()
        self.register()
        expected = library.load().grant
        data = path.read_bytes()
        path.write_bytes(data.replace(b"copper", b"silver"))
        self.refused(expected)
        updated = library.load().grant
        self.assertNotEqual(expected["digest"], updated["digest"])
        path.write_bytes(data)
        grant = library.load().grant
        self.save()
        self.assertEqual(path.read_bytes(), data)
        self.refused(grant)

    def test_directory_identity_and_registration_paths_are_pinned(self):
        path = self.save()
        self.register()
        expected = library.load().grant
        moved = path.parent.rename(self.root / "new name")
        self.refused()
        folders = self.libraries[str(self.root)]["folders"]
        folders[moved.name] = folders.pop(path.parent.name)
        self.register()
        self.refused(expected)
        current = library.load().grant
        old = self.root.rename(self.home / "old")
        self.root.mkdir(mode=0o700)
        (old / moved.name).rename(moved)
        self.refused()
        self.libraries[str(self.root)]["identity"] = refresh._pin(self.root.stat())
        self.register()
        self.refused(current)
        current = library.load().grant
        displaced = moved.rename(self.root / "displaced")
        moved.mkdir(mode=0o700)
        (displaced / path.name).rename(moved / path.name)
        self.refused()
        folders[moved.name] = refresh._pin(moved.stat())
        self.register()
        self.refused(current)

    def test_registry_rejects_bad_paths_duplicate_physical_profiles_and_overflow(self):
        path = self.save()
        self.register()
        before = self.registry.read_bytes()
        duplicate = dict(identity=refresh._pin(path.parent.stat()), folders={".": refresh._pin(path.parent.stat())})
        invalid = [b"[]", b'{"version":1,"libraries":{},"libraries":{}}',
                   json.dumps(dict(version=1, libraries={})).encode(),
                   json.dumps(dict(version=1, libraries=self.libraries | {str(path.parent): duplicate})).encode()]
        for name in ("../hidden", ".jobhawk", "nested/../folder", str(self.home)):
            invalid.append(before.replace(b"private folder", json.dumps(name)[1:-1].encode()))
        for i, data in enumerate(invalid):
            with self.subTest(case=i):
                self.registry.write_bytes(data)
                self.refused()
                self.assertEqual(self.registry.read_bytes(), data)
        self.registry.write_bytes(before)
        self.save("second")
        self.register()
        with patch.object(refresh, "_FILES", 1), patch.object(refresh, "_read", side_effect=AssertionError):
            self.refused()

    def test_missing_unsafe_and_native_inputs_hold_entire_catalog(self):
        self.save("first")
        path = self.save("second")
        self.register()
        if os.name == "posix":
            for item in (path, path.parent, self.root, self.registry):
                with self.subTest(directory=item.is_dir()):
                    item.chmod(0o755 if item.is_dir() else 0o644)
                    self.refused()
                    item.chmod(0o700 if item.is_dir() else 0o600)
        lock = path.with_name("snapshot.sqlite3")
        lock.write_bytes(b"fictional")
        self.refused()
        lock.unlink()
        link = self.home / "hardlink"
        os.link(path, link)
        self.refused()
        link.unlink()
        path.rename(self.home / "away")
        self.refused()

    def test_file_and_directory_links_are_rejected(self):
        path = self.save()
        self.register()
        original = path.rename(self.home / "away")
        try:
            path.symlink_to(original)
        except OSError:
            if os.name == "nt":
                self.skipTest("Windows symlinks unavailable")  # check-tests: allow Windows without symlinks
            raise
        self.refused()
        path.unlink()
        original.rename(path)
        moved = path.parent.rename(self.home / "moved")
        path.parent.symlink_to(moved, target_is_directory=True)
        self.refused()

    def test_file_and_cumulative_budgets_apply_before_decode(self):
        path = self.save("one")
        self.save("two")
        self.register()
        size = path.stat().st_size
        with patch.object(refresh, "_decode", side_effect=AssertionError("decoded over budget")):
            for limit, value in (("_BYTES", size - 1), ("_TOTAL", size * 2 - 1)):
                with self.subTest(limit=limit), patch.object(refresh, limit, value):
                    self.refused()
        with patch.object(refresh, "_BYTES", size), patch.object(refresh, "_TOTAL", size * 2):
            self.assertEqual([p.key for p in library.load().profiles], ["P001", "P002"])

    def test_duty_budget_counts_each_profile_and_deduplicates_its_references(self):
        data = dna.build(CV)
        data["roles"] *= 2
        self.save("one", profile=data)
        self.save("two", profile=data)
        self.register()
        duties = fit._duties("designed copper kettles for hearths.")
        with patch.object(library, "_MAX_DUTIES", 2 * len(duties) - 1):
            self.refused()
        with patch.object(library, "_MAX_DUTIES", 2 * len(duties)):
            self.assertEqual([p.duties for p in library.load().profiles], [duties, duties])

    def historical(self, labels, lines=7):
        data = dna.build(CV)
        data["transferable"] = labels
        data["roles"][0]["transferable"] = labels[:2]
        data["transferable_evidence"] = [
            dict(skill=label, evidence=["Trained bakers in hearth techniques."], source_lines=[5])
            for label in labels
        ]
        data["transferable_evidence"][0].update(
            evidence=[f"Trained bakers in method {n}." for n in range(lines)],
            source_lines=list(range(5, 5 + lines)))
        return data

    def test_historical_transfers_keep_only_current_signals_and_role_duties(self):
        labels = ["mentoring"] + [f"retired {i}" for i in range(len(dna._SIGNALS))]
        self.save(profile=self.historical(labels))
        self.register()
        catalog = library.load()
        expected = library.Profile("P001", ("Chef",), frozenset(),
                                   fit._duties("designed copper kettles for hearths."), frozenset({"mentoring"}))
        self.assertEqual(catalog.profiles, (expected,))
        self.assertNotIn("retired", repr(catalog.profiles) + json.dumps(catalog.grant))
        self.assertEqual(library.load(catalog.grant), catalog)

    def coordination_profile(self, citation, visible="Managed vendor contracts."):
        data = dna.build(f"{visible}\n{citation}", roles=["Project Manager"])
        # The saved role excerpt ends before the cited transferable evidence.
        data["roles"] = data["roles"][:1]
        data["roles"][0].update(evidence=[visible], source_lines=[1])
        return data

    def test_sparse_coordination_requires_an_independent_trigger_in_the_citation(self):
        cases = (("Managed rollouts.", "delivery", False),
                 ("Managed budget projects.", "budget tracking", False),
                 ("Coordinated schedules.", "scheduling", True),
                 ("Project planning and Agile delivery.", "delivery", True))
        duties = fit._duties("managed vendor contracts.")
        self.assertEqual(len({action for action, _ in duties}), 1)
        for i, (citation, other, independent) in enumerate(cases):
            with self.subTest(case=i):
                data = self.coordination_profile(citation)
                self.assertEqual(set(data["transferable"]), {"project coordination", other})
                self.save(profile=data)
                self.register()
                profile, = library.load().profiles
                self.assertEqual(profile.duties, duties)
                self.assertEqual(profile.signals, frozenset(data["transferable"] if independent else [other]))

    def test_sparse_coordination_checks_only_its_own_complete_citations(self):
        data = self.coordination_profile("Coordinated rollouts.")
        item = next(row for row in data["transferable_evidence"] if row["skill"] == "project coordination")
        for i, citations in enumerate(([], ["Unrecognized."], ["Project plann"], ["Project", "planning"],
                                      ["x" * 1020 + " PMP"], ["Managed rollouts.", "PMP"])):
            with self.subTest(case=i):
                item.update(evidence=citations, source_lines=list(range(3, 3 + len(citations))))
                self.save(profile=data)
                self.register()
                profile, = library.load().profiles
                expected = {"delivery", "project coordination"} if "PMP" in citations else {"delivery"}
                self.assertEqual(profile.signals, expected)
                self.assertEqual(profile.duties, fit._duties("managed vendor contracts."))

    def test_coordination_filter_leaves_multiple_actions_and_single_signals_unchanged(self):
        rich = self.coordination_profile("Managed rollouts.", "Managed vendor contracts. Tested equipment.")
        single = self.coordination_profile("Managed projects.")
        self.save("one", profile=rich)
        self.save("two", profile=single)
        self.register()
        first, second = library.load().profiles
        self.assertEqual(len({action for action, _ in first.duties}), 2)
        self.assertEqual(first.signals, {"project coordination", "delivery"})
        self.assertEqual(second.signals, {"project coordination"})

    def test_mismatched_retired_labels_fail_before_vocabulary_filtering(self):
        data = self.historical(["mentoring", "retired one"])
        data["transferable_evidence"][1]["skill"] = "retired two"
        self.save(profile=data)
        self.register()
        self.refused()
        data["transferable_evidence"][1]["skill"] = "retired one"
        data["roles"][0]["transferable"] = ["retired two"]
        self.save(profile=data)
        self.refused()

    def test_historical_label_and_reference_bounds(self):
        labels = ["x" * 80] + [f"retired {i}" for i in range(511)]
        self.save(profile=self.historical(labels, 4096))
        self.register()
        self.assertEqual(library.load().profiles[0].signals, frozenset())
        for i, invalid in enumerate((labels + ["extra"], ["x" * 81], ["duplicate"] * 2,
                                     [""], ["  "], ["bad\nlabel"], [True])):
            with self.subTest(case=i):
                self.save(profile=self.historical(invalid))
                self.refused()
        data = self.historical(["retired"], 4097)
        self.save(profile=data)
        self.refused()
        data["transferable_evidence"][0]["source_lines"].pop()
        data["transferable_evidence"][0]["evidence"] = ["Trained bakers."]
        self.save(profile=data)
        self.refused()

    def test_malformed_data_and_unusable_profiles_are_never_silently_dropped(self):
        self.save("one")
        path = self.save("two")
        self.register()
        base = dna.build(CV)
        role = base["roles"][0]
        broken = [b"\xff", b"{", b"[]", b'{"unknown":1,"unknown":2,' + path.read_bytes()[1:]]
        edits = [dict(schema_version=True), dict(schema_version=2), dict(roles=[]),
                 dict(skills=[{}]), dict(skills=["s"] * 513), dict(skills=["x" * 81]),
                 dict(transferable=[{}]), dict(transferable=["private"]),
                 dict(transferable_evidence=[{}]), dict(timeline=[{}])]
        for fields in (dict(title="Parcel Ember Curator"), dict(origin="unknown"),
                       dict(source_lines=[True, 2]), dict(source_lines=[0, 2]),
                       dict(source_lines=[1, resume._MAX_TEXT + 1]), dict(source_lines=[]),
                       dict(evidence=["title", {}]), dict(evidence=["title", "x" * 1025]),
                       dict(source_lines=[1] * 9, evidence=["quote"] * 9),
                       dict(transferable=["private"])):
            edits.append(dict(roles=[dict(role, **fields)]))
        broken.extend(json.dumps(dict(base, **edit)).encode() for edit in edits)
        for i, data in enumerate(broken):
            with self.subTest(case=i):
                path.write_bytes(data)
                self.refused()

    def test_forced_changes_to_earlier_file_and_registry_during_decode(self):
        first = self.save("first")
        self.save("last")
        self.register()
        decode = refresh._decode
        for path in (first, self.registry):
            expected = library.load().grant
            original = path.read_bytes()
            seen = 0

            def change(data):
                nonlocal seen
                seen += 1
                if seen == 2:
                    path.write_bytes(b"{}")
                return decode(data)

            with self.subTest(registry=path == self.registry), patch.object(refresh, "_decode", change):
                self.refused(expected)
                self.assertEqual(seen, 2)
            path.write_bytes(original)
