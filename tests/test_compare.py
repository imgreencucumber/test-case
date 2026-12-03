import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from compare import compare


ROOT = Path(__file__).resolve().parents[1]


class ComparisonTests(unittest.TestCase):
    def run_comparison(self, catalog, supplier, encoding="utf-8-sig"):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            (base / "catalog.csv").write_text(catalog, encoding=encoding)
            (base / "supplier.csv").write_text(supplier, encoding=encoding)
            return compare(base / "catalog.csv", base / "supplier.csv", encoding)

    def test_assignment_result(self):
        report = compare(ROOT / "data/catalog.csv", ROOT / "data/supplier.csv")
        self.assertEqual(report["summary"], {
            "catalog_rows": 6, "supplier_rows": 10, "unique_skus": 8,
            "new": 1, "changed": 3, "unchanged": 1, "review": 3,
            "missing_from_price": 0, "issues": 3, "duplicates_ignored": 1,
        })
        items = {item["sku"]: item for item in report["items"]}
        self.assertEqual({sku: item["status"] for sku, item in items.items()}, {
            "PBM-101": "changed", "PBM-205": "changed", "PBM-310": "review",
            "PBM-410": "changed", "PBM-520": "review", "PBM-700": "unchanged",
            "PBM-810": "new", "PBM-820": "review",
        })
        self.assertEqual(items["PBM-205"]["new_unit_price"], "240.00")
        self.assertEqual(items["PBM-205"]["new_stock_units"], 20)
        self.assertEqual(items["PBM-205"]["changes"], ["price", "stock"])
        self.assertEqual(items["PBM-810"]["new_unit_price"], "1790.00")
        self.assertEqual(items["PBM-810"]["new_stock_units"], 4)
        self.assertTrue(items["PBM-810"]["can_publish"])
        self.assertEqual(items["PBM-700"]["changes"], [])

    def test_identical_duplicates_after_sku_normalization(self):
        report = self.run_comparison("PBM-101;240;6\n",
                                     "pbm-101 ;Свеча;260;1;9\nPBM-101;Свеча;260;1;9\n")
        item = report["items"][0]
        self.assertEqual(item["sku"], "PBM-101")
        self.assertEqual(item["new_stock_units"], 9)  # Not 18.
        self.assertEqual(item["supplier_lines"], [1, 2])
        self.assertEqual(report["duplicates"], [{"source": "supplier", "sku": "PBM-101",
                                                "kept_line": 1, "duplicate_lines": [2]}])

    def test_conflict_blocks_entire_sku_and_preserves_rows(self):
        report = self.run_comparison("PBM-310;1050;4\n",
                                     "PBM-310;Цепь;1100;1;5\nPBM-310;Цепь;1180;1;5\n")
        item = report["items"][0]
        self.assertEqual(item["status"], "review")
        self.assertIsNone(item["new_unit_price"])
        self.assertIsNone(item["new_stock_units"])
        self.assertFalse(item["can_publish"])
        issue = report["issues"][0]
        self.assertEqual(issue["lines"], [1, 2])
        self.assertEqual([row[2] for row in issue["raw_rows"]], ["1100", "1180"])

    def test_zero_stock_is_valid_but_unavailable(self):
        report = self.run_comparison("A;900;3\n", "A;Колодки;900;1;0\n")
        item = report["items"][0]
        self.assertEqual(item["changes"], ["stock", "availability"])
        self.assertEqual(item["new_stock_units"], 0)
        self.assertEqual(item["publication_status"], "unavailable")
        self.assertFalse(item["can_publish"])
        self.assertEqual(report["issues"], [])

    def test_invalid_values_require_review(self):
        for supplier in (
            "A;Товар;;1;3\n", "A;Товар;300;0;3\n", "A;Товар;-1;1;3\n",
            "A;Товар;10;1;-1\n", "A;Товар;NaN;1;3\n", "A;Товар;Infinity;1;3\n",
            "A;Товар;10;1.5;3\n", "A;Товар;10;1;2.5\n", "A;Товар;abc;1;3\n",
        ):
            with self.subTest(supplier=supplier):
                report = self.run_comparison("", supplier)
                self.assertEqual(report["items"][0]["status"], "review")
                self.assertFalse(report["items"][0]["can_publish"])
                self.assertEqual(report["issues"][0]["code"], "invalid_row")

    def test_valid_row_does_not_override_invalid_row(self):
        report = self.run_comparison("", "A;Товар;300;1;3\nA;Товар;;1;3\n")
        self.assertEqual(report["items"][0]["status"], "review")
        self.assertIsNone(report["items"][0]["new_unit_price"])

    def test_catalog_duplicates_and_conflicts(self):
        for second, expected in (("A;10;2", "unchanged"), ("A;11;2", "review")):
            with self.subTest(second=second):
                report = self.run_comparison(f"A;10;2\n{second}\n", "A;Товар;10;1;2\n")
                self.assertEqual(report["items"][0]["status"], expected)
                self.assertEqual(report["items"][0]["catalog_lines"], [1, 2])

    def test_missing_supplier_sku_does_not_become_zero(self):
        report = self.run_comparison("A;10;2\n", "")
        item = report["items"][0]
        self.assertEqual(item["status"], "missing_from_price")
        self.assertEqual(item["old_stock_units"], 2)
        self.assertIsNone(item["new_stock_units"])

    def test_decimal_comma_and_half_up_rounding(self):
        report = self.run_comparison("A;0,34;3\nB;1.00;1\n",
                                     "A;Товар;1;3;2\nB;Товар;2,01;2;1\n")
        a, b = report["items"]
        self.assertEqual(a["new_unit_price"], "0.33")
        self.assertEqual(a["new_stock_units"], 6)
        self.assertEqual(b["new_unit_price"], "1.01")

    def test_rounding_does_not_hide_conflicting_pack_prices(self):
        report = self.run_comparison("", "A;Товар;1.001;1;1\nA;Товар;1.002;1;1\n")
        self.assertEqual(report["items"][0]["status"], "review")

    def test_empty_sku_and_wrong_column_count_are_reported(self):
        report = self.run_comparison("", ";Товар;1;1;1\nB;Товар;1\n")
        self.assertEqual(len(report["issues"]), 2)
        self.assertEqual(report["issues"][0]["lines"], [1])
        self.assertEqual(report["items"][0]["sku"], "B")
        self.assertEqual(report["items"][0]["status"], "review")

    def test_empty_files(self):
        report = self.run_comparison("", "")
        self.assertEqual(report["items"], [])
        self.assertEqual(report["summary"]["unique_skus"], 0)

    def test_cli_with_new_inputs_and_csv_roundtrip(self):
        with tempfile.TemporaryDirectory(prefix="pbm test ") as directory:
            base = Path(directory)
            catalog, supplier, output = base / "каталог.csv", base / "прайс.csv", base / "out"
            catalog.write_text("X;12;1\n", encoding="cp1251")
            supplier.write_text('X;"Товар; новый";30;2;3\n', encoding="cp1251")
            result = subprocess.run([
                sys.executable, str(ROOT / "compare.py"), "--catalog", str(catalog),
                "--supplier", str(supplier), "--out", str(output), "--encoding", "cp1251",
            ], capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads((output / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["items"][0]["new_unit_price"], "15.00")
            self.assertEqual(report["items"][0]["new_stock_units"], 6)
            with (output / "comparison.csv").open(encoding="utf-8-sig", newline="") as handle:
                row = next(csv.DictReader(handle, delimiter=";"))
            self.assertEqual(row["name"], "Товар; новый")
            self.assertEqual(row["sku"], "X")
            self.assertEqual(len(list(output.iterdir())), 4)

    def test_cli_read_error_has_nonzero_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            result = subprocess.run([
                sys.executable, str(ROOT / "compare.py"), "--catalog", str(base / "missing.csv"),
                "--supplier", str(base / "missing2.csv"), "--out", str(base / "out"),
            ], capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertFalse((base / "out").exists())

    def test_cli_refuses_to_overwrite_input(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            catalog = base / "comparison.csv"
            catalog.write_text("A;10;1\n", encoding="utf-8")
            result = subprocess.run([
                sys.executable, str(ROOT / "compare.py"), "--catalog", str(catalog),
                "--supplier", str(catalog), "--out", str(base),
            ], capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(catalog.read_text(encoding="utf-8"), "A;10;1\n")


if __name__ == "__main__":
    unittest.main()
