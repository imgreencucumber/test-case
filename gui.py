"""Desktop interface; uses the same comparison and export functions as the CLI."""

import json
import queue
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from compare import OUTPUT_NAMES, compare, validate_output_directory, write_outputs


BASE = Path(__file__).resolve().parent
STATUSES = {"all": "Все позиции", "new": "Новые", "changed": "Изменённые",
            "unchanged": "Без изменений", "review": "На проверку",
            "missing_from_price": "Нет в прайсе"}
PUBLICATION = {"available": "Доступен", "unavailable": "Недоступен", "review": "Проверка"}
CHANGES = {"price": "цена", "stock": "остаток", "availability": "наличие"}
SOURCES = {"catalog": "Каталог", "supplier": "Прайс"}


def display(value):
    return "—" if value is None or value == "" else str(value)


class ComparisonApp:
    def __init__(self, root):
        self.root, self.report = root, None
        self.input_paths = ()
        self.busy = False
        self.results = queue.Queue()
        root.title("ПБМ · Сравнение каталога и прайса")
        root.geometry("1180x800")
        root.minsize(920, 680)
        root.configure(background="#f2f5fa")
        style = ttk.Style(root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("TLabel", font=("Segoe UI", 11))
        style.configure("TButton", font=("Segoe UI", 11), padding=(12, 6))
        style.configure("Treeview", font=("Segoe UI", 10), rowheight=32)
        style.configure("Treeview.Heading", font=("Segoe UI", 10, "bold"))
        style.configure("Title.TLabel", font=("Segoe UI", 22, "bold"))
        frame = ttk.Frame(root, padding=22)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Каталог и прайс", style="Title.TLabel").pack(anchor="w")
        ttk.Label(frame, text="Выберите два CSV. Цены и остатки будут приведены к штукам.").pack(anchor="w", pady=(4, 16))
        self.paths = {key: tk.StringVar() for key in SOURCES}
        self.input_buttons = []
        for key, title in SOURCES.items():
            row = ttk.Frame(frame)
            row.pack(fill="x", pady=4)
            ttk.Label(row, text=title, width=9).pack(side="left")
            ttk.Entry(row, textvariable=self.paths[key], state="readonly").pack(side="left", fill="x", expand=True, padx=8)
            button = ttk.Button(row, text="Выбрать CSV", command=lambda k=key: self.choose_file(k))
            button.pack(side="left")
            self.input_buttons.append(button)
            self.paths[key].trace_add("write", self.invalidate)
        actions = ttk.Frame(frame)
        actions.pack(fill="x", pady=(12, 10))
        ttk.Label(actions, text="Кодировка:").pack(side="left")
        self.encoding = tk.StringVar(value="UTF-8")
        self.encoding_box = ttk.Combobox(actions, textvariable=self.encoding,
                                         values=("UTF-8", "Windows-1251"), state="readonly", width=16)
        self.encoding_box.pack(side="left", padx=8)
        self.encoding.trace_add("write", self.invalidate)
        self.demo_button = ttk.Button(actions, text="Открыть пример", command=self.load_demo)
        self.demo_button.pack(side="left", padx=4)
        self.compare_button = ttk.Button(actions, text="Сравнить", command=self.start_compare)
        self.compare_button.pack(side="left", padx=4)
        self.save_button = ttk.Button(actions, text="Сохранить результаты", command=self.save, state="disabled")
        self.save_button.pack(side="right")
        self.notice = tk.StringVar(value="CSV без заголовков, разделитель ;. Файлы обрабатываются на этом компьютере.")
        ttk.Label(frame, textvariable=self.notice, wraplength=1080).pack(anchor="w", pady=(0, 10))
        self.summary = tk.StringVar(value="Результат появится после сравнения")
        ttk.Label(frame, textvariable=self.summary, font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=(0, 12))
        self.tabs = ttk.Notebook(frame)
        self.tabs.pack(fill="both", expand=True)
        positions, errors, duplicates = (ttk.Frame(self.tabs, padding=10) for _ in range(3))
        self.tabs.add(positions, text="Позиции")
        self.tabs.add(errors, text="Ошибки и конфликты")
        self.tabs.add(duplicates, text="Одинаковые дубли")
        filters = ttk.Frame(positions)
        filters.pack(fill="x", pady=(0, 10))
        self.filter = tk.StringVar(value=STATUSES["all"])
        box = ttk.Combobox(filters, textvariable=self.filter, values=list(STATUSES.values()), state="readonly", width=21)
        box.pack(side="left")
        self.filter.trace_add("write", lambda *_: self.render_items())
        ttk.Label(filters, text="Поиск:").pack(side="left", padx=(14, 6))
        self.search = tk.StringVar()
        ttk.Entry(filters, textvariable=self.search).pack(side="left", fill="x", expand=True)
        self.search.trace_add("write", lambda *_: self.render_items())
        self.items_tree = self.make_tree(positions, [
            ("sku", "Артикул", 105), ("status", "Статус", 130), ("old_price", "Цена до, ₽", 85),
            ("new_price", "Цена после, ₽", 95), ("old_stock", "Шт. до", 65),
            ("new_stock", "Шт. после", 75), ("publication", "Публикация", 100),
            ("lines", "Строки: каталог / прайс", 160)])
        self.items_tree.bind("<<TreeviewSelect>>", self.show_item)
        self.error_tree = self.make_tree(errors, [("sku", "Артикул", 100), ("source", "Файл", 85),
                                                  ("lines", "Строки", 75), ("message", "Причина проверки", 680)])
        self.error_tree.bind("<<TreeviewSelect>>", self.show_issue)
        self.duplicate_tree = self.make_tree(duplicates, [("sku", "Артикул", 120), ("source", "Файл", 100),
                                                          ("kept", "Учтённая строка", 180), ("ignored", "Повторные строки", 300)])
        ttk.Label(frame, text="Подробности выбранной строки").pack(anchor="w", pady=(10, 4))
        self.details = tk.Text(frame, height=5, font=("Segoe UI", 10), wrap="word", relief="solid", borderwidth=1)
        self.details.pack(fill="x")
        self.set_details("Выберите позицию или ошибку, чтобы увидеть подробности.")

    @staticmethod
    def make_tree(parent, columns):
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True)
        tree = ttk.Treeview(frame, columns=[c[0] for c in columns], show="headings", selectmode="browse")
        for key, title, width in columns:
            tree.heading(key, text=title)
            tree.column(key, width=width, minwidth=60)
        vertical = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        horizontal = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        tree.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        tree.tag_configure("review", background="#fff1dc")
        tree.tag_configure("new", background="#e8f5ef")
        return tree

    def set_details(self, text):
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        self.details.insert("1.0", text)
        self.details.configure(state="disabled")

    def invalidate(self, *_):
        self.report = None
        if hasattr(self, "save_button"):
            self.save_button.configure(state="disabled")
            self.summary.set("Входные данные изменены. Нажмите «Сравнить».")
            for tree in (self.items_tree, self.error_tree, self.duplicate_tree):
                tree.delete(*tree.get_children())
            self.set_details("Выберите позицию или ошибку, чтобы увидеть подробности.")

    def choose_file(self, key):
        path = filedialog.askopenfilename(parent=self.root, title=f"{SOURCES[key]}: выбрать CSV",
                                          filetypes=[("CSV", "*.csv"), ("Все файлы", "*.*")])
        if path:
            self.paths[key].set(path)

    def load_demo(self):
        self.encoding.set("UTF-8")
        self.paths["catalog"].set(str(BASE / "data/catalog.csv"))
        self.paths["supplier"].set(str(BASE / "data/supplier.csv"))
        self.start_compare()

    def start_compare(self):
        if self.busy:
            return
        if not all(value.get() for value in self.paths.values()):
            messagebox.showwarning("Выберите файлы", "Нужны каталог и прайс поставщика.", parent=self.root)
            return
        self.invalidate()
        self.busy = True
        self.input_paths = tuple(Path(self.paths[key].get()) for key in SOURCES)
        encoding = "utf-8-sig" if self.encoding.get() == "UTF-8" else "cp1251"
        for button in self.input_buttons + [self.compare_button, self.demo_button]:
            button.configure(state="disabled")
        self.encoding_box.configure(state="disabled")
        self.notice.set("Сравниваем файлы…")

        def work():
            try:
                self.results.put((compare(*self.input_paths, encoding), None))
            except Exception as error:
                self.results.put((None, str(error)))
        threading.Thread(target=work, daemon=True).start()
        self.root.after(50, self.poll_result)

    def poll_result(self):
        try:
            report, error = self.results.get_nowait()
        except queue.Empty:
            self.root.after(50, self.poll_result)
            return
        self.busy = False
        for button in self.input_buttons + [self.compare_button, self.demo_button]:
            button.configure(state="normal")
        self.encoding_box.configure(state="readonly")
        if error:
            self.notice.set("Не удалось прочитать данные. Проверьте формат CSV и кодировку.")
            messagebox.showerror("Ошибка сравнения", error, parent=self.root)
            return
        self.report = report
        counts = report["summary"]
        self.summary.set("   ·   ".join(f"{STATUSES[key]}: {counts[key]}" for key in list(STATUSES)[1:]))
        self.notice.set(f"Готово. Всего артикулов: {counts['unique_skus']}. Одинаковых дублей исключено: {counts['duplicates_ignored']}.")
        self.save_button.configure(state="normal")
        self.render_items()
        for index, issue in enumerate(report["issues"]):
            self.error_tree.insert("", "end", iid=str(index), values=(issue["sku"] or "—", SOURCES[issue["source"]],
                                   ", ".join(map(str, issue["lines"])), issue["message"]))
        for duplicate in report["duplicates"]:
            self.duplicate_tree.insert("", "end", values=(duplicate["sku"], SOURCES[duplicate["source"]],
                                       duplicate["kept_line"], ", ".join(map(str, duplicate["duplicate_lines"]))))

    def render_items(self):
        self.items_tree.delete(*self.items_tree.get_children())
        if not self.report:
            return
        status = next(key for key, value in STATUSES.items() if value == self.filter.get())
        query = self.search.get().strip().casefold()
        for index, item in enumerate(self.report["items"]):
            if status != "all" and item["status"] != status:
                continue
            if query not in (item["sku"] + " " + item["name"]).casefold():
                continue
            lines = " / ".join(", ".join(map(str, item[key])) or "—" for key in ("catalog_lines", "supplier_lines"))
            self.items_tree.insert("", "end", iid=str(index), tags=(item["status"],), values=(
                item["sku"], STATUSES[item["status"]], display(item["old_unit_price"]), display(item["new_unit_price"]),
                display(item["old_stock_units"]), display(item["new_stock_units"]), PUBLICATION[item["publication_status"]], lines))

    def show_item(self, _=None):
        selected = self.items_tree.selection()
        if selected and self.report:
            item = self.report["items"][int(selected[0])]
            issues = [i["message"] for i in self.report["issues"] if i["sku"] == item["sku"]]
            text = f"{item['sku']} · {display(item['name'])}\nИзменения: {', '.join(CHANGES[c] for c in item['changes']) or 'нет сравниваемых изменений'}."
            if issues:
                text += "\n" + "\n".join(issues)
            self.set_details(text)

    def show_issue(self, _=None):
        selected = self.error_tree.selection()
        if selected and self.report:
            issue = self.report["issues"][int(selected[0])]
            self.set_details(issue["message"] + "\nИсходные поля строк:\n" + json.dumps(issue["raw_rows"], ensure_ascii=False))

    def save_to(self, directory):
        validate_output_directory(directory, self.input_paths)
        write_outputs(self.report, directory)

    def save(self):
        if not self.report:
            return
        selected = filedialog.askdirectory(parent=self.root, title="Папка для четырёх файлов результата")
        if not selected:
            return
        directory = Path(selected)
        existing = [name for name in OUTPUT_NAMES if (directory / name).exists()]
        if existing and not messagebox.askyesno("Перезаписать результаты?", "В папке уже есть:\n" + "\n".join(existing), parent=self.root):
            return
        try:
            self.save_to(directory)
        except (OSError, ValueError) as error:
            messagebox.showerror("Не удалось сохранить", str(error), parent=self.root)
            return
        self.notice.set(f"Сохранены четыре файла: {directory}")


def main():
    root = tk.Tk()
    ComparisonApp(root)
    root.mainloop()


def self_test(directory):
    """Exercise the packaged Tk widgets, bundled data and exports without dialogs."""
    root = tk.Tk()
    root.withdraw()
    try:
        app = ComparisonApp(root)
        app.load_demo()
        deadline = time.monotonic() + 15
        while app.busy and time.monotonic() < deadline:
            root.update()
            time.sleep(0.01)
        if app.busy or app.report is None:
            raise RuntimeError("Packaged demo did not complete")
        if app.report["summary"]["unique_skus"] != 8 or len(app.items_tree.get_children()) != 8:
            raise RuntimeError("Packaged demo returned an unexpected result")
        app.filter.set(STATUSES["review"])
        if len(app.items_tree.get_children()) != 3:
            raise RuntimeError("Review filter failed")
        app.search.set("PBM-310")
        if len(app.items_tree.get_children()) != 1:
            raise RuntimeError("Search failed")
        app.save_to(directory)
        return {"ok": True, "frozen": bool(getattr(sys, "frozen", False)),
                "summary": app.report["summary"], "review_filter": 3, "search_results": 1,
                "exported_files": list(OUTPUT_NAMES)}
    finally:
        root.destroy()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--self-test":
        target = Path(sys.argv[2])
        target.mkdir(parents=True, exist_ok=True)
        try:
            result = self_test(target)
        except Exception as error:
            (target / "self-test.json").write_text(json.dumps({"ok": False, "error": str(error)}), encoding="utf-8")
            sys.exit(1)
        (target / "self-test.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    else:
        main()
