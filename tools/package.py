"""Produce a store upload ZIP scoped to a single gateway origin."""

import argparse
import json
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--gateway", default="http://127.0.0.1:8000")
args = parser.parse_args()
url = urlsplit(args.gateway)
if (
    not url.hostname
    or url.username
    or url.password
    or url.path not in ("", "/")
    or url.query
    or url.fragment
    or (url.scheme != "https" and args.gateway != "http://127.0.0.1:8000")
):
    parser.error("Use a bare HTTPS origin or the local default.")
source = root / "extension"
manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
manifest["host_permissions"] = [f"{url.scheme}://{url.hostname}/*"]
output = root / "dist" / "frameleaf.zip"
output.parent.mkdir(exist_ok=True)
with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
    archive.writestr(
        "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2)
    )
    archive.writestr(
        "config.js", "const API = " + json.dumps(args.gateway.rstrip("/")) + ";\n"
    )
    for file in sorted(source.iterdir()):
        if file.name not in ("manifest.json", "config.js") and file.suffix in (
            ".js",
            ".html",
            ".css",
            ".png",
        ):
            archive.write(file, file.name)
print(output)
