import subprocess
from threading import Lock

import httpx
import numpy as np
from fastapi import FastAPI, Request, Response, UploadFile
from faster_whisper import WhisperModel

app = FastAPI()
asr = WhisperModel(
    "base",
    device="cpu",
    compute_type="int8",
    download_root="/home/runner/weights",
    local_files_only=True,
)
lock = Lock()


@app.post("/v1/audio/transcriptions")
def transcribe(file: UploadFile):
    with lock:
        pcm = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                "pipe:0",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-f",
                "f32le",
                "pipe:1",
            ],
            input=file.file.read(),
            capture_output=True,
            timeout=60,
            check=True,
        ).stdout
        segments, _ = asr.transcribe(
            np.frombuffer(pcm, dtype=np.float32), beam_size=1, vad_filter=True
        )
        return {
            "segments": [{"start": seg.start, "text": seg.text} for seg in segments]
        }


@app.post("/v1/chat/completions")
async def chat(request: Request):
    data = await request.json()
    data["model"] = "qwen2.5:3b"
    data["temperature"] = 0.1
    data["max_tokens"] = 1400
    async with httpx.AsyncClient(timeout=540) as client:
        result = await client.post("http://ollama:11434/v1/chat/completions", json=data)
        return Response(
            content=result.content,
            status_code=result.status_code,
            media_type="application/json",
        )
