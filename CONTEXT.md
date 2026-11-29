# Контекст проекта (обновляется раз в сутки при изменениях)

> Последнее обновление: 2026-11-29
> Назначение: файл для продолжения работы с любой машины. Новому чату сказать: «прочитай CONTEXT.md в репо affy3308/assistant и продолжи».

## Проект
Meeting Assistant — мобильное приложение для проект-менеджера: запись встречи на телефоне → транскрибация с разделением спикеров → саммари/отчёт (решения, action items) → отправка письма с ящика пользователя → задачи в GitHub Issues.

## Принятые решения
- Приложение: **Flutter** (Android сейчас, iOS потом)
- Распознавание: **WhisperX + pyannote через Replicate** (self-hosted отменён — на сервере нет GPU, всего 1 CPU / 1 ГБ RAM / 10 ГБ диск)
- Саммари: **Kimi API** (модель `kimi-k2-0905-preview`, настраивается через `KIMI_MODEL`)
- Почта: **SMTP с паролем приложения** (Gmail/Яндекс)
- Задачи: **GitHub Issues**
- Live-режим (диаризация в реальном времени) — следующий этап после MVP, пока обработка после записи (~1–3 мин на час встречи)

## Инфраструктура
- Сервер: `161.104.30.173` (root, пароль передан в чате — **сменить после настройки!**)
- На сервере крутится чужое приложение (порты 80/443/8000) — **не трогать**
- Backend развёрнут: `/opt/meeting-assistant` (git clone репо), systemd-сервис `meeting-assistant`, порт **8010** (открыт в ufw)
- Управление: `systemctl restart meeting-assistant`, логи: `journalctl -u meeting-assistant -f`
- Проверка: `curl http://161.104.30.173:8010/health` → `{"ok":true}` (работает)
- Код: https://github.com/affy3308/assistant (ветка main)

## Статус
- [x] Backend написан и развёрнут (FastAPI: /transcribe, /summarize, /email, /tasks/github)
- [x] Flutter-приложение написано (запись → обработка → саммари → письмо), `kBackendUrl = http://161.104.30.173:8010`
- [x] Код в GitHub
- [ ] **Ждём от пользователя 4 ключа** → вписать в `/opt/meeting-assistant/backend/.env` и `systemctl restart meeting-assistant`:
  1. `REPLICATE_API_TOKEN` (replicate.com → Account → API tokens; пополнить $5)
  2. `HF_TOKEN` (huggingface.co/settings/tokens) + нажать Accept на странице `pyannote/speaker-diarization-3.1`
  3. `KIMI_API_KEY` (platform.moonshot.ai)
  4. SMTP: адрес ящика + пароль приложения
- [ ] Тест транскрибации на реальном аудио
- [ ] Сборка APK (`flutter build apk --release`, в AndroidManifest добавить RECORD_AUDIO и INTERNET)
- [ ] Сменить пароль root на сервере

## Дальнейшие шаги (roadmap)
- Live-режим: потоковый ASR чанками 1–2 мин
- Имена спикеров: маппинг SPEAKER_XX → имена участников
- Другие трекеры задач (Jira/Trello) при необходимости
