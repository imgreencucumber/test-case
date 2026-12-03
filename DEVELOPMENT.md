# Разработка и проверки

Python 3.10+ без внешних зависимостей. Для тестов JavaScript нужен Node.js 20+.

```bash
python -m unittest discover -s tests -v
node --test tests/web_engine.test.mjs
```

Проверено: 22 теста Python/Tkinter и 10 тестов JavaScript. Один из Python-тестов
сопоставляет обе реализации на 26 наборах CSV: отчёты должны совпасть по данным,
а три CSV-выгрузки — побайтно. Без Node.js этот тест пропускается с пояснением.
GUI-тесты требуют работающего Tcl/Tk и графического окружения.

## Окно и exe

```bash
python gui.py
python -m pip install -r requirements-build.txt
python build_exe.py
```

Собирать exe нужно на Windows с Tcl/Tk. PyInstaller закреплён в
`requirements-build.txt`. Сборка включает Python, Tcl/Tk и CSV примера.
Файл появляется в `dist/` и копируется в `downloads/` вместе с SHA-256.

Проверка именно собранного exe:

```powershell
.\downloads\PBM-Compare.exe --self-test qa\exe-smoke
```

В `qa/exe-smoke/self-test.json` должны быть `ok: true` и `frozen: true`.
Проверяются встроенный пример, таблица, фильтр, поиск и экспорт.

## Страница

```bash
python build_web.py
python -m http.server 8765 --directory docs
```

Откройте [localhost:8765](http://localhost:8765/). `build_web.py` обновляет CSV
примера. Страница на JavaScript не требует сборщика или установки пакетов.

Tkinter и CLI используют `compare.py`. Браузер использует `docs/engine.mjs`:
десятичные значения и округление вычисляются через `BigInt`, без потери точности
при переводе цен в `Number`. CSV обрабатываются в фоновом Web Worker.
При изменении правил обновляйте обе реализации и запускайте тесты сопоставления.

В браузере проверены пример, новые CSV Windows-1251, фильтры, дубли, исходные
строки ошибок, скачивание отчёта и сообщение о неверной кодировке. Выгруженные
данные совпали с Python. Для публикации см. [GITHUB_PAGES.md](GITHUB_PAGES.md).
