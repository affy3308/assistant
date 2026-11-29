import base64
import os
import smtplib
import subprocess
import tempfile
import time
from email.header import Header
from email.mime.text import MIMEText

import requests
from fastapi import FastAPI, File, HTTPException, UploadFile
from pydantic import BaseModel

app = FastAPI(title="Meeting Assistant")

# Yandex Cloud: один аккаунт, оплата картой РФ.
# Нужен сервисный аккаунт с ролями ai.speechkit.user + ai.languageModels.user
YC_API_KEY = os.getenv("YC_API_KEY")
YC_FOLDER_ID = os.getenv("YC_FOLDER_ID")
STT_URL = "https://stt.api.cloud.yandex.net/stt/v3"
LLM_URL = "https://llm.api.cloud.yandex.net/foundationModels/v1/completion"
LLM_MODEL = os.getenv("YC_LLM_MODEL", "yandexgpt-lite")  # или yandexgpt
POLL_TIMEOUT_SEC = int(os.getenv("POLL_TIMEOUT_SEC", "1800"))  # 30 мин


def yc_headers():
    return {"Authorization": f"Api-Key {YC_API_KEY}"}


@app.get("/health")
def health():
    return {"ok": True}


def to_mp3(src: str) -> str:
    """Любой вход -> MP3 16kHz mono (форматы v3: WAV/OGG_OPUS/MP3)."""
    dst = src + ".mp3"
    subprocess.run(
        ["ffmpeg", "-y", "-i", src, "-ac", "1", "-ar", "16000", "-b:a", "64k", dst],
        check=True, capture_output=True,
    )
    return dst


@app.post("/transcribe")
def transcribe(file: UploadFile = File(...)):
    with tempfile.NamedTemporaryFile(suffix=".m4a", delete=False) as tmp:
        tmp.write(file.file.read())
        path = tmp.name
    try:
        mp3 = to_mp3(path)
        with open(mp3, "rb") as f:
            content = base64.b64encode(f.read()).decode()
    finally:
        os.unlink(path)

    body = {
        "content": content,
        "recognitionModel": {
            "model": "general",
            "audioFormat": {"containerAudio": {"containerAudioType": "MP3"}},
            "textNormalization": {"textNormalization": "TEXT_NORMALIZATION_ENABLED"},
            "languageRestriction": {
                "restrictionType": "WHITELIST",
                "languageCode": ["ru-RU", "en-US"],
            },
        },
        "speakerLabeling": {"speakerLabeling": "SPEAKER_LABELING_ENABLED"},
        "speechAnalysis": {"enableSpeakerAnalysis": True},
    }
    r = requests.post(f"{STT_URL}/recognizeFileAsync", headers=yc_headers(),
                      json=body, timeout=300)
    r.raise_for_status()
    op = r.json()
    op_id = op["id"]
    if op.get("error"):
        raise HTTPException(500, f"STT error: {op['error']}")

    # Поллинг операции до done=true, затем забираем результаты (JSONL, обёртка "result")
    deadline = time.time() + POLL_TIMEOUT_SEC
    while time.time() < deadline:
        time.sleep(5)
        o = requests.get(f"https://operation.api.cloud.yandex.net/operations/{op_id}",
                         headers=yc_headers(), timeout=60)
        o.raise_for_status()
        op_status = o.json()
        if op_status.get("done"):
            if op_status.get("error"):
                raise HTTPException(500, f"STT error: {op_status['error']}")
            break
    else:
        raise HTTPException(504, "STT timeout")

    g = requests.get(f"{STT_URL}/getRecognition",
                     params={"operationId": op_id},
                     headers=yc_headers(), timeout=120)
    g.raise_for_status()
    import json as _json
    events = [_json.loads(line).get("result", {})
              for line in g.text.splitlines() if line.strip()]

    # Финальные фразы + нормализованный текст (если есть)
    finals, refinements = [], {}
    for e in events:
        if "final" in e and e["final"].get("alternatives"):
            alt = e["final"]["alternatives"][0]
            finals.append({
                "text": alt["text"],
                "start": round(int(alt["startTimeMs"]) / 1000, 1),
                "end": round(int(alt["endTimeMs"]) / 1000, 1),
                "speaker": e["final"].get("channelTag") or "UNKNOWN",
            })
        if "finalRefinement" in e:
            ref = e["finalRefinement"].get("normalizedText", {})
            if ref.get("alternatives"):
                refinements[int(e["finalRefinement"]["finalIndex"])] = \
                    ref["alternatives"][0]["text"]
    for i, seg in enumerate(finals):
        if i in refinements:
            seg["text"] = refinements[i]

    if os.path.exists(mp3):
        os.unlink(mp3)
    return {"language": "ru-RU", "segments": finals}


SUMMARY_PROMPT = """Ты — ассистент проект-менеджера. Составь отчёт о встрече по транскрипту (со спикерами) СТРОГО в такой структуре:

**Дата и время:** {date}
**О чём говорили:** 2-4 предложения в общих чертах.
**Договорились:** по пунктам — каждая конкретная договорённость (если названы ответственный и срок — указать). Если договорённостей не было — напиши «Не зафиксировано».

Пиши по-русски, кратко и по делу. Ничего не выдумывай."""


class SummarizeReq(BaseModel):
    transcript: str
    recorded_at: str | None = None  # "2026-11-29 14:30" — с телефона


@app.post("/summarize")
def summarize(req: SummarizeReq):
    r = requests.post(
        LLM_URL,
        headers=yc_headers(),
        json={
            "modelUri": f"gpt://{YC_FOLDER_ID}/{LLM_MODEL}",
            "completionOptions": {"stream": False, "temperature": 0.3,
                                  "maxTokens": 4000},
            "messages": [
                {"role": "system", "text": SUMMARY_PROMPT.format(
                    date=req.recorded_at or time.strftime("%Y-%m-%d %H:%M"))},
                {"role": "user", "text": req.transcript},
            ],
        },
        timeout=180,
    )
    r.raise_for_status()
    return {"summary": r.json()["result"]["alternatives"][0]["message"]["text"]}


class EmailReq(BaseModel):
    to: list[str]
    subject: str
    body: str


def _smtp_send(msg: MIMEText, to: list[str]):
    """SSL (465) или STARTTLS (587, корпоративный Outlook)."""
    host = os.environ["SMTP_HOST"]
    port = int(os.getenv("SMTP_PORT", "465"))
    user, pwd = os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"]
    if port == 587:
        with smtplib.SMTP(host, port) as s:
            s.starttls()
            s.login(user, pwd)
            s.sendmail(user, to, msg.as_string())
    else:
        with smtplib.SMTP_SSL(host, port) as s:
            s.login(user, pwd)
            s.sendmail(user, to, msg.as_string())


@app.post("/email")
def send_email(req: EmailReq):
    msg = MIMEText(req.body, "plain", "utf-8")
    msg["Subject"] = Header(req.subject, "utf-8")
    msg["From"] = os.environ["SMTP_USER"]
    msg["To"] = ", ".join(req.to)
    _smtp_send(msg, req.to)
    return {"ok": True, "sent_to": req.to}


class TasksReq(BaseModel):
    repo: str  # "owner/repo"
    tasks: list[str]


@app.post("/tasks/github")
def create_tasks(req: TasksReq):
    token = os.environ["GITHUB_TOKEN"]
    created = []
    for t in req.tasks:
        r = requests.post(
            f"https://api.github.com/repos/{req.repo}/issues",
            headers={"Authorization": f"Bearer {token}"},
            json={"title": t},
            timeout=30,
        )
        r.raise_for_status()
        created.append(r.json()["html_url"])
    return {"created": created}


# ---------- Голосовые команды ----------

GOOGLE_SA_JSON = os.getenv("GOOGLE_SA_JSON")  # JSON-ключ сервисного аккаунта Google
GOOGLE_OWNER_EMAIL = os.getenv("GOOGLE_OWNER_EMAIL")  # кому открыть доступ к созданному файлу
STT_SYNC_URL = "https://stt.api.cloud.yandex.net/speech/v1/stt:recognize"


def _google_token() -> str:
    import google.auth.transport.requests as gar
    from google.oauth2 import service_account

    import json as _json
    creds = service_account.Credentials.from_service_account_info(
        _json.loads(GOOGLE_SA_JSON),
        scopes=["https://www.googleapis.com/auth/spreadsheets",
                "https://www.googleapis.com/auth/documents",
                "https://www.googleapis.com/auth/drive"],
    )
    creds.refresh(gar.Request())
    return creds.token


def create_google_sheet(title: str, headers: list[str] | None = None) -> str:
    token = _google_token()
    h = {"Authorization": f"Bearer {token}"}
    r = requests.post("https://sheets.googleapis.com/v4/spreadsheets",
                      headers=h, json={"properties": {"title": title}}, timeout=30)
    r.raise_for_status()
    sheet = r.json()
    sid, url = sheet["spreadsheetId"], sheet["spreadsheetUrl"]
    if headers:
        requests.put(
            f"https://sheets.googleapis.com/v4/spreadsheets/{sid}/values/"
            f"A1?valueInputOption=RAW",  # без имени листа = первый лист
            headers=h, json={"values": [headers]}, timeout=30)
    if GOOGLE_OWNER_EMAIL:  # делимся с пользователем, иначе файл виден только сервисному аккаунту
        requests.post(
            f"https://www.googleapis.com/drive/v3/files/{sid}/permissions",
            headers=h,
            json={"type": "user", "role": "writer",
                  "emailAddress": GOOGLE_OWNER_EMAIL},
            timeout=30)
    return url


def stt_sync_ogg(ogg_bytes: bytes) -> str:
    """Быстрое распознавание коротких команд (до ~1 мин)."""
    r = requests.post(
        STT_SYNC_URL,
        params={"folderId": YC_FOLDER_ID, "lang": "ru-RU", "format": "oggopus"},
        headers=yc_headers(),
        data=ogg_bytes,
        timeout=60,
    )
    r.raise_for_status()
    return r.json().get("result", "")


COMMAND_PROMPT = """Ты — исполнитель голосовых команд проект-менеджера. Преобразуй команду пользователя в JSON.
Доступные действия:
- create_sheet: создать Google Таблицу. params: {"title": str, "headers": [str] (колонки, если названы)}
- create_task: создать задачу в GitHub. params: {"title": str}
- send_email: отправить письмо. params: {"to": str, "subject": str, "body": str}
- unknown: команда непонятна или не поддерживается. params: {}
Отвечай СТРОГО одним JSON: {"action": "...", "params": {...}} без пояснений.
Сегодняшняя дата: {today}."""


def llm_json(prompt: str) -> dict:
    import json as _json
    r = requests.post(
        LLM_URL,
        headers=yc_headers(),
        json={
            "modelUri": f"gpt://{YC_FOLDER_ID}/{LLM_MODEL}",
            "completionOptions": {"stream": False, "temperature": 0.1,
                                  "maxTokens": 1000},
            "messages": [
                {"role": "system", "text": COMMAND_PROMPT.format(
                    today=time.strftime("%Y-%m-%d"))},
                {"role": "user", "text": prompt},
            ],
        },
        timeout=90,
    )
    r.raise_for_status()
    text = r.json()["result"]["alternatives"][0]["message"]["text"]
    return _json.loads(text.strip().strip("`").removeprefix("json").strip())


@app.post("/command")
def voice_command(file: UploadFile = File(...)):
    with tempfile.NamedTemporaryFile(suffix=".m4a", delete=False) as tmp:
        tmp.write(file.file.read())
        path = tmp.name
    ogg = path + ".ogg"
    try:
        subprocess.run(["ffmpeg", "-y", "-i", path, "-ac", "1", "-ar", "48000",
                        "-c:a", "libopus", ogg], check=True, capture_output=True)
        with open(ogg, "rb") as f:
            text = stt_sync_ogg(f.read())
    finally:
        for p in (path, ogg):
            if os.path.exists(p):
                os.unlink(p)

    if not text:
        return {"heard": "", "action": "unknown", "result": "Ничего не расслышал"}

    try:
        cmd = llm_json(text)
    except Exception:
        return {"heard": text, "action": "unknown", "result": "Не понял команду"}

    action, params = cmd.get("action", "unknown"), cmd.get("params", {})
    try:
        if action == "create_sheet":
            url = create_google_sheet(params.get("title", "Новая таблица"),
                                      params.get("headers"))
            result = f"Таблица создана: {url}"
        elif action == "create_task":
            repo = os.getenv("GITHUB_DEFAULT_REPO", "")
            r = requests.post(
                f"https://api.github.com/repos/{repo}/issues",
                headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}"},
                json={"title": params.get("title", text)}, timeout=30)
            r.raise_for_status()
            result = f"Задача создана: {r.json()['html_url']}"
        elif action == "send_email":
            msg = MIMEText(params.get("body", ""), "plain", "utf-8")
            msg["Subject"] = Header(params.get("subject", ""), "utf-8")
            msg["From"] = os.environ["SMTP_USER"]
            msg["To"] = params.get("to", "")
            _smtp_send(msg, [params.get("to", "")])
            result = f"Письмо отправлено на {params.get('to')}"
        else:
            result = "Команда не распознана. Могу: создать таблицу, создать задачу, отправить письмо."
    except Exception as e:
        result = f"Ошибка выполнения: {e}"
    return {"heard": text, "action": action, "result": result}


def create_google_doc(title: str, text: str) -> str:
    token = _google_token()
    h = {"Authorization": f"Bearer {token}"}
    r = requests.post("https://docs.googleapis.com/v1/documents",
                      headers=h, json={"title": title}, timeout=30)
    r.raise_for_status()
    doc = r.json()
    did = doc["documentId"]
    requests.post(
        f"https://docs.googleapis.com/v1/documents/{did}:batchUpdate",
        headers=h,
        json={"requests": [{"insertText": {"location": {"index": 1},
                                           "text": text}}]},
        timeout=30).raise_for_status()
    if GOOGLE_OWNER_EMAIL:
        requests.post(
            f"https://www.googleapis.com/drive/v3/files/{did}/permissions",
            headers=h,
            json={"type": "user", "role": "writer",
                  "emailAddress": GOOGLE_OWNER_EMAIL},
            timeout=30)
    return f"https://docs.google.com/document/d/{did}"


class ReportReq(BaseModel):
    title: str
    body: str


@app.post("/report")
def make_report(req: ReportReq):
    if not GOOGLE_SA_JSON:
        raise HTTPException(400, "Google не настроен (нет GOOGLE_SA_JSON)")
    return {"url": create_google_doc(req.title, req.body)}
