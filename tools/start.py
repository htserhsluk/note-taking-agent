"""Start the free Compose profile without changing existing credentials."""

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]


def compose(gpu):
    files = ["-f", "compose.yaml", "-f", "compose.free.yaml"]
    if gpu:
        files.extend(["-f", "compose.gpu.yaml"])
    return ["docker", "compose", *files]


def initialize(root):
    if not (root / ".env").exists():
        subprocess.run([sys.executable, "tools/setup.py"], cwd=root, check=True)


def available(args):
    return (
        subprocess.run(
            args,
            check=False,
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ).returncode
        == 0
    )


def wait(probe, service):
    for _ in range(90):
        if probe():
            return
        time.sleep(2)
    raise SystemExit(
        f"{service} did not start. Check Docker Desktop and the container logs."
    )


def healthy():
    try:
        with urlopen("http://127.0.0.1:8000/healthz", timeout=3) as response:
            return json.load(response).get("status") == "ok"
    except (OSError, ValueError):
        return False


def pull(ollama, model):
    try:
        subprocess.run([*ollama, "pull", model], cwd=ROOT, check=True)
    except subprocess.CalledProcessError:
        if model != "moondream":
            raise
        print(
            "Vision download failed. Using lecture captions until the next successful download."
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cpu", action="store_true", help="Disable NVIDIA acceleration"
    )
    parser.add_argument(
        "--rebuild", action="store_true", help="Rebuild images after changes"
    )
    parser.add_argument(
        "--no-prewarm", action="store_true", help="Load models on first use"
    )
    args = parser.parse_args()
    initialize(ROOT)
    if not shutil.which("docker"):
        raise SystemExit("Install Docker Desktop with Compose first.")
    if not available(["docker", "info"]):
        subprocess.run(["docker", "desktop", "start"], check=True)
        wait(lambda: available(["docker", "info"]), "Docker")
    gpu = (
        not args.cpu
        and bool(shutil.which("nvidia-smi"))
        and available(["nvidia-smi", "-L"])
    )
    cmd = compose(gpu)

    def run(*args):
        subprocess.run([*cmd, *args], check=True, cwd=ROOT)

    for service, image in [
        ("migrate", "video-notes:local"),
        ("local-api", "frameleaf-local-speech"),
    ]:
        if args.rebuild or not available(["docker", "image", "inspect", image]):
            run("build", service)
    run("up", "-d", "--no-build", "ollama", "local-api")
    ollama = [*cmd, "exec", "-T", "ollama", "ollama"]
    wait(lambda: available([*ollama, "list"]), "Ollama")
    config = json.loads(
        subprocess.check_output([*cmd, "config", "--format", "json"], cwd=ROOT)
    )
    models = ["qwen2.5:3b", "all-minilm"]
    if config["services"]["worker"]["environment"].get("FRAMELEAF_VISION") == "1":
        models.append("moondream")
    for model in models:
        if not available([*ollama, "show", model]):
            pull(ollama, model)
    run("up", "-d", "--no-build")
    wait(healthy, "Gateway")
    if not args.no_prewarm:
        try:
            run(
                "exec",
                "-T",
                "gateway",
                "python",
                "-c",
                "from notes.ollama import local; local('embed',model='all-minilm',input=['warmup']); local('generate',model='qwen2.5:3b',prompt='',stream=False)",
            )
        except subprocess.CalledProcessError:
            print("Prewarm failed. Models will load on demand.")
    print(
        "Frameleaf is ready at http://127.0.0.1:8000. Open the Chrome extension to connect Notion."
    )


if __name__ == "__main__":
    main()
