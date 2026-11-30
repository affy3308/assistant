import base64
import os
import re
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

YC_API_KEY = os.getenv("YC_API_KEY", "")
YC_FOLDER_ID = os.getenv("YC_FOLDER_ID", "")
LLM_MODEL = os.getenv("YC_LLM_MODEL", "yandexgpt-lite")
SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
EMAIL_FROM = os.getenv("EMAIL_FROM", SMTP_USER)
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")
GITHUB_DEFAULT_REPO = os.getenv("GITHUB_DEFAULT_REPO", "")
GOOGLE_SA_JSON = os.getenv("GOOGLE_SA_JSON", "")
GOOGLE_OWNER_EMAIL = os.getenv("GOOGLE_OWNER_EMAIL", "")

STT_V3_URL = "https://stt.api.cloud.yandex.net/stt/v3/recognizeFileAsync"
STT_V3_RESULTS = "https://stt.api.cloud.yandex.net/stt/v3/getRecognition"
STT_SYNC_URL = "https://stt.api.cloud.yandex.net/speech/v1/stt:recognize"
OPERATION_URL = "https://operation.api.cloud.yandex.net/operations/"
LLM_URL = "https://llm.api.cloud.yandex.net/foundationModels/v1/completion"


def yc_headers():
    return {"Authorization": f"Api-Key {YC_API_KEY}"}


@app.get("/health")
def health():
    return {"ok": True}


# ---------- Yandex SpeechKit v3 (async, диаризация) ----------

def stt_v3_start(mp3_path: str) -> str:
    with open(mp3_path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    body = {
        "containerAudio": {"containerAudioType": "MP3"},
        "speechModel": {"name": "general"},
        "languageRestriction": {"restrictionType": "WHITELIST", "languageCode": ["ru-RU"]},
        "speakerLabeling": {"speakerLabeling": "SPEAKER_LABELING_ENABLED"},
        "content": b64,
    }
    r = requests.post(STT_V3_URL, headers=yc_headers(), json=body, timeout=120)
    r.raise_for_status()
    return r.json()["id"]


def stt_v3_wait(op_id: str, timeout_s: int = 600) -> None:
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        r = requests.get(OPERATION_URL + op_id, headers=yc_headers(), timeout=30)
        r.raise_for_status()
        if r.json().get("done"):
            return
        time.sleep(3)
    raise TimeoutError("STT operation timeout")


def stt_v3_result(op_id: str) -> list:
    r = requests.get(STT_V3_RESULTS, headers=yc_headers(), params={"operationId": op_id}, timeout=120)
    r.raise_for_status()
    events = []
    for line in r.text.splitlines():
        if line.strip():
            events.append(__import__("json").loads(line).get("result", {}))
    return events


def parse_segments(events: list) -> list:
    raw, finals = {}, {}
    for ev in events:
        if "channelTag" in ev:
            ch = ev["channelTag"]
            alt = ev.get("alternatives") or ev.get("eouUpdate", {}).get("alternatives")
            if alt:
                raw[ch] = raw.get(ch, "") + " " + alt[0].get("text", "")
        fr = ev.get("finalRefinement", {}).get("normalizedText")
        if fr:
            idx = fr.get("finalIndex")
            alt = fr.get("alternatives", [{}])
            finals[idx] = alt[0].get("text", "") if alt else ""
    if finals:
        text = " ".join(finals[k] for k in sorted(finals))
        return [{"speaker": "SPEAKER_1", "text": text.strip(), "start": 0.0}]
    return [{"speaker": f"SPEAKER_{ch}", "text": t.strip(), "start": 0.0}
            for ch, t in sorted(raw.items()) if t.strip()]


def ffmpeg_convert(src: str, dst: str, args: list) -> None:
    subprocess.run(["ffmpeg", "-y", "-i", src] + args + [dst], check=True, capture_output=True)


@app.post("/transcribe")
def transcribe(file: UploadFile = File(...)):
    if not (YC_API_KEY and YC_FOLDER_ID):
        raise HTTPException(500, "YC keys not configured")
    tmp_in = tmp_mp3 = None
    try:
        data = file.file.read()
        with tempfile.NamedTemporaryFile(delete=False, suffix=".m4a") as t:
            t.write(data); tmp_in = t.name
        tmp_mp3 = tmp_in + ".mp3"
        ffmpeg_convert(tmp_in, tmp_mp3, ["-ar", "16000", "-ac", "1"])
        op_id = stt_v3_start(tmp_mp3)
        stt_v3_wait(op_id)
        segments = parse_segments(stt_v3_result(op_id))
        return {"segments": segments}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"STT error: {e}")
    finally:
        for p in (tmp_in, tmp_mp3):
            if p and os.path.exists(p):
                os.remove(p)


SUMMARY_PROMPT = """Ты — ассистент проект-менеджера. Составь отчёт о встрече по транскрипту (со спикерами) СТРОГО в такой структуре:

**Дата и время:** {date}
**О чём говорили:** 2-4 предложения в общих чертах.
**Договорились:** по пунктам — каждая конкретная договорённость (если названы ответственный и срок — указать). Если договорённостей не было — напиши «Не зафиксировано».

Дата и время встречи уже указаны выше — скопируй их как есть, НИКОГДА не пиши «не указано».
Пиши по-русски, кратко и по делу. Ничего не выдумывай."""


class SummarizeReq(BaseModel):
    transcript: str
    recorded_at: str | None = None  # "2026-11-29 14:30" — с телефона


@app.post("/summarize")
def summarize(req: SummarizeReq):
    date = req.recorded_at or time.strftime("%Y-%m-%d %H:%M")
    r = requests.post(
        LLM_URL,
        headers=yc_headers(),
        json={
            "modelUri": f"gpt://{YC_FOLDER_ID}/{LLM_MODEL}",
            "completionOptions": {"stream": False, "temperature": 0.3,
                                  "maxTokens": 4000},
            "messages": [
                {"role": "system", "text": SUMMARY_PROMPT.format(date=date)},
                {"role": "user", "text": req.transcript},
            ],
        },
        timeout=180,
    )
    r.raise_for_status()
    text = r.json()["result"]["alternatives"][0]["message"]["text"]
    # дата — детерминированно, модель иногда пишет «не указано»
    text = re.sub(r"\*\*Дата и время:\*\*[^\n]*",
                  f"**Дата и время:** {date}", text, count=1)
    return {"summary": text}


class EmailReq(BaseModel):
    to: list[str]
    subject: str
    body: str


def _smtp_send(msg: MIMEText, to: list[str]) -> None:
    if SMTP_PORT == 465:
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=30) as s:
            s.login(SMTP_USER, SMTP_PASSWORD)
            s.sendmail(EMAIL_FROM, to, msg.as_string())
    else:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as s:
            s.starttls()
            s.login(SMTP_USER, SMTP_PASSWORD)
            s.sendmail(EMAIL_FROM, to, msg.as_string())


@app.post("/email")
def send_email(req: EmailReq):
    if not (SMTP_HOST and SMTP_USER and SMTP_PASSWORD):
        raise HTTPException(500, "SMTP не настроен")
    msg = MIMEText(req.body, "plain", "utf-8")
    msg["Subject"] = Header(req.subject, "utf-8")
    msg["From"] = EMAIL_FROM
    msg["To"] = ", ".join(req.to)
    try:
        _smtp_send(msg, req.to)
        return {"ok": True}
    except Exception as e:
        raise HTTPException(500, f"SMTP error: {e}")


# ---------- Задачи в GitHub Issues ----------

class TaskReq(BaseModel):
    title: str
    details: str = ""


def create_github_issue(repo: str, title: str, body: str) -> str:
    r = requests.post(
        f"https://api.github.com/repos/{repo}/issues",
        headers={"Authorization": f"Bearer {GITHUB_TOKEN}", "Accept": "application/vnd.github+json"},
        json={"title": title, "body": body}, timeout=30)
    r.raise_for_status()
    return r.json()["html_url"]


@app.post("/tasks/github")
def task_github(req: TaskReq):
    if not (GITHUB_TOKEN and GITHUB_DEFAULT_REPO):
        raise HTTPException(500, "GitHub не настроен")
    return {"url": create_github_issue(GITHUB_DEFAULT_REPO, req.title, req.details)}


# ---------- Google (OAuth личного аккаунта / fallback: сервисный аккаунт) ----------

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET")
GOOGLE_REFRESH_TOKEN = os.getenv("GOOGLE_REFRESH_TOKEN")


def _google_token() -> str:
    if GOOGLE_REFRESH_TOKEN:  # OAuth личного аккаунта — файлы в Диске пользователя
        r = requests.post("https://oauth2.googleapis.com/token", data={
            "client_id": GOOGLE_CLIENT_ID,
            "client_secret": GOOGLE_CLIENT_SECRET,
            "refresh_token": GOOGLE_REFRESH_TOKEN,
            "grant_type": "refresh_token"}, timeout=30)
        r.raise_for_status()
        return r.json()["access_token"]
    # fallback: сервисный аккаунт (нет квоты Диска — создание файлов не сработает)
    import google.auth.transport.requests as ga_requests
    from google.oauth2 import service_account
    info = __import__("json").load(open(GOOGLE_SA_JSON)) if os.path.exists(GOOGLE_SA_JSON) else __import__("json").loads(GOOGLE_SA_JSON)
    creds = service_account.Credentials.from_service_account_info(info, scopes=[
        "https://www.googleapis.com/auth/drive",
        "https://www.googleapis.com/auth/documents",
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/presentations",
    ])
    creds.refresh(ga_requests.Request())
    return creds.token


def _drive_create_convert(name: str, text: str, target_mime: str) -> str:
    """Создание файла через Drive API: загрузка текста с конвертацией в Google-формат."""
    import json as _json
    import urllib.request as _urlreq
    token = _google_token()
    boundary = "meeting_assistant_boundary"
    meta = _json.dumps({"name": name, "mimeType": target_mime})
    body = (
        f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{meta}\r\n"
        f"--{boundary}\r\nContent-Type: text/plain; charset=UTF-8\r\n\r\n{text}\r\n"
        f"--{boundary}--"
    ).encode("utf-8")
    req = _urlreq.Request(
        "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id",
        data=body,
        headers={"Authorization": f"Bearer {token}",
                 "Content-Type": f"multipart/related; boundary={boundary}"},
        method="POST")
    with _urlreq.urlopen(req, timeout=60) as resp:
        file_id = _json.loads(resp.read())["id"]
    return file_id


def create_google_doc(title: str, text: str) -> str:
    file_id = _drive_create_convert(title, text, "application/vnd.google-apps.document")
    return f"https://docs.google.com/document/d/{file_id}"


def create_google_sheet(title: str, text: str) -> str:
    file_id = _drive_create_convert(title, text, "application/vnd.google-apps.spreadsheet")
    return f"https://docs.google.com/spreadsheets/d/{file_id}"


def create_google_slides(title: str, text: str) -> str:
    file_id = _drive_create_convert(title, text, "application/vnd.google-apps.presentation")
    return f"https://docs.google.com/presentation/d/{file_id}"


class ReportReq(BaseModel):
    title: str
    body: str


@app.post("/report")
def make_report(req: ReportReq):
    try:
        return {"url": create_google_doc(req.title, req.body)}
    except Exception as e:
        raise HTTPException(500, f"Google error: {e}")


class SlidesReq(BaseModel):
    title: str
    body: str = ""


@app.post("/slides")
def make_slides(req: SlidesReq):
    try:
        return {"url": create_google_slides(req.title, req.body or req.title)}
    except Exception as e:
        raise HTTPException(500, f"Google error: {e}")


# ---------- Голосовые команды ----------

COMMAND_PROMPT = (
    "Ты — диспетчер команд голосового ассистента проект-менеджера. "
    "Пользователь произнёс команду. Определи действие и верни СТРОГО один JSON без пояснений:\n"
    '{"action":"create_sheet","title":"...","content":"..."} — создать таблицу в Google (title — название, content — что должно быть в таблице)\n'
    '{"action":"create_task","title":"...","details":"..."} — создать задачу\n'
    '{"action":"create_slides","title":"...","content":"..."} — создать презентацию в Google\n'
    '{"action":"send_email","to":"имя или email","subject":"...","body":"..."} — отправить письмо\n'
    '{"action":"unknown","say":"короткий ответ пользователю"} — если команда непонятна\n'
    "Отвечай только JSON."
)


@app.post("/command")
def voice_command(file: UploadFile = File(...)):
    if not (YC_API_KEY and YC_FOLDER_ID):
        raise HTTPException(500, "YC keys not configured")
    tmp_in = tmp_ogg = None
    try:
        data = file.file.read()
        with tempfile.NamedTemporaryFile(delete=False, suffix=".m4a") as t:
            t.write(data); tmp_in = t.name
        tmp_ogg = tmp_in + ".ogg"
        ffmpeg_convert(tmp_in, tmp_ogg, ["-ar", "48000", "-ac", "1", "-c:a", "libopus"])
        with open(tmp_ogg, "rb") as f:
            ogg = f.read()
        r = requests.post(
            STT_SYNC_URL,
            headers=yc_headers(),
            params={"folderId": YC_FOLDER_ID, "lang": "ru-RU", "format": "oggopus"},
            data=ogg, timeout=60)
        r.raise_for_status()
        heard = r.json().get("result", "")
        if not heard:
            return {"heard": "", "result": "Не расслышал команду"}
        raw = llm_json(COMMAND_PROMPT, heard)
        result = execute_command(raw, heard)
        return {"heard": heard, "result": result}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"Command error: {e}")
    finally:
        for p in (tmp_in, tmp_ogg):
            if p and os.path.exists(p):
                os.remove(p)


def llm_json(prompt: str, text: str) -> dict:
    r = requests.post(
        LLM_URL,
        headers=yc_headers(),
        json={
            "modelUri": f"gpt://{YC_FOLDER_ID}/{LLM_MODEL}",
            "completionOptions": {"stream": False, "temperature": 0.1,
                                  "maxTokens": 1000},
            "messages": [
                {"role": "system", "text": prompt},
                {"role": "user", "text": text},
            ],
        },
        timeout=120,
    )
    r.raise_for_status()
    import json as _json
    raw = r.json()["result"]["alternatives"][0]["message"]["text"]
    return _json.loads(raw.strip().strip("`").removeprefix("json").strip())


def execute_command(cmd: dict, said: str) -> str:
    action = cmd.get("action", "unknown")
    try:
        if action == "create_sheet":
            url = create_google_sheet(cmd.get("title", "Таблица"), cmd.get("content", said))
            return f"Таблица создана: {url}"
        if action == "create_slides":
            url = create_google_slides(cmd.get("title", "Презентация"), cmd.get("content", said))
            return f"Презентация создана: {url}"
        if action == "create_task":
            url = create_github_issue(GITHUB_DEFAULT_REPO, cmd.get("title", said), cmd.get("details", ""))
            return f"Задача создана: {url}"
        if action == "send_email":
            to = cmd.get("to", "")
            if "@" not in to:
                return "Уточните email получателя"
            msg = MIMEText(cmd.get("body", ""), "plain", "utf-8")
            msg["Subject"] = Header(cmd.get("subject", "Без темы"), "utf-8")
            msg["From"] = EMAIL_FROM
            msg["To"] = to
            _smtp_send(msg, [to])
            return "Письмо отправлено"
    except Exception as e:
        return f"Ошибка: {e}"
    return cmd.get("say", "Команда непонятна")
