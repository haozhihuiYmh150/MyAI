# MyAI offline office tools

- `python` and `python3` on PATH point to the packaged Python 3.12 runtime. It works offline. Do not install packages or access the network.
- Preinstalled: `openpyxl` (`.xlsx`), `python-docx` (`docx`), `lxml`, and the Python standard library (`csv`, `json`, `sqlite3`, `statistics`, `pathlib`). `pandas` and `numpy` are not included.
- Use `openpyxl.load_workbook(path, read_only=True, data_only=True)` for large Excel files, and close the workbook. Do not print whole sheets into the conversation; compute with a script and print only summaries.
- Keep input files unchanged unless the user explicitly asks to edit them. Write deliverables to the new files the user requests.
- Before replying, reopen generated files and verify key totals or row counts.
