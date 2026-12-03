import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { compareText, exportFiles, jsonStringify, parseCSV, InputError } from "../docs/engine.mjs";

test("assignment: all counts, unit conversion and unavailable stock", () => {
  const report = compareText(readFileSync(new URL("../data/catalog.csv", import.meta.url), "utf8"),
    readFileSync(new URL("../data/supplier.csv", import.meta.url), "utf8"));
  assert.deepEqual(report.summary, {catalog_rows:6,supplier_rows:10,unique_skus:8,new:1,changed:3,unchanged:1,review:3,missing_from_price:0,issues:3,duplicates_ignored:1});
  const item = report.items.find(item => item.sku === "PBM-205");
  assert.equal(item.new_unit_price, "240.00");
  assert.equal(item.new_stock_units, 20);
  assert.equal(report.items.find(item => item.sku === "PBM-410").can_publish, false);
});

test("exact half-up rounding, decimal comma and large prices", () => {
  const report = compareText("", "A;Товар;2,01;2;1\nB;Товар;12345678901234567.89;1;1\nC;Товар;1;3;1");
  assert.deepEqual(report.items.map(item => item.new_unit_price), ["1.01", "12345678901234567.89", "0.33"]);
});

test("numeric formatting does not create false conflicts", () => {
  const report = compareText("", "A;Товар;10;2;1\na ;Товар;10.00;2.0;1e0");
  assert.equal(report.summary.duplicates_ignored, 1);
  assert.equal(report.items[0].new_stock_units, 2);
});

test("multiline quoted CSV preserves source lines and escaped quotes", () => {
  assert.deepEqual(parseCSV('\r\nA;"Товар; с ""кавычками""\r\nи переносом";1;1;2\r\nB;Товар;1;1;1'), [
    {line:2, raw:["A", 'Товар; с "кавычками"\r\nи переносом', "1", "1", "2"]},
    {line:4, raw:["B", "Товар", "1", "1", "1"]},
  ]);
});

test("malformed CSV fails instead of producing partial results", () => {
  assert.throws(() => parseCSV('A;"unfinished'), InputError);
  assert.throws(() => parseCSV('A;"name"extra;1;1;1'), InputError);
});

test("very large stock quantities survive JSON export without precision loss", () => {
  const report = compareText("", "A;Товар;1;3;9007199254740993");
  assert.equal(report.items[0].new_stock_units, 27021597764222979n);
  const text = new TextDecoder().decode(exportFiles(report)["report.json"]);
  assert.match(text, /"new_stock_units": 27021597764222979/);
});

test("conflicts are detected before price rounding", () => {
  const report = compareText("", "A;Товар;1.001;1;1\nA;Товар;1.002;1;1");
  assert.equal(report.items[0].status, "review");
  assert.equal(report.items[0].new_unit_price, null);
});

test("zero stock is valid; invalid pack sizes require review", () => {
  const report = compareText("", "A;Товар;1;1;0\nB;Товар;1;0;3");
  assert.equal(report.items[0].publication_status, "unavailable");
  assert.equal(report.items[1].status, "review");
  assert.equal(report.issues.length, 1);
});

test("special SKU names and literal HTML remain data", () => {
  const report = compareText("", '__proto__;<img src=x onerror=alert(1)>;1;1;1');
  assert.equal(report.items[0].sku, "__PROTO__");
  assert.equal(report.items[0].name, "<img src=x onerror=alert(1)>");
  assert.match(jsonStringify(report), /<img src=x/);
});

test("missing supplier positions do not get zeroed", () => {
  const item = compareText("A;10;2", "").items[0];
  assert.equal(item.status, "missing_from_price");
  assert.equal(item.old_stock_units, 2);
  assert.equal(item.new_stock_units, null);
});
