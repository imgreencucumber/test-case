import base64
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from compare import compare, write_outputs


BASE = Path(__file__).resolve().parents[1]


class WebEngineTests(unittest.TestCase):
    def test_examples_are_in_sync(self):
        for relative in ("data/catalog.csv", "data/supplier.csv"):
            self.assertEqual((BASE / relative).read_bytes(), (BASE / "docs" / relative).read_bytes())

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for Python/JavaScript conformance tests")
    def test_javascript_reports_and_exports_match_python(self):
        cases = [
            ((BASE / "data/catalog.csv").read_text(encoding="utf-8"), (BASE / "data/supplier.csv").read_text(encoding="utf-8")),
            ("A;240;6\n", "a ;Свеча;260;1;9\nA;Свеча;260.00;1.0;9\n"),
            ("A;1050;4\n", "A;Цепь;1100;1;5\nA;Цепь;1180;1;5\n"),
            ("", "A;Товар;1.001;1;1\nA;Товар;1.002;1;1\n"),
            ("", "A;Товар;300;1;3\nA;Товар;;1;3\n"),
            ("A;10;2\nA;10.0;2.0\n", "A;Товар;10;1;2\n"),
            ("A;10;2\nA;11;2\n", "A;Товар;10;1;2\n"),
            ("A;10;2\n", ""),
            ("", ""),
            ("A;900;3\n", "A;Колодки;900;1;0\n"),
            ("A;0,34;3\nB;1;1\n", "A;Товар;1;3;2\nB;Товар;2,01;2;1\n"),
            ("", ";Товар;1;1;1\nB;Товар;1\n"),
            ("\nA;1;1\r\n", 'A;"Товар; с ""кавычками""";1;1;2\r\n'),
            ("A;1;1\r\nB;1;1", 'A;"Первая\r\nвторая строка";1;1;2\r\nB;Товар;1;1;1'),
            ("A;1;1", "A;Товар;1;3;9007199254740993"),
            ("A;-0.00;0", "A;Товар;0;1;0"),
            ("A;100;2", "A;Товар;1e3;1e1;2e0"),
        ]
        for bad in (";1;3", "300;0;3", "-1;1;3", "10;1;-1", "NaN;1;3", "Infinity;1;3", "10;1.5;3", "10;1;2.5", "abc;1;3"):
            cases.append(("", "A;Товар;" + bad))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            payload, expected = [], []
            for index, (catalog, supplier) in enumerate(cases):
                case = root / str(index)
                case.mkdir()
                c_path, s_path = case / "catalog.csv", case / "supplier.csv"
                with c_path.open("w", encoding="utf-8-sig", newline="") as handle:
                    handle.write(catalog)
                with s_path.open("w", encoding="utf-8-sig", newline="") as handle:
                    handle.write(supplier)
                result = compare(c_path, s_path)
                output = case / "output"
                write_outputs(result, output)
                expected.append((result, output))
                payload.append({"catalog": catalog, "supplier": supplier, "inputs": result["inputs"]})
            completed = subprocess.run(["node", str(BASE / "tests/check_web_engine.mjs")],
                                       input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                                       capture_output=True, timeout=30)
            self.assertEqual(completed.returncode, 0, completed.stderr.decode("utf-8"))
            actual = json.loads(completed.stdout)
            self.assertEqual(len(actual), len(expected))
            for index, ((report, output), js) in enumerate(zip(expected, actual)):
                with self.subTest(case=index):
                    self.assertEqual(js["report"], report)
                    for name, encoded in js["files"].items():
                        exported = base64.b64decode(encoded)
                        if name == "report.json":
                            # Python's text files use native OS line endings; data must match.
                            self.assertEqual(json.loads(exported), report)
                        else:
                            self.assertEqual(exported, (output / name).read_bytes(), name)


if __name__ == "__main__":
    unittest.main()
