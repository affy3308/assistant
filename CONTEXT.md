# Контекст проекта (обновляется раз в сутки при изменениях)

> Последнее обновление: 2026-11-29 (v2 — переход на российские сервисы)
> Назначение: файл для продолжения работы с любой машины. Новому чату сказать: «прочитай CONTEXT.md в репо affy3308/assistant и продолжи».

## Проект
Meeting Assistant — мобильное приложение для проект-менеджера: запись встречи на телефоне → транскрибация с разделением спикеров → саммари/отчёт (решения, action items) → отправка письма с ящика пользователя → задачи в GitHub Issues.

## Принятые решения
- Приложение: **Flutter** (Android сейчас, iOS потом)
- **Все сервисы — российские, оплата картой РФ** (требование пользователя):
  - Распознавание + спикеры: **Yandex SpeechKit API v3** (recognizeFileAsync + speakerLabeling) — ранее был Replicate/WhisperX, отменён (нужна зарубежная карта + на сервере нет GPU)
  - Саммари: **YandexGPT** (Foundation Models, модель `yandexgpt-lite`, настраивается `YC_LLM_MODEL`) — вместо Kimi API
  - Почта: **Яндекс Почта + пароль приложения** (SMTP smtp.yandex.ru:465)
  - Задачи: **GitHub Issues** (бесплатно)
- SaluteSpeech (Сбер) НЕ подходит: с 15.07.2026 не подключает новых клиентов
- Live-режим (диаризация в реальном времени) — следующий этап после MVP

## Инфраструктура
- Сервер: `161.104.30.173` (root, пароль передан в чате — **сменить после настройки!**)
- На сервере крутится чужое приложение (порты 80/443/8000) — **не трогать**
- Backend развёрнут: `/opt/meeting-assistant` (git clone репо), systemd-сервис `meeting-assistant`, порт **8010** (открыт в ufw)
- Управление: `systemctl restart meeting-assistant`, логи: `journalctl -u meeting-assistant -f`
- Проверка: `curl http://161.104.30.173:8010/health` → `{"ok":true}`
- Код: https://github.com/affy3308/assistant (ветка main)

## Статус
- [x] Backend написан и развёрнут (FastAPI: /transcribe, /summarize, /email, /tasks/github), переписан под Yandex Cloud
- [x] Flutter-приложение написано, `kBackendUrl = http://161.104.30.173:8010`
- [x] Код в GitHub
- [ ] **Ждём от пользователя ключи** → вписать в `/opt/meeting-assistant/backend/.env` и `systemctl restart meeting-assistant`:
  1. Yandex Cloud: платёжный аккаунт (карта РФ) → сервисный аккаунт с ролями `ai.speechkit.user` + `ai.languageModels.user` → `YC_API_KEY` (API-ключ) и `YC_FOLDER_ID` (ID каталога)
  2. Яндекс Почта: адрес + пароль приложения (id.yandex.ru/security → Пароли приложений → Почта)
  3. (опционально) GITHUB_TOKEN для задач
- [ ] Тест транскрибации на реальном аудио (проверить маппинг спикеров через channelTag)
- [ ] Сборка APK (`flutter build apk --release`, в AndroidManifest добавить RECORD_AUDIO и INTERNET)
- [ ] Сменить пароль root на сервере

## Дальнейшие шаги (roadmap)
- Live-режим: потоковый ASR чанками 1–2 мин
- Имена спикеров: маппинг спикер-тегов → имена участников
- Другие трекеры задач (Jira/Trello) при необходимости
