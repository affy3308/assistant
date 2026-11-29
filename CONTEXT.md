# Контекст проекта (обновляется раз в сутки при изменениях)

> Последнее обновление: 2026-11-29 (v4 — Yandex Cloud подключён и протестирован)
> Назначение: файл для продолжения работы с любой машины. Новому чату сказать: «прочитай CONTEXT.md в репо affy3308/assistant и продолжи».

## Проект
Meeting Assistant — мобильное приложение для проект-менеджера: запись встречи на телефоне → транскрибация с разделением спикеров → саммари/отчёт → отправка письма → задачи. Плюс **голосовые команды** («создай таблицу в Google», «создай задачу», «отправь письмо»).

## Принятые решения
- Приложение: **Flutter** (Android сейчас, iOS потом)
- **Сервисы с оплатой из РФ**: Yandex SpeechKit v3 (распознавание + диаризация), YandexGPT (саммари и разбор команд), GitHub Issues (задачи)
- Почта: **корпоративный Outlook** — SMTP smtp.office365.com:587 (STARTTLS). Если админ запретил SMTP AUTH — переходим на Microsoft Graph API (нужен IT-админ, app registration в Entra ID). Резерв: Яндекс Почта
- Голосовые команды: `/command` — STT sync (SpeechKit v1, ogg) → YandexGPT возвращает JSON-действие → исполнение: create_sheet (Google Sheets API, сервисный аккаунт), create_task (GitHub), send_email
- SaluteSpeech (Сбер) НЕ подходит: с 15.07.2026 не подключает новых клиентов
- Live-режим — следующий этап после MVP

## Инфраструктура
- Сервер: `161.104.30.173` (root, пароль в чате — **сменить!**), чужое приложение на 80/443/8000 — не трогать
- Backend: `/opt/meeting-assistant`, systemd `meeting-assistant`, порт 8010 (ufw открыт)
- На сервере установлен ffmpeg (конвертация m4a→mp3/ogg)
- Код: https://github.com/affy3308/assistant (main)

## Статус
- [x] Backend: /transcribe, /summarize, /email (SSL 465 + STARTTLS 587), /tasks/github, /command
- [x] Flutter: запись встречи + жёлтая кнопка голосовой команды
- [x] Код в GitHub
- [x] **Yandex Cloud ГОТОВО**: YC_API_KEY и YC_FOLDER_ID вписаны в .env на сервере, YandexGPT и SpeechKit протестированы (200 OK, диаризация работает, спикеры приходят в channelTag)
- [x] Фиксы после теста: getRecognition = JSONL с обёрткой "result"; поллинг через operation.api.cloud.yandex.net (done=true); хендлеры sync def (async блокировал event loop)
- [ ] **Ждём от пользователя:**
  1. Outlook: логин/пароль корп. почты (если SMTP AUTH разрешён — проверить у IT); иначе Graph API
  2. Google: console.cloud.google.com → проект → включить Sheets API + Drive API → сервисный аккаунт → JSON-ключ → `GOOGLE_SA_JSON` + `GOOGLE_OWNER_EMAIL`
  3. (опц.) GITHUB_TOKEN
- [ ] Тест на реальной живой речи (не тоне) + тест голосовой команды end-to-end
- [ ] Сборка APK, смена пароля root, пересоздание YC API-ключа (засветился в чате)

## Roadmap
- Live-режим (потоковый ASR чанками)
- Имена спикеров (маппинг тегов → имена)
- Microsoft Graph API для почты при блокировке SMTP AUTH
