import os
import smtplib
import tempfile
from email.header import Header
from email.mime.text import MIMEText

import replicate
import requests
from fastapi import FastAPI, File, UploadFile
from pydantic import BaseModel

app = FastAPI(title="Meeting Assistant")

# Распознавание идёт на Replicate (WhisperX + pyannote, оплата за минуты),
# сам сервер только проксирует — помещается в 1 ГБ RAM.
HF_TOKEN = os.getenv("HF_TOKEN")  # для pyannote-диаризации внутри Replicate
KIMI_API_KEY = os.getenv("KIMI_API_KEY")
KIMI_BASE = "https://api.moonshot.ai/v1"
KIMI_MODEL = os.getenv("KIMI_MODEL", "kimi-k2-0905-preview")


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/transcribe")
async def transcribe(file: UploadFile = File(...)):
    with tempfile.NamedTemporaryFile(suffix=".m4a", delete=False) as tmp:
        tmp.write(await file.read())
        path = tmp.name
    try:
        with open(path, "rb") as f:
            output = replicate.run(
                "victor-upmeet/whisperx",
                input={
                    "audio": f,
                    "diarize": True,
                    "align_output": True,
                    "huggingface_access_token": HF_TOKEN,
                    "min_speakers": 1,
                    "max_speakers": 10,
                },
            )
    finally:
        os.unlink(path)

    segments = [
        {
            "speaker": seg.get("speaker", "UNKNOWN"),
            "start": round(float(seg.get("start", 0)), 1),
            "end": round(float(seg.get("end", 0)), 1),
            "text": str(seg.get("text", "")).strip(),
        }
        for seg in output.get("segments", [])
    ]
    return {
        "language": output.get("detected_language", "unknown"),
        "segments": segments,
    }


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
        f"{KIMI_BASE}/chat/completions",
        headers={"Authorization": f"Bearer {KIMI_API_KEY}"},
        json={
            "model": KIMI_MODEL,
            "messages": [
                {"role": "system", "content": SUMMARY_PROMPT},
                {"role": "user", "content": req.transcript},
            ],
            "temperature": 0.3,
        },
        timeout=120,
    )
    r.raise_for_status()
    return {"summary": r.json()["choices"][0]["message"]["content"]}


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
