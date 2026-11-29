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
async def transcribe(file: UploadFile = File(...)):
    with tempfile.NamedTemporaryFile(suffix=".m4a", delete=False) as tmp:
        tmp.write(await file.read())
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

    # Поллинг до закрытия сессии
    deadline = time.time() + POLL_TIMEOUT_SEC
    events = []
    while time.time() < deadline:
        time.sleep(5)
        g = requests.get(f"{STT_URL}/getRecognition",
                         params={"operationId": op_id},
                         headers=yc_headers(), timeout=60)
        g.raise_for_status()
        events = g.json() if isinstance(g.json(), list) else [g.json()]
        if any(e.get("statusCode", {}).get("codeType") == "CLOSED" for e in events):
            break
        if any(e.get("statusCode", {}).get("codeType") == "ERROR" for e in events):
            raise HTTPException(500, "STT session error")
    else:
        raise HTTPException(504, "STT timeout")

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


SUMMARY_PROMPT = """Ты — ассистент проект-менеджера. По транскрипту встречи (со спикерами) выдай:
1. Саммари (3-7 предложений).
2. Принятые решения (список).
3. Action items: задача — ответственный — дедлайн (если названы).
4. Открытые вопросы.
Пиши по-русски, кратко и по делу."""


class SummarizeReq(BaseModel):
    transcript: str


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
                {"role": "system", "text": SUMMARY_PROMPT},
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


@app.post("/email")
def send_email(req: EmailReq):
    msg = MIMEText(req.body, "plain", "utf-8")
    msg["Subject"] = Header(req.subject, "utf-8")
    msg["From"] = os.environ["SMTP_USER"]
    msg["To"] = ", ".join(req.to)
    with smtplib.SMTP_SSL(
        os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "465"))
    ) as s:
        s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        s.sendmail(os.environ["SMTP_USER"], req.to, msg.as_string())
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
