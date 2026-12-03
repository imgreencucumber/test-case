import { compareText, exportFiles, InputError } from "./engine.mjs";

self.onmessage = ({data}) => {
  try {
    postMessage({type: "progress", message: "Сравниваем файлы…"});
    const encoding = data.encoding === "cp1251" ? "windows-1251" : "utf-8";
    const decoder = new TextDecoder(encoding, {fatal: true});
    let catalog, supplier;
    try { catalog = decoder.decode(data.catalog); supplier = decoder.decode(data.supplier); }
    catch { throw new InputError("Кодировка не подходит для выбранных файлов. Попробуйте UTF-8 или Windows-1251."); }
    const report = compareText(catalog, supplier, {catalog: data.catalogName, supplier: data.supplierName, encoding: data.encoding});
    postMessage({type: "result", report, files: exportFiles(report)});
  } catch (error) {
    if (!(error instanceof InputError)) console.error(error);
    postMessage({type: "error", message: error instanceof InputError ? error.message : "Не удалось обработать файлы. Проверьте формат CSV и попробуйте ещё раз."});
  }
};
