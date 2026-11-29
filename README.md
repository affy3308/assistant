# Meeting Assistant

Запись встречи на телефоне → транскрибация с разделением спикеров (WhisperX + pyannote на Replicate) → саммари и action items (Kimi API) → отправка отчёта с вашего ящика (SMTP) → задачи в GitHub Issues.

## Структура
- `backend/` — лёгкий FastAPI-сервер («диспетчер»): `/transcribe`, `/summarize`, `/email`, `/tasks/github`
- `app/` — Flutter-приложение (Android; iOS — та же кодовая база)

## Архитектура
Распознавание речи тяжёлое (GPU), поэтому выполняется на Replicate (оплата за минуты обработки, встреча ≈ центы). На вашем сервере крутится только диспетчер — хватает 1 ГБ RAM.

## Запуск backend
1. `cp .env.example .env`, заполнить ключи (см. `.env.example`)
2. Docker: `docker build -t meeting-backend . && docker run -d --env-file .env -p 8010:8010 meeting-backend`
3. Без Docker: `pip install -r requirements.txt && uvicorn main:app --host 0.0.0.0 --port 8010`
4. Проверка: `curl http://localhost:8010/health` → `{"ok":true}`

## Сборка приложения
1. Установить Flutter SDK (flutter.dev)
2. В `app/lib/main.dart` указать `kBackendUrl` — адрес сервера
3. `cd app && flutter pub get`
4. Android: в `android/app/src/main/AndroidManifest.xml` добавить
   `<uses-permission android:name="android.permission.RECORD_AUDIO"/>` и
   `<uses-permission android:name="android.permission.INTERNET"/>`
5. `flutter build apk --release` → APK в `build/app/outputs/`

## Поток работы
Запись (кнопка микрофона) → «Обработать» → транскрипт со спикерами → «Саммари» → «Письмо» (получатели, тема) → готово.
