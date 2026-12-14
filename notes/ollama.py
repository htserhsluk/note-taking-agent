import httpx

OLLAMA = "http://ollama:11434/api/"


def local(path, **data):
    res = httpx.post(OLLAMA + path, json=data, timeout=420, trust_env=False)
    res.raise_for_status()
    return res.json()
