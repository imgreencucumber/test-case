/* Browser/Node comparison engine. Money is calculated exactly with BigInt. */
const OUTPUT_FIELDS = ["sku", "name", "status", "changes", "old_unit_price", "new_unit_price",
  "old_stock_units", "new_stock_units", "publication_status", "can_publish", "catalog_lines", "supplier_lines"];

export class InputError extends Error {}

export function parseCSV(text) {
  text = text.replace(/^\uFEFF/, "");
  const rows = [];
  let fields = [], field = "", state = "start", line = 1, start = 1, started = false;
  const finishField = () => { fields.push(field); field = ""; state = "start"; };
  for (let i = 0; i < text.length; i++) {
    const char = text[i];
    const newline = char === "\r" || char === "\n";
    if (state === "quoted") {
      if (char === '"') {
        if (text[i + 1] === '"') { field += '"'; i++; }
        else state = "afterquote";
      } else if (newline) {
        field += char;
        if (char === "\r" && text[i + 1] === "\n") field += text[++i];
        line++;
      } else field += char;
      continue;
    }
    if (state === "afterquote" && char !== ";" && !newline) {
      throw new InputError(`Неверный CSV в строке ${line}: после закрывающей кавычки ожидается разделитель.`);
    }
    if (char === ";") { finishField(); started = true; }
    else if (newline) {
      if (started) { finishField(); rows.push({line: start, raw: fields}); }
      fields = []; field = ""; state = "start"; started = false;
      if (char === "\r" && text[i + 1] === "\n") i++;
      start = ++line;
    } else if (char === '"' && state === "start") { state = "quoted"; started = true; }
    else { field += char; state = "unquoted"; started = true; }
  }
  if (state === "quoted") throw new InputError(`Неверный CSV в строке ${start}: кавычки не закрыты.`);
  if (started) { finishField(); rows.push({line: start, raw: fields}); }
  return rows;
}

function pow10(power) {
  if (!Number.isSafeInteger(power) || power < 0 || power > 10000) throw new Error("Число выходит за допустимые пределы");
  return 10n ** BigInt(power);
}

function number(text, label, {integer = false, positive = false} = {}) {
  const source = text.trim().replaceAll(",", ".").replaceAll("_", "");
  if (/^[+-]?(?:s?nan\d*|inf(?:inity)?)$/i.test(source)) throw new Error(`${label}: требуется конечное число`);
  const match = /^([+-]?)(?:(\d+)(?:\.(\d*))?|\.(\d+))(?:e([+-]?\d+))?$/i.exec(source);
  if (!match) throw new Error(`${label}: пустое или нечисловое значение`);
  let scale = (match[3] || match[4] || "").length - Number(match[5] || 0);
  if (!Number.isSafeInteger(scale) || Math.abs(scale) > 10000) throw new Error("Число выходит за допустимые пределы");
  let coefficient = BigInt((match[2] || "0") + (match[3] || match[4] || ""));
  const negative = match[1] === "-";
  if (negative) coefficient = -coefficient;
  if (coefficient < 0n || (positive && coefficient === 0n)) {
    throw new Error(`${label}: требуется ${positive ? "положительное" : "неотрицательное"} число`);
  }
  if (coefficient === 0n) scale = 0;
  else while (coefficient % 10n === 0n) { coefficient /= 10n; scale--; }
  if (integer) {
    if (scale > 0) throw new Error(`${label}: требуется целое число`);
    return coefficient * pow10(-scale);
  }
  return {coefficient, scale, negative};
}

function canonical(decimal) { return ["number", decimal.coefficient.toString(), decimal.scale]; }
function integerSignature(value) { return ["integer", value.toString()]; }
function safeInteger(value) { return value <= BigInt(Number.MAX_SAFE_INTEGER) ? Number(value) : value; }

function unitPrice(value, packSize = 1n) {
  let numerator = value.coefficient * 100n, denominator = packSize;
  if (value.scale >= 0) denominator *= pow10(value.scale);
  else numerator *= pow10(-value.scale);
  let cents = numerator / denominator;
  if ((numerator % denominator) * 2n >= denominator) cents++;
  return (value.negative ? "-" : "") + (cents / 100n) + "." + (cents % 100n).toString().padStart(2, "0");
}

function loadSource(text, source) {
  const groups = new Map(), accepted = new Map(), blocked = new Set(), issues = [], duplicates = [];
  const width = source === "catalog" ? 3 : 5;
  const rows = parseCSV(text);
  for (const {line, raw} of rows) {
    const cells = raw.map(cell => cell.trim()), sku = cells[0].toUpperCase(), errors = [];
    let signature = cells.slice(1), name = "", price = null, stock = null;
    if (!sku) errors.push("Артикул: пустое значение");
    if (cells.length !== width) errors.push(`Ожидалось полей: ${width}, получено: ${cells.length}`);
    else {
      try {
        if (source === "catalog") {
          const value = number(cells[1], "Цена за штуку");
          stock = number(cells[2], "Остаток в штуках", {integer: true});
          signature = [canonical(value), integerSignature(stock)];
          price = unitPrice(value);
        } else {
          name = cells[1];
          const packPrice = number(cells[2], "Цена упаковки");
          const packSize = number(cells[3], "Штук в упаковке", {integer: true, positive: true});
          const packs = number(cells[4], "Остаток упаковок", {integer: true});
          signature = [name, canonical(packPrice), integerSignature(packSize), integerSignature(packs)];
          price = unitPrice(packPrice, packSize);
          stock = packs * packSize;
        }
      } catch (error) { errors.push(error.message); }
    }
    const record = {line, raw, signature: JSON.stringify(signature), name, price, stock, errors};
    if (sku) { if (!groups.has(sku)) groups.set(sku, []); groups.get(sku).push(record); }
    if (errors.length) issues.push({source, sku, lines: [line], code: "invalid_row", message: errors.join("; "), raw_rows: [raw]});
  }
  for (const [sku, records] of groups) {
    const variants = new Map();
    for (const record of records) {
      if (!variants.has(record.signature)) variants.set(record.signature, []);
      variants.get(record.signature).push(record);
    }
    for (const identical of variants.values()) {
      if (identical.length > 1) duplicates.push({source, sku, kept_line: identical[0].line, duplicate_lines: identical.slice(1).map(r => r.line)});
    }
    if (variants.size > 1) issues.push({source, sku, lines: records.map(r => r.line), code: "conflicting_duplicate",
      message: "Разные данные одного артикула; весь артикул требует проверки", raw_rows: records.map(r => r.raw)});
    if (variants.size > 1 || records.some(record => record.errors.length)) blocked.add(sku);
    else accepted.set(sku, records[0]);
  }
  return {groups, accepted, blocked, issues, duplicates, count: rows.length};
}

export function compareText(catalog, supplier, inputs = {catalog: "catalog.csv", supplier: "supplier.csv", encoding: "utf-8-sig"}) {
  const current = loadSource(catalog, "catalog"), incoming = loadSource(supplier, "supplier"), items = [];
  const skus = [...new Set([...current.groups.keys(), ...incoming.groups.keys()])].sort();
  for (const sku of skus) {
    const old = current.accepted.get(sku), next = incoming.accepted.get(sku), changes = [];
    let status, publication = "review";
    if (current.blocked.has(sku) || incoming.blocked.has(sku)) status = "review";
    else if (!next) status = "missing_from_price";
    else {
      publication = next.stock > 0n ? "available" : "unavailable";
      if (!old) status = "new";
      else {
        if (BigInt(old.price.replace(".", "")) !== BigInt(next.price.replace(".", ""))) changes.push("price");
        if (old.stock !== next.stock) changes.push("stock");
        if ((old.stock > 0n) !== (next.stock > 0n)) changes.push("availability");
        status = changes.length ? "changed" : "unchanged";
      }
    }
    const proposed = ["new", "changed", "unchanged"].includes(status) ? next : null;
    items.push({sku, name: proposed?.name || "", status, changes,
      old_unit_price: old?.price ?? null, new_unit_price: proposed?.price ?? null,
      old_stock_units: old ? safeInteger(old.stock) : null, new_stock_units: proposed ? safeInteger(proposed.stock) : null,
      publication_status: publication, can_publish: publication === "available",
      catalog_lines: (current.groups.get(sku) || []).map(r => r.line), supplier_lines: (incoming.groups.get(sku) || []).map(r => r.line)});
  }
  const issues = [...current.issues, ...incoming.issues], duplicates = [...current.duplicates, ...incoming.duplicates];
  const summary = {catalog_rows: current.count, supplier_rows: incoming.count, unique_skus: items.length};
  for (const status of ["new", "changed", "unchanged", "review", "missing_from_price"]) summary[status] = items.filter(item => item.status === status).length;
  summary.issues = issues.length;
  summary.duplicates_ignored = duplicates.reduce((sum, item) => sum + item.duplicate_lines.length, 0);
  return {inputs, summary, items, issues, duplicates};
}

// Match Python's JSON layout and preserve integers larger than Number.MAX_SAFE_INTEGER.
export function jsonStringify(value, indent = 0, depth = 0) {
  if (typeof value === "bigint") return value.toString();
  if (value === null || typeof value !== "object") return JSON.stringify(value);
  const array = Array.isArray(value), entries = array ? value : Object.entries(value);
  const [open, close] = array ? ["[", "]"] : ["{", "}"];
  if (!entries.length) return open + close;
  const pad = " ".repeat(indent * (depth + 1)), end = " ".repeat(indent * depth);
  const parts = entries.map(entry => array ? jsonStringify(entry, indent, depth + 1) :
    JSON.stringify(entry[0]) + ": " + jsonStringify(entry[1], indent, depth + 1));
  return indent ? open + "\n" + pad + parts.join(",\n" + pad) + "\n" + end + close : open + parts.join(", ") + close;
}

function csvText(fields, rows) {
  const quote = value => {
    let text = value == null ? "" : typeof value === "object" || typeof value === "boolean" ? jsonStringify(value) : String(value);
    if (/[;"\r\n]/.test(text)) text = '"' + text.replaceAll('"', '""') + '"';
    return text;
  };
  return "\uFEFF" + [fields, ...rows.map(row => fields.map(field => row[field]))].map(row => row.map(quote).join(";")).join("\r\n") + "\r\n";
}

export function exportFiles(report) {
  const encoder = new TextEncoder();
  return {
    "report.json": encoder.encode(jsonStringify(report, 2) + "\n"),
    "comparison.csv": encoder.encode(csvText(OUTPUT_FIELDS, report.items)),
    "issues.csv": encoder.encode(csvText(["source", "sku", "lines", "code", "message", "raw_rows"], report.issues)),
    "duplicates.csv": encoder.encode(csvText(["source", "sku", "kept_line", "duplicate_lines"], report.duplicates)),
  };
}
