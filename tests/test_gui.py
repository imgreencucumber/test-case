import json
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from gui import ComparisonApp, STATUSES


class DesktopTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display unavailable: {error}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.app = ComparisonApp(self.root)

    def wait_for_result(self):
        deadline = time.monotonic() + 10
        while self.app.busy and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertFalse(self.app.busy, "Desktop comparison did not finish")

    def load_demo(self):
        self.app.load_demo()
        self.wait_for_result()
        self.assertIsNotNone(self.app.report)

    def test_demo_filter_and_error_details(self):
        self.load_demo()
        self.assertEqual(len(self.app.items_tree.get_children()), 8)
        self.assertEqual(len(self.app.error_tree.get_children()), 3)
        self.assertEqual(len(self.app.duplicate_tree.get_children()), 1)
        self.app.filter.set(STATUSES["review"])
        self.assertEqual(len(self.app.items_tree.get_children()), 3)
        self.app.search.set("PBM-310")
        self.assertEqual(len(self.app.items_tree.get_children()), 1)
        self.app.items_tree.selection_set(self.app.items_tree.get_children()[0])
        self.app.show_item()
        self.assertIn("Разные данные", self.app.details.get("1.0", "end"))
        self.app.error_tree.selection_set("2")
        self.app.show_issue()
        self.assertIn("1180", self.app.details.get("1.0", "end"))

    def test_export_and_input_overwrite_guard(self):
        self.load_demo()
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            self.app.save_to(target)
            result = json.loads((target / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(result["summary"], self.app.report["summary"])
            self.assertEqual(len(list(target.iterdir())), 4)
            protected = target / "comparison.csv"
            original = protected.read_bytes()
            self.app.input_paths = (protected, target / "supplier.csv")
            with self.assertRaises(ValueError):
                self.app.save_to(target)
            self.assertEqual(protected.read_bytes(), original)

    def test_changed_inputs_invalidate_previous_result(self):
        self.load_demo()
        self.app.paths["catalog"].set("another.csv")
        self.assertIsNone(self.app.report)
        self.assertEqual(self.app.items_tree.get_children(), ())
        self.assertIn("disabled", self.app.save_button.state())

    def test_encoding_change_invalidates_previous_result(self):
        self.load_demo()
        self.app.encoding.set("Windows-1251")
        self.assertIsNone(self.app.report)
        self.assertIn("disabled", self.app.save_button.state())

    def test_read_error_is_shown_without_stale_result(self):
        with tempfile.TemporaryDirectory() as directory:
            self.app.paths["catalog"].set(str(Path(directory) / "missing.csv"))
            self.app.paths["supplier"].set(str(Path(directory) / "missing2.csv"))
            with patch("gui.messagebox.showerror") as error_dialog:
                self.app.start_compare()
                self.wait_for_result()
            error_dialog.assert_called_once()
            self.assertIsNone(self.app.report)
            self.assertIn("disabled", self.app.save_button.state())


if __name__ == "__main__":
    unittest.main()
