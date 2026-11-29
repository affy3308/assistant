# Контекст проекта (обновляется раз в сутки при изменениях)

> Последнее обновление: 2026-11-29 (v7 — Google через OAuth личного аккаунта)
> Назначение: файл для продолжения работы с любой машины. Новому чату сказать: «прочитай CONTEXT.md в репо affy3308/assistant и продолжи».

## Проект
Meeting Assistant — мобильное приложение для проект-менеджера: запись встречи на телефоне → транскрибация с разделением спикеров → саммари/отчёт → отправка письма → задачи. Плюс **голосовые команды** («создай таблицу в Google», «создай задачу», «отправь письмо»).

## Принятые решения
- Приложение: **Flutter** (Android сейчас, iOS потом)
- **Сервисы с оплатой из РФ**: Yandex SpeechKit v3 (распознавание + диаризация), YandexGPT (саммари и разбор команд), GitHub Issues (задачи)
- Почта: **корпоративный Outlook** — SMTP smtp.office365.com:587 (STARTTLS). Если админ запретил SMTP AUTH — переходим на Microsoft Graph API (нужен IT-админ, app registration в Entra ID). Резерв: Яндекс Почта
- Голосовые команды: `/command` — STT sync (SpeechKit v1, ogg) → YandexGPT возвращает JSON-действие → исполнение: create_sheet, create_task (GitHub), send_email
- **Google: только OAuth личного аккаунта!** Сервисные аккаунты НЕ имеют квоты Диска ("Service Accounts do not have storage quota") — создавать файлы нельзя. Создание файлов идёт через **Drive API** (upload + convert в Google-формат), т.к. Docs/Sheets/Slides API в проекте отдают 403. Нужны в .env: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN`. OAuth-клиент типа Desktop, consent screen опубликовать в Production (иначе refresh token живёт 7 дней). Scopes: drive, documents, spreadsheets, presentations
- SaluteSpeech (Сбер) НЕ подходит: с 15.07.2026 не подключает новых клиентов
- Live-режим — следующий этап после MVP

## Инфраструктура
- Сервер: `161.104.30.173` (root, пароль в чате — **сменить!**), чужое приложение на 80/443/8000 — не трогать
- Backend: `/opt/meeting-assistant`, systemd `meeting-assistant`, порт 8010 (ufw открыт)
- На сервере установлен ffmpeg (конвертация m4a→mp3/ogg)
- Код: https://github.com/affy3308/assistant (main)

## Статус
- [x] Backend: /transcribe, /summarize, /email (SSL 465 + STARTTLS 587), /tasks/github, **/command** (голосовые команды), /report, /slides
- [x] Flutter: запись встречи + жёлтая кнопка голосовой команды + кнопка «Документ»
- [x] Код в GitHub
- [x] Код с Google-OAuth задеплоен на сервер (main.py обновлён, сервис перезапущен)
- [ ] **Ждём ключи от пользователя:**
  1. ~~Yandex Cloud~~ — ГОТОВО: YC_API_KEY и YC_FOLDER_ID вписаны, YandexGPT и SpeechKit протестированы (200 OK, диаризация работает)
  2. Outlook: логин/пароль корп. почты (если SMTP AUTH разрешён) — проверить у IT; иначе Graph API
  3. Google: OAuth client ID (Desktop) в console.cloud.google.com → Credentials; consent screen External + Publish. Затем получить refresh token (URL авторизации со scopes) → вписать GOOGLE_CLIENT_ID/SECRET/REFRESH_TOKEN в .env на сервере
  4. (опц.) GITHUB_TOKEN
- [x] Тест транскрибации: контур работает, спикеры приходят в channelTag. Фиксы: getRecognition = JSONL с обёрткой "result"; поллинг через operation.api.cloud.yandex.net (done=true); хендлеры sync def (async блокировал event loop)
- [ ] Тест голосовой команды end-to-end
- [ ] Сборка APK, смена пароля root

## Формат отчёта (требование пользователя)
**Дата и время** / **О чём говорили** (2-4 предложения) / **Договорились** (по пунктам, с ответственными и сроками). Реализовано в SUMMARY_PROMPT, дата приходит с телефона (recorded_at).
Аудио удаляется: с сервера — сразу после распознавания, с телефона — после успешной обработки.
Отчёт как Google Документ (костыль до настройки почты): эндпоинт /report → create_google_doc (Drive API multipart upload с конвертацией в Google Doc). Аналогично /slides и create_sheet — всё через Drive. В приложении кнопка «Документ». Требует OAuth-ключи (см. выше). Код с OAuth задеплоен на сервер, ждёт ключи.
