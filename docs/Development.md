# Development / Разработка

Use Python 3.12–3.14 x64 in a virtual environment. From the project root on Windows run

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -v
.\.venv\Scripts\python.exe app.py
```

The root entry point gives src priority for imports. Keep the tests directory and its __init__.py when running discovery. The desktop target is Windows. Offscreen tests on Linux exercise mocked services and temporary directories. Validate Windows Credential Manager, real NTFS links and the installed server separately on Windows with a disposable library.

## Структура

- app.py запускает src/app.py. Прежняя точка входа нужна для загрузчика и автозапуска.
- src содержит прикладную логику. assets содержит значки, оформление и фон.
- tests содержит тесты. Не запускайте их в профиле с личной медиатекой.
- tools содержит исходник оконного загрузчика, оформление руководства и упаковщик.
- docs/Guide.md и docs/AI.md — действующие руководства. History.txt содержит исторические заметки предыдущих версий. Они не заменяют актуальные инструкции.
- runtime и ThunderBird.exe относятся к переносимой сборке. Git не содержит исполняемую среду, секреты и пользовательские базы.

## Упаковка

В Guide.md хранится страница GitHub. Для автономной справки соберите разделы начиная с «С чего начать» в каталоге docs с помощью Pandoc. При изменениях обновите также Guide.pdf и проверьте ссылку из HTML.

```text
python ../tools/guide.py
```

Из корня проекта соберите загрузчик при помощи Zig 0.13.0 или используйте неизменённый загрузчик из полной сборки.

```text
zig cc -target x86_64-windows-gnu -O2 -s -Wl,--subsystem,windows -municode tools/launcher.c tools/icon.rc -o ThunderBird.exe
```

Для переносимого ZIP положите проверенную папку runtime из полной сборки 1.0 в корень проекта рядом с загрузчиком и выполните `python tools/package.py`. Встроенная среда CPython 3.14.3 x64 использует python314._pth с путями python314.zip, точкой и двумя точками на отдельных строках. В составе поставки должны присутствовать Qt 6.10.2, PySide6 Essentials, Shiboken, плагин qwindows и лицензии. Упаковщик не скачивает зависимости. Для запуска из исходников готовая сборка не требуется.

Перед тегом проверьте версии в src/app.py, catalog.py, diagnostics.py, collection_data.py, tools/package.py и документации. Проверьте запуск из чистого каталога, резервную копию и тестовый откат на отдельном томе NTFS. Снимки в руководстве получены на вымышленных данных.
