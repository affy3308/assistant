# Контекст проекта (обновляется раз в сутки при изменениях)

> Последнее обновление: 2026-12-09 (v10 — фоновая запись: foreground service с типом microphone, AndroidManifest в репо, flutter_foreground_task ^11.0.3)
> Назначение: файл для продолжения работы с любой машины. Новому чату сказать: «прочитай CONTEXT.md в репо affy3308/assistant и продолжи».

## Проект
Meeting Assistant — мобильное приложение для проект-менеджера: запись встречи на телефоне → транскрибация с разделением спикеров → саммари/отчёт → отправка письма → задачи. Плюс **голосовые команды** («создай таблицу в Google», «создай задачу», «отправь письмо»).

## Принятые решения
- Приложение: **Flutter** (Android сейчас, iOS потом)
- **Сервисы с оплатой из РФ**: Yandex SpeechKit v3 (распознавание + диаризация), YandexGPT (саммари и разбор команд), GitHub Issues (задачи)
- Почта: **корпоративный Outlook** — SMTP smtp.office365.com:587 (STARTTLS). Если админ запретил SMTP AUTH — переходим на Microsoft Graph API (нужен IT-админ, app registration в Entra ID). Резерв: Яндекс Почта
- Голосовые команды: `/command` — STT sync (SpeechKit v1, ogg) → YandexGPT возвращает JSON-действие → исполнение: create_sheet, create_task (GitHub), send_email
- **Google: только OAuth личного аккаунта!** Сервисные аккаунты НЕ имеют квоты Диска ("Service Accounts do not have storage quota") — создавать файлы нельзя. Создание файлов идёт через **Drive API** (upload + convert в Google-формат), т.к. Docs/Sheets/Slides API в проекте отдают 403. Нужны в .env: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN`. OAuth-клиент типа Desktop, consent screen опубликовать в Production (иначе refresh token живёт 7 дней). Scope: drive.file (выдан при авторизации)
- SaluteSpeech (Сбер) НЕ подходит: с 15.07.2026 не подключает новых клиентов
- Live-режим — следующий этап после MVP

## Инфраструктура
- Сервер: `161.104.30.173` (root, пароль в чате — **сменить!**), чужое приложение на 80/443/8000 — не трогать
- Backend: `/opt/meeting-assistant`, systemd `meeting-assistant`, порт 8010 (ufw открыт)
- На сервере установлен ffmpeg (конвертация m4a→mp3/ogg)
- Код: https://github.com/affy3308/assistant (main)

## Статус
- [x] Backend: /transcribe, /summarize, /email (SSL 465 + STARTTLS 587), /tasks/github, **/command** (голосовые команды)
- [x] Flutter: запись встречи + жёлтая кнопка голосовой команды + кликабельная ссылка на документ (url_launcher). Текущая версия приложения: **0.3.1**. **APK собирается в GitHub Actions** (.github/workflows/build-apk.yml → Releases). ВАЖНО: в Settings → Actions → Workflow permissions включить Read and write, иначе релиз не публикуется (403). Репозиторий публичный
- [x] Фоновая запись: добавлен foreground service с типом **microphone** (flutter_foreground_task), чтобы Android не глушил микрофон при свёрнутом приложении/погасшем экране. Манифест теперь лежит в репо (`app/AndroidManifest.xml`) и копируется в CI вместо патча; разрешения: RECORD_AUDIO, INTERNET, ACCESS_NETWORK_STATE, FOREGROUND_SERVICE, FOREGROUND_SERVICE_MICROPHONE, POST_NOTIFICATIONS, WAKE_LOCK
- [x] Совместимость сборки: `flutter_foreground_task` поднят до **^11.0.3** (совместимость с новым Flutter/AGP), в `startService` явно передаётся `serviceTypes: [ForegroundServiceTypes.microphone]`
- [x] Фикс даты саммари: модель писала «не указано» — решается regex-подстановкой даты в /summarize (re.sub на строку «**Дата и время:**»)
- [x] record обновлён до 7.2.0 (5.x ломал сборку APK)
- [x] Код в GitHub
- [ ] **Ждём ключи от пользователя:**
  1. ~~Yandex Cloud~~ — ГОТОВО: YC_API_KEY и YC_FOLDER_ID вписаны, YandexGPT и SpeechKit протестированы (200 OK, диаризация работает)
  2. Outlook: логин/пароль корп. почты (если SMTP AUTH разрешён) — проверить у IT; иначе Graph API
  3. ~~Google~~ — ГОТОВО: OAuth Desktop client создан (проект My First Project), consent screen In production, refresh token в .env. Scope: drive.file. Протестировано: /report создал Google Doc, /slides создал презентацию в Диске пользователя. ВАЖНО: client secret содержит две заглавные I ("EtInIdy"), не перепутать со строчными l
  4. (опц.) GITHUB_TOKEN
- [x] Тест транскрибации: контур работает, спикеры приходят в channelTag. Фиксы: getRecognition = JSONL с обёрткой "result"; поллинг через operation.api.cloud.yandex.net (done=true); хендлеры sync def (async блокировал event loop)
- [ ] Тест голосовой команды end-to-end
- [x] Сборка APK — теперь в GitHub Actions (песочница нестабильна: /tmp стирается, /mnt/agents режет файлы на 200МБ)
- [ ] Смена пароля root

## Формат отчёта (требование пользователя)
**Дата и время** / **О чём говорили** (2-4 предложения) / **Договорились** (по пунктам, с ответственными и сроками). Реализовано в SUMMARY_PROMPT, дата приходит с телефона (recorded_at).
Аудио удаляется: с сервера — сразу после распознавания, с телефона — после успешной обработки.
Отчёт как Google Документ (костыль до настройки почты): эндпоинт /report → create_google_doc (Drive API multipart upload с конвертацией в Google Doc). Аналогично /slides и create_sheet — всё через Drive. В приложении кнопка «Документ». OAuth подключён и работает (v8).

## Roadmap
- Live-режим (потоковый ASR чанками)
- Имена спикеров (маппинг тегов → имена)
- Microsoft Graph API для почты при блокировке SMTP AUTH
