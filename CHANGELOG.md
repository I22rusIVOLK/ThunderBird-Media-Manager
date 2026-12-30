# История выпусков / Release notes

## 1.0.4

- Кнопка «← Назад» в плане медиатеки возвращает на главный экран простого режима. Последний план сохраняется.
- The Back button returns to the Simple mode welcome screen and keeps the last plan available.

## 1.0.3

- Простой режим открывает приветственный экран при запуске. Кнопка «Открыть последний план» возвращает сохранённый список без повторного обхода папки.
- Simple mode starts on the welcome screen. You can reopen the last saved plan without rescanning the folder.

## 1.0.2

- В простом режиме серии идут по порядку сезонов и серий. В счётчике «Без жанра» каждый сериал учитывается один раз. После импорта можно запросить сканирование пополненных медиатек Jellyfin.
- Simple mode sorts episodes by season and episode number and counts each show once when genres are missing. After import you can request a scan of the Jellyfin libraries that received new links.

## 1.0.1

- Простой режим использует настроенную папку ссылок при добавлении сериала, сезона или видеофайла. Проверьте путь в плане перед созданием ссылок.
- Simple mode uses the configured link folder when adding a show, season or video file. Check the preview before creating links.

## 1.0.0

Copyright (c) 2026 Alexander "ThunderBird" (I22rusIVOLK)  
GNU GPL v3 · GPL-3.0-only

- Первая подготовленная для публикации сборка с раздельными каталогами приложения, ресурсов и руководств. Профиль сохранён. Полную версию распакуйте в новую папку.
- В «О программе» добавлены создатели, переход на сайт Jellyfin, папка настроек и руководство по F1.
- Описание доступно на русском и английском. Интерфейс русский. ThunderBird — продукт вайбкодинга. По мере возможности планируются исправления, новые функции и переводы интерфейса на популярные языки.

First release prepared for distribution. Extract the full build into a fresh folder. The app keeps the existing profile. Includes library health checks, Simple and Pro workflows, optional season alerts, film collections, credits and offline help. This is a vibe-coded project. Updates and translations into widely used languages are planned as time permits. The current UI is in Russian.

## 0.18.0

Добавлены проверка по Jellyfin и журналу, поиск пропусков и дублей, подсказки для проверки распознавания, сведений об оформлении и языке дорожек. Расширена поддержка длинных токенов. Патч рассчитан на 0.17.0.

Read-only library health checks, optional TMDB comparison and improved token handling. The patch targets 0.17.0 only.
