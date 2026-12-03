"use strict";
const $ = id => document.getElementById(id);
const statuses = {new: "Новая", changed: "Изменена", unchanged: "Без изменений", review: "На проверку", missing_from_price: "Нет в прайсе"};
const availability = {available: "Доступен", unavailable: "Недоступен", review: "Проверка"};
const changes = {price: "цена", stock: "остаток", availability: "наличие"};
const sources = {catalog: "Каталог", supplier: "Прайс"};
let inputs = {}, report = null, files = {}, currentTab = "items", worker = null, busy = false;

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}
function notice(text, type = "") { $("notice").textContent = text; $("notice").className = "notice " + type; }
function invalidate() { report = null; files = {}; $("results").hidden = true; notice("Данные изменены. Нажмите «Сравнить файлы»."); }
function setBusy(value) {
  busy = value;
  for (const id of ["catalog", "supplier", "encoding", "demo", "compare"]) $(id).disabled = value;
  $("compare").textContent = value ? "Сравниваем…" : "Сравнить файлы";
}
for (const key of ["catalog", "supplier"]) {
  $(key).addEventListener("change", () => {
    inputs[key] = $(key).files[0] || null;
    $(key + "-name").textContent = inputs[key]?.name || "Файл ещё не выбран";
    invalidate();
  });
}
$("encoding").addEventListener("change", invalidate);
$("demo").addEventListener("click", async () => {
  setBusy(true);
  try {
    const responses = await Promise.all(["catalog", "supplier"].map(key => fetch("data/" + key + ".csv")));
    if (responses.some(response => !response.ok)) throw new Error("Не удалось открыть файлы примера.");
    const buffers = await Promise.all(responses.map(response => response.arrayBuffer()));
    for (const [index, key] of ["catalog", "supplier"].entries()) {
      inputs[key] = new File([buffers[index]], key + ".csv", {type: "text/csv"});
      const selectedFiles = new DataTransfer();
      selectedFiles.items.add(inputs[key]);
      $(key).files = selectedFiles.files;
      $(key + "-name").textContent = inputs[key].name + " · пример задания";
    }
    $("encoding").value = "utf-8-sig";
    invalidate();
    setBusy(false);
    await compareFiles();
  } catch (error) { setBusy(false); notice(error.message, "error"); }
});
$("compare").addEventListener("click", compareFiles);

async function compareFiles() {
  if (busy) return;
  if (!inputs.catalog || !inputs.supplier) { notice("Выберите оба файла: каталог и прайс поставщика.", "error"); return; }
  invalidate();
  setBusy(true);
  notice("Подготавливаем сравнение…", "busy");
  try {
    if (!worker) {
      worker = new Worker("worker.js", {type: "module"});
      worker.onmessage = ({data}) => {
        if (data.type === "progress") notice(data.message, "busy");
        if (data.type === "result") {
          report = data.report; files = data.files;
          setBusy(false); renderReport();
          notice("Сравнение завершено. Спорные позиции требуют проверки, одинаковые дубли учтены один раз.");
        }
        if (data.type === "error") {
          setBusy(false);
          notice(data.message, "error");
        }
      };
      worker.onerror = event => {
        event.preventDefault();
        worker.terminate(); worker = null; setBusy(false);
        notice("Не удалось запустить обработку. Проверьте соединение и обновите страницу, затем попробуйте ещё раз.", "error");
      };
    }
    const [catalog, supplier] = await Promise.all([inputs.catalog.arrayBuffer(), inputs.supplier.arrayBuffer()]);
    worker.postMessage({catalog, supplier, catalogName: inputs.catalog.name, supplierName: inputs.supplier.name,
                        encoding: $("encoding").value}, [catalog, supplier]);
  } catch (error) { setBusy(false); notice(error.message, "error"); }
}

function badge(text, kind) { return node("span", text, "badge " + kind); }
function renderReport() {
  $("results").hidden = false;
  $("summary").replaceChildren();
  for (const [key, title] of [["new", "Новые"], ["changed", "Изменённые"], ["unchanged", "Без изменений"], ["review", "На проверку"], ["missing_from_price", "Нет в прайсе"]]) {
    const card = node("div", undefined, "summary-card " + key);
    card.append(node("span", title), node("strong", String(report.summary[key])));
    $("summary").append(card);
  }
  $("totals").textContent = `Артикулов: ${report.summary.unique_skus} · Исключено дублей: ${report.summary.duplicates_ignored}`;
  $("search").value = ""; $("status").value = "all";
  selectTab("items");
}
function selectTab(tab) {
  currentTab = tab;
  for (const button of document.querySelectorAll("[data-tab]")) button.setAttribute("aria-selected", String(button.dataset.tab === tab));
  $("report-panel").setAttribute("aria-labelledby", "tab-" + tab);
  $("status").hidden = tab !== "items";
  renderTable();
}
for (const button of document.querySelectorAll("[data-tab]")) {
  button.addEventListener("click", () => selectTab(button.dataset.tab));
  button.addEventListener("keydown", event => {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const buttons = [...document.querySelectorAll("[data-tab]")];
    const index = event.key === "Home" ? 0 : event.key === "End" ? buttons.length - 1 :
      (buttons.indexOf(button) + (event.key === "ArrowRight" ? 1 : -1) + buttons.length) % buttons.length;
    buttons[index].focus(); selectTab(buttons[index].dataset.tab);
  });
}
$("search").addEventListener("input", renderTable);
$("status").addEventListener("change", renderTable);

function renderTable() {
  if (!report) return;
  const head = $("table").querySelector("thead"), body = $("table").querySelector("tbody");
  head.replaceChildren(); body.replaceChildren();
  const headers = currentTab === "items" ? ["Артикул / название", "Статус", "Цена до, ₽", "Цена после, ₽", "Шт. до", "Шт. после", "Публикация", "Строки: каталог / прайс"] :
    currentTab === "issues" ? ["Артикул", "Файл", "Строки", "Причина проверки"] : ["Артикул", "Файл", "Учтённая строка", "Повторные строки"];
  const heading = node("tr");
  for (const text of headers) { const th = node("th", text); th.scope = "col"; heading.append(th); }
  head.append(heading);
  const query = $("search").value.trim().toLocaleLowerCase("ru");
  const filtered = report[currentTab].filter(item => {
    const match = `${item.sku} ${item.name || ""} ${item.message || ""}`.toLocaleLowerCase("ru").includes(query);
    return match && (currentTab !== "items" || $("status").value === "all" || item.status === $("status").value);
  });
  for (const item of filtered) {
    const row = node("tr");
    function cell(value, className) { const td = node("td", undefined, className); td.append(value instanceof Node ? value : node("span", value == null || value === "" ? "—" : String(value))); row.append(td); return td; }
    if (currentTab === "items") {
      const sku = cell(item.sku);
      if (item.name) sku.append(node("span", item.name, "name"));
      const status = cell(badge(statuses[item.status], item.status));
      if (item.changes.length) status.append(node("span", item.changes.map(key => changes[key]).join(", "), "changes"));
      for (const key of ["old_unit_price", "new_unit_price", "old_stock_units", "new_stock_units"]) cell(item[key], "numeric");
      cell(badge(availability[item.publication_status], item.publication_status));
      cell([item.catalog_lines.join(", ") || "—", item.supplier_lines.join(", ") || "—"].join(" / "), "numeric");
    } else if (currentTab === "issues") {
      cell(item.sku); cell(sources[item.source]); cell(item.lines.join(", "));
      const reason = cell(item.message), details = node("details");
      details.append(node("summary", "Исходные поля строк"), node("pre", JSON.stringify(item.raw_rows, null, 2)));
      reason.append(details);
    } else {
      cell(item.sku); cell(sources[item.source]); cell(item.kept_line); cell(item.duplicate_lines.join(", "));
    }
    body.append(row);
  }
  $("empty").hidden = filtered.length !== 0;
  $("shown").textContent = `Показано: ${filtered.length} из ${report[currentTab].length}`;
}
$("download").addEventListener("click", () => {
  const name = $("download-type").value;
  if (!files[name]) return;
  const blob = new Blob([files[name]], {type: name.endsWith("json") ? "application/json" : "text/csv;charset=utf-8"});
  const url = URL.createObjectURL(blob), anchor = node("a");
  anchor.href = url; anchor.download = name; document.body.append(anchor); anchor.click(); anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
