import { compareText, exportFiles, jsonStringify } from "../docs/engine.mjs";

let input = "";
for await (const chunk of process.stdin) input += chunk;
const results = JSON.parse(input).map(({catalog, supplier, inputs}) => {
  const report = compareText(catalog, supplier, inputs);
  const files = Object.fromEntries(Object.entries(exportFiles(report)).map(([name, data]) => [name, Buffer.from(data).toString("base64")]));
  return {report, files};
});
process.stdout.write(jsonStringify(results));
