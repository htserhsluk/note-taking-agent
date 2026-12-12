FROM video-notes:local
USER root
RUN pip install --no-cache-dir faster-whisper python-multipart httpx2
USER runner
RUN python -c "from faster_whisper import WhisperModel; WhisperModel('base',device='cpu',compute_type='int8',download_root='/home/runner/weights')"
COPY app.py /app/local_api.py
CMD ["uvicorn","local_api:app","--host","0.0.0.0","--port","8080"]
