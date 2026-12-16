АВТОМАТИЧЕСКАЯ СБОРКА ОДНОГО EXE ЧЕРЕЗ GITHUB ACTIONS

Что получится: MirageMarketPRO.exe — Windows one-file build с упакованным Tesseract OCR
и языками Russian/English. Python и Tesseract на целевом ПК отдельно не требуются.

1. Создай новый репозиторий на GitHub.
2. Загрузи туда ВСЕ файлы и папку .github из этого архива (сохрани структуру).
3. Открой вкладку Actions репозитория.
4. Выбери "Build MirageMarketPRO.exe" и нажми Run workflow (или дождись завершения push).
5. Открой завершённый запуск workflow и скачай Artifact "MirageMarketPRO-Windows".
6. Внутри будет MirageMarketPRO.exe.

Важно:
- GitHub account и доступ к GitHub Actions необходимы.
- Это сборка без цифровой подписи; Windows SmartScreen может показать предупреждение.
- База данных создаётся рядом с EXE. Помести EXE в папку, где разрешена запись.
- Проверяй EXE антивирусом и скачивай только свой артефакт сборки.
