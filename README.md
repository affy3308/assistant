# Meeting Assistant

Запись встречи на телефоне → транскрибация с разделением спикеров (Yandex SpeechKit v3) → саммари и action items (YandexGPT) → отправка отчёта с вашего ящика (SMTP, Яндекс Почта) → задачи в GitHub Issues.

Все сервисы российские, оплата картой РФ в рублях.

## Структура
- `backend/` — лёгкий FastAPI-сервер («диспетчер»): `/transcribe`, `/summarize`, `/email`, `/tasks/github`
- `app/` — Flutter-приложение (Android; iOS — та же кодовая база)

## Архитектура
Распознавание и саммари — в Yandex Cloud (SpeechKit v3 + YandexGPT), оплата по факту с карты РФ. На сервере крутится только диспетчер — хватает 1 ГБ RAM.

## Запуск backend
1. `cp .env.example .env`, заполнить ключи:
   - сервисный аккаунт в Yandex Cloud с ролями `ai.speechkit.user` и `ai.languageModels.user` → API-ключ (`YC_API_KEY`) и ID каталога (`YC_FOLDER_ID`)
   - Яндекс Почта: пароль приложения (id.yandex.ru/security → Пароли приложений → Почта)
2. На сервере нужен `ffmpeg` (конвертация записи в MP3 для SpeechKit)
3. `pip install -r requirements.txt && uvicorn main:app --host 0.0.0.0 --port 8010`
4. Проверка: `curl http://localhost:8010/health` → `{"ok":true}`

## Сборка приложения
1. Установить Flutter SDK (flutter.dev)
2. В `app/lib/main.dart` проверить `kBackendUrl` — адрес сервера
3. `cd app && flutter pub get`
4. Android: в `android/app/src/main/AndroidManifest.xml` добавить
   `<uses-permission android:name="android.permission.RECORD_AUDIO"/>` и
   `<uses-permission android:name="android.permission.INTERNET"/>`
5. `flutter build apk --release` → APK в `build/app/outputs/`

## Поток работы
Запись (кнопка микрофона) → «Обработать» → транскрипт со спикерами → «Саммари» → «Письмо» (получатели, тема) → готово.
