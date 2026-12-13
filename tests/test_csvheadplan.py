import codecs
import itertools
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "csvheadplan.py"


class CsvHeadPlanTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.expected = self.directory / "expected.csv"
        self.incoming = self.directory / "incoming export.csv"

    def headers(self, expected, incoming):
        self.expected.write_bytes(expected.encode("utf-8"))
        self.incoming.write_bytes(incoming.encode("utf-8"))

    def run_cli(self, *options):
        return subprocess.run(
            [sys.executable, "-X", "utf8", str(SCRIPT),
             str(self.expected), str(self.incoming), *options],
            cwd=self.directory,
            capture_output=True,
            encoding="utf-8",
            timeout=15,
        )

    def report(self, exit_code, *options):
        result = self.run_cli(*options)
        self.assertEqual(result.returncode, exit_code, result.stderr)
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout)

    def assert_input_error(self, *options):
        result = self.run_cli(*options)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertTrue(result.stderr.strip())
        self.assertNotIn("Traceback (most recent call last)", result.stderr)
        return result.stderr

    def test_plan_applied_to_data_restores_expected_order(self):
        fields = ("order", "cost", "unit")
        values = {"order": "A45", "cost": "2.50", "unit": "kg"}
        for order in itertools.permutations(fields):
            with self.subTest(order=order):
                self.headers(",".join(fields), ",".join(order))
                plan = self.report(0)
                self.assertEqual(plan["status"], "ok")
                incoming_row = [values[field] for field in order]
                columns = plan["columns"]
                self.assertEqual(sorted(columns), [1, 2, 3])
                self.assertEqual(
                    [incoming_row[i - 1] for i in columns], ["A45", "2.50", "kg"]
                )

    def test_bom_unicode_quoted_comma_newline_and_escaped_quote(self):
        multiline = '"meas,ure\r\n""net"""'
        first = f'Å,{multiline},貨\r\n'
        second = f'{multiline},貨,Å\r\n'
        self.expected.write_bytes(codecs.BOM_UTF8 + first.encode("utf-8"))
        self.incoming.write_bytes(second.encode("utf-8"))
        self.assertEqual(self.report(0), {"status": "ok", "columns": [3, 1, 2]})

    def test_invalid_bytes_and_malformed_csv_in_data_rows_are_ignored(self):
        self.expected.write_bytes(b'id,cost\r\n\xff,"unclosed')
        self.incoming.write_bytes(b'cost,id\n"')
        self.assertEqual(self.report(0), {"status": "ok", "columns": [2, 1]})

    def test_delimiter_option_changes_only_its_own_file(self):
        for name, separator in [("comma", ","), ("semicolon", ";"), ("tab", "\t")]:
            for option in ["--expected-delimiter", "--incoming-delimiter"]:
                with self.subTest(name=name, option=option):
                    if option == "--expected-delimiter":
                        self.headers(f"id{separator}unit", "unit,id")
                    else:
                        self.headers("id,unit", f"unit{separator}id")
                    self.assertEqual(self.report(0, option, name), {
                        "status": "ok", "columns": [2, 1],
                    })

    def test_mixed_delimiters_with_quoted_name_bom_and_pair(self):
        self.headers('amount;"net;\tprice";amount\r\n', '\ufeff"net;\tprice"\tamount\tamount\r\n')
        report = self.report(
            0, "--expected-delimiter", "semicolon", "--incoming-delimiter", "tab",
            "--pair", "1=3",
        )
        self.assertEqual(report, {"status": "ok", "columns": [3, 1, 2]})

    def test_semicolon_in_single_column_name_with_default_delimiter(self):
        self.headers("street;unit\n", "street;unit\n")
        self.assertEqual(self.report(0), {"status": "ok", "columns": [1]})

    def test_unknown_delimiter_is_an_input_error(self):
        self.headers("id", "id")
        for option in ["--expected-delimiter", "--incoming-delimiter"]:
            with self.subTest(option=option):
                self.assert_input_error(option, "pipe")

    def test_mismatch_reports_counts_for_missing_extra_and_repeated_names(self):
        self.headers("id,net,net,tax", "id,net,fee,fee")
        report = self.report(1)
        self.assertEqual(report["status"], "mismatch")
        self.assertNotIn("columns", report)
        self.assertCountEqual(report["differences"], [
            {"name": "net", "expected": 2, "incoming": 1},
            {"name": "tax", "expected": 1, "incoming": 0},
            {"name": "fee", "expected": 0, "incoming": 2},
        ])

    def test_case_and_whitespace_are_significant(self):
        self.headers("Fee,fee, fee", " fee,Fee,fee")
        self.assertEqual(self.report(0), {"status": "ok", "columns": [2, 3, 1]})

    def test_identical_duplicate_headers_are_ambiguous(self):
        self.headers("date,amt,amt", "date,amt,amt")
        self.assertEqual(self.report(1), {
            "status": "ambiguous",
            "groups": [{"name": "amt", "expected": [2, 3], "incoming": [2, 3]}],
        })

    def test_partial_pair_reports_remaining_positions_for_each_group(self):
        self.headers("x,y,x,z,y,x", "y,x,x,x,z,y")
        report = self.report(1, "--pair", "3=2")
        self.assertEqual(report["status"], "ambiguous")
        self.assertNotIn("columns", report)
        self.assertCountEqual(report["groups"], [
            {"name": "x", "expected": [1, 6], "incoming": [3, 4]},
            {"name": "y", "expected": [2, 5], "incoming": [1, 6]},
        ])

    def test_pairs_resolve_repeated_names_and_infer_remaining_positions(self):
        self.headers("x,y,x,z,y,x", "y,x,x,x,z,y")
        plan = self.report(0, "--pair", "3=2", "--pair", "1=4", "--pair", "5=1")
        self.assertEqual(plan, {"status": "ok", "columns": [4, 6, 2, 5, 1, 3]})

    def test_wrong_name_reused_or_out_of_range_pair_is_an_input_error(self):
        self.headers("a,a,b", "a,b,a")
        for pairs in [
            ["1=2"], ["4=1"], ["1=4"],
            ["1=1", "1=3"], ["1=1", "2=1"], ["1=1", "1=1"],
        ]:
            with self.subTest(pairs=pairs):
                options = [word for pair in pairs for word in ("--pair", pair)]
                self.assert_input_error(*options)

    def test_malformed_pair_is_an_input_error(self):
        self.headers("id", "id")
        for pair in ["", "1", "1=1=1", "0=1", "1=-1", "１=1", "1=1.0"]:
            with self.subTest(pair=pair):
                self.assert_input_error("--pair", pair)

    def test_missing_file_is_an_input_error(self):
        self.expected.write_bytes(b"id\n")
        message = self.assert_input_error()
        self.assertIn(str(self.incoming), message)
        self.assertEqual(message.count(self.incoming.name), 1)

    def test_invalid_first_record_is_an_input_error(self):
        self.expected.write_bytes(b"id\n")
        for header in [b"", b"\r\n", b'id,""', b"id,\n", b'"id', b'id,\xff\n', b'id\x00\n']:
            with self.subTest(header=header):
                self.incoming.write_bytes(header)
                self.assert_input_error()


if __name__ == "__main__":
    unittest.main()
