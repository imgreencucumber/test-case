"""Compare a piece-based catalog with a supplier's pack-based price list."""

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from pathlib import Path


OUTPUT_NAMES = ("report.json", "comparison.csv", "issues.csv", "duplicates.csv")


def validate_output_directory(directory: Path, inputs) -> None:
    """Keep every entry point from overwriting one of its input files."""
    resolved = {Path(path).resolve() for path in inputs}
    if any((directory / name).resolve() in resolved for name in OUTPUT_NAMES):
        raise ValueError("Результаты не должны перезаписывать входные файлы")


@dataclass
class Record:
    line: int
    raw: list[str]
    signature: tuple
    name: str = ""
    price: Decimal | None = None
    stock: int | None = None
    errors: tuple[str, ...] = ()


def number(value: str, label: str, *, integer: bool = False,
           positive: bool = False) -> Decimal:
    """Accept dot/comma decimals; reject missing, nonfinite and invalid values."""
    try:
        result = Decimal(value.strip().replace(",", "."))
    except InvalidOperation:
        raise ValueError(f"{label}: пустое или нечисловое значение") from None
    if not result.is_finite():
        raise ValueError(f"{label}: требуется конечное число")
    if result < 0 or (positive and result == 0):
        raise ValueError(f"{label}: требуется {'положительное' if positive else 'неотрицательное'} число")
    if integer and result != result.to_integral_value():
        raise ValueError(f"{label}: требуется целое число")
    return result


def money(value: Decimal) -> str:
    return format(value, ".2f")


def load_source(path: Path, source: str, encoding: str):
    groups = defaultdict(list)
    issues = []
    count = 0
    width = 3 if source == "catalog" else 5
    with path.open(encoding=encoding, newline="") as handle:
        reader = csv.reader(handle, delimiter=";", strict=True)
        while True:
            line = reader.line_num + 1
            try:
                raw = next(reader)
            except StopIteration:
                break
            # Empty physical lines are ignored, but an empty record (;;...) is an error.
            if not raw:
                continue
            count += 1
            cells = [cell.strip() for cell in raw]
            sku = cells[0].upper()
            errors = []
            signature = tuple(cells[1:])
            name, price, stock = "", None, None
            if not sku:
                errors.append("Артикул: пустое значение")
            if len(cells) != width:
                errors.append(f"Ожидалось полей: {width}, получено: {len(cells)}")
            else:
                try:
                    if source == "catalog":
                        price = number(cells[1], "Цена за штуку")
                        stock = int(number(cells[2], "Остаток в штуках", integer=True))
                        signature = (price, stock)
                    else:
                        name = cells[1]
                        pack_price = number(cells[2], "Цена упаковки")
                        pack_size = int(number(cells[3], "Штук в упаковке",
                                               integer=True, positive=True))
                        packs = int(number(cells[4], "Остаток упаковок", integer=True))
                        # Duplicates are compared before unit conversion/rounding.
                        signature = (name, pack_price, pack_size, packs)
                        with localcontext() as context:
                            context.prec = max(28, len(pack_price.as_tuple().digits)
                                               + len(str(pack_size)) + 4)
                            price = pack_price / pack_size
                        stock = packs * pack_size
                    with localcontext() as context:
                        context.prec = max(28, price.adjusted() + 4)
                        price = price.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                except (ValueError, InvalidOperation, OverflowError) as error:
                    errors.append(str(error) or "Число выходит за допустимые пределы")
            record = Record(line, raw, signature, name, price, stock, tuple(errors))
            if sku:
                groups[sku].append(record)
            if errors:
                issues.append({"source": source, "sku": sku, "lines": [line],
                               "code": "invalid_row", "message": "; ".join(errors),
                               "raw_rows": [raw]})

    accepted, blocked, duplicates = {}, set(), []
    for sku, records in groups.items():
        variants = defaultdict(list)
        for record in records:
            variants[record.signature].append(record)
        for identical in variants.values():
            if len(identical) > 1:
                duplicates.append({"source": source, "sku": sku,
                                   "kept_line": identical[0].line,
                                   "duplicate_lines": [r.line for r in identical[1:]]})
        if len(variants) > 1:
            issues.append({"source": source, "sku": sku,
                           "lines": [r.line for r in records], "code": "conflicting_duplicate",
                           "message": "Разные данные одного артикула; весь артикул требует проверки",
                           "raw_rows": [r.raw for r in records]})
        if len(variants) > 1 or any(r.errors for r in records):
            blocked.add(sku)
        else:
            accepted[sku] = records[0]
    return groups, accepted, blocked, issues, duplicates, count


def compare(catalog: Path, supplier: Path, encoding: str = "utf-8-sig") -> dict:
    c_groups, current, c_blocked, c_issues, c_dupes, c_count = load_source(catalog, "catalog", encoding)
    s_groups, incoming, s_blocked, s_issues, s_dupes, s_count = load_source(supplier, "supplier", encoding)
    rows = []
    for sku in sorted(c_groups.keys() | s_groups.keys()):
        old, new = current.get(sku), incoming.get(sku)
        changes = []
        publication = "review"
        if sku in c_blocked | s_blocked:
            status = "review"
        elif new is None:
            status = "missing_from_price"
        else:
            publication = "available" if new.stock > 0 else "unavailable"
            if old is None:
                status = "new"
            else:
                if old.price != new.price:
                    changes.append("price")
                if old.stock != new.stock:
                    changes.append("stock")
                if (old.stock > 0) != (new.stock > 0):
                    changes.append("availability")
                status = "changed" if changes else "unchanged"
        # A blocked SKU has no proposed new values, even if one row was valid.
        proposed = new if status in {"new", "changed", "unchanged"} else None
        rows.append({
            "sku": sku, "name": proposed.name if proposed else "", "status": status,
            "changes": changes,
            "old_unit_price": money(old.price) if old else None,
            "new_unit_price": money(proposed.price) if proposed else None,
            "old_stock_units": old.stock if old else None,
            "new_stock_units": proposed.stock if proposed else None,
            "publication_status": publication, "can_publish": publication == "available",
            "catalog_lines": [r.line for r in c_groups.get(sku, [])],
            "supplier_lines": [r.line for r in s_groups.get(sku, [])],
        })
    counts = Counter(row["status"] for row in rows)
    duplicates = c_dupes + s_dupes
    return {
        "inputs": {"catalog": str(catalog), "supplier": str(supplier), "encoding": encoding},
        "summary": {
            "catalog_rows": c_count, "supplier_rows": s_count, "unique_skus": len(rows),
            **{status: counts[status] for status in
               ("new", "changed", "unchanged", "review", "missing_from_price")},
            "issues": len(c_issues + s_issues),
            "duplicates_ignored": sum(len(d["duplicate_lines"]) for d in duplicates),
        },
        "items": rows, "issues": c_issues + s_issues, "duplicates": duplicates,
    }


def write_csv(path: Path, fieldnames: list[str], rows: list[dict]):
    # UTF-8 BOM helps Excel display Cyrillic correctly.
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, delimiter=";")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: json.dumps(value, ensure_ascii=False)
                             if isinstance(value, (list, bool)) else value
                             for key, value in row.items()})


def write_outputs(report: dict, directory: Path):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    fields = ["sku", "name", "status", "changes", "old_unit_price", "new_unit_price",
              "old_stock_units", "new_stock_units", "publication_status", "can_publish",
              "catalog_lines", "supplier_lines"]
    write_csv(directory / "comparison.csv", fields, report["items"])
    write_csv(directory / "issues.csv", ["source", "sku", "lines", "code", "message", "raw_rows"], report["issues"])
    write_csv(directory / "duplicates.csv", ["source", "sku", "kept_line", "duplicate_lines"], report["duplicates"])


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Сравнение каталога и прайса поставщика")
    parser.add_argument("--catalog", type=Path, required=True, help="CSV: артикул;цена штуки;остаток штук")
    parser.add_argument("--supplier", type=Path, required=True, help="CSV: артикул;название;цена упаковки;штук;упаковок")
    parser.add_argument("--out", type=Path, default=Path("results"), help="Папка результатов (по умолчанию results)")
    parser.add_argument("--encoding", default="utf-8-sig", help="Кодировка обоих входных CSV (например cp1251)")
    args = parser.parse_args(argv)
    try:
        validate_output_directory(args.out, (args.catalog, args.supplier))
    except ValueError as error:
        parser.error(str(error))
    try:
        report = compare(args.catalog, args.supplier, args.encoding)
        write_outputs(report, args.out)
    except (OSError, UnicodeError, LookupError, csv.Error) as error:
        print(f"Ошибка чтения/записи CSV: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    print(f"Результаты: {args.out}")
    # Review rows are a completed comparison, not a program failure.
    return 0


if __name__ == "__main__":
    sys.exit(main())
