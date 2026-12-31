"""Offline checks for the public title vocabulary and its generator."""

import hashlib
import io
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import mock_open, patch

from jobhawk.occupation_data import TITLES
from tools import build_occupations as builder


class OccupationDataTests(unittest.TestCase):
    def test_complete_catalog(self):
        self.assertIsInstance(TITLES, frozenset)
        self.assertTrue(1000 <= len(TITLES) <= 2000)
        snapshot = "\n".join(sorted(TITLES)).encode("ascii")
        self.assertEqual(hashlib.sha256(snapshot).hexdigest(),
                         "36b6b00336dd25504f23c8d2add58c012fdf19e31cf0d881f1387f192a48cc5d")
        self.assertEqual(len({title.casefold() for title in TITLES}), len(TITLES))
        placeholders = {"Role", "Title", "Job", "Position", "Unknown"}
        for title in TITLES:
            words = title.split(" ")
            self.assertTrue(2 <= len(words) <= 5, title)
            self.assertTrue(all(word.isalpha() for word in words), title)
            self.assertTrue(words[0].istitle() and words[-1].istitle(), title)
            self.assertTrue(all(word.istitle() or word in {"and", "of"} for word in words), title)
            self.assertTrue(placeholders.isdisjoint(words), title)

    def test_examples_across_occupation_groups(self):
        examples = {
            "Human Resources Manager", "Cost Accountant", "Software Developer",
            "Civil Engineer", "Environmental Scientist", "School Social Worker",
            "Legal Assistant", "Elementary School Teacher", "Graphic Designer",
            "Registered Nurse", "Dental Assistant", "Security Guard", "Sous Chef",
            "Commercial Cleaner", "Hair Stylist", "Real Estate Agent",
            "Customer Service Representative", "Farm Hand", "Industrial Electrician",
            "Diesel Mechanic", "Tool and Die Maker", "Truck Driver", "Intelligence Officer",
        }
        self.assertEqual(examples - TITLES, set())


class OccupationBuildTests(unittest.TestCase):
    def test_ranking_and_evidence_stay_with_each_code(self):
        rows = [
            ["A", "Test Pilots", "Test Pilot", "", "02,08"],
            ["A", "Test Pilots", "Flight Instructor", "", "02,04,08,09"],
            ["A", "Test Pilots", "Chief Pilot", "", "02,04,10"],
            ["A", "Test Pilots", "Student Pilot", "", "02,09"],
            ["B", "Editors", "Copy Editor", "", "02,10"],
            ["B", "Editors", "News Editor", "", "02,10"],
            ["B", "Editors", "Sports Editor", "", "02,10"],
            ["C", "Drivers", "Taxi Driver", "", "02,02"],
            ["D", "Drivers", "Taxi Driver", "", "10"],
            ["D", "Drivers", "Buggy Driver", "", "04,07"],
        ]
        expected = {"Test Pilot", "Flight Instructor", "Chief Pilot", "Copy Editor", "News Editor"}
        self.assertEqual(builder.select_titles(rows), expected)
        self.assertEqual(builder.select_titles(reversed(rows)), expected)

    def test_rejects_noise_even_with_multiple_sources(self):
        rejected = [
            "Carpenter", "A B", "Assistant  Engineer", "Store Manager ",
            "One Two Three Four Five Six", "Assistant (Temp)", "Love/Hate",
            "Manager 2", "Café Manager", "Job Title", "Current Role", "Unknown Position",
            "Role Player", "Lawn Mower", "Word Processor", "Apply Here", "Example Com",
            "https://example.com", "Contact user@example.org", "Office\nManager",
        ]
        rows = [[str(i), "Workers", title, "", "02,04,10"] for i, title in enumerate(rejected)]
        self.assertEqual(builder.select_titles(rows), set())

    def test_offline_generation_and_comparison(self):
        data = (
            b"O*NET-SOC Code,Title,Job Title,Short Title,Source(s)\r\n"
            b'X,Managers,GM (General Manager),GM,"02,04,10"\r\n'
            b'Y,Nurses,Registered Nurse (RN),RN,"02,04,10"\r\n'
            b'Z,Managers,Sales Manager (Extra),SM,"02,04,10"\r\n'
        )
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, "job_titles.csv")
            output = Path(folder, "occupation_data.py")
            source.write_bytes(data)
            with patch.multiple(builder, OUTPUT=output, SOURCE_BYTES=len(data),
                                SOURCE_SHA256=hashlib.sha256(data).hexdigest()):
                builder.main([str(source)])
                generated = output.read_bytes()
                self.assertNotIn(b"\r", generated)
                self.assertEqual(generated, builder.render({"General Manager", "Registered Nurse"}))
                builder.main([str(source), "--check"])
                output.write_bytes(b"outdated")
                with self.assertRaises(SystemExit) as error, redirect_stderr(io.StringIO()):
                    builder.main([str(source), "--check"])
                self.assertEqual(error.exception.code, 2)
                self.assertEqual(output.read_bytes(), b"outdated")
                for invalid in (data + b"x", data.replace(b"Nurse", b"Pilot"), data[:-1] + b"\xff"):
                    source.write_bytes(invalid)
                    stderr = io.StringIO()
                    with self.assertRaises(SystemExit) as error, redirect_stderr(stderr):
                        builder.main([str(source)])
                    self.assertEqual(error.exception.code, 2)
                    self.assertIn("unmodified O*NET 31.1", stderr.getvalue())
                    self.assertEqual(output.read_bytes(), b"outdated")

    def test_input_read_is_bounded(self):
        stream = mock_open(read_data=b"invalid")
        with patch.object(Path, "is_file", return_value=True), patch.object(Path, "open", stream):
            with self.assertRaises(ValueError):
                builder.build(Path("job_titles.csv"))
        stream.return_value.read.assert_called_once_with(4_506_557)

    def test_refuses_remote_paths_before_access(self):
        with patch.object(Path, "is_file", side_effect=AssertionError("unexpected access")):
            for name in ("https://example.org/source.csv", "file://host/data", "//host/data",
                         r"\\host\share\job_titles.csv"):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    builder.build(Path(name))
