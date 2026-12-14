"""Prove file completeness against the original export without a running server."""
import base64
from hashlib import sha256
from html import unescape
import json
from pathlib import Path
import re
import subprocess
import sys

from scripts.build_portable import ROOT, pack


def test_same_data_assets_and_notices_are_in_one_document():
    site = ROOT / "web" / "dist"
    snapshot = (site / "data/replay.json").read_bytes()
    content = pack()
    assert content == pack()
    html = content.decode()
    assert sha256(snapshot).hexdigest() in html
    data = re.search(r'<script id="localReplay" type="application/json">(.*?)</script>', html, re.S)[1]
    assert json.loads(data) == json.loads(snapshot)
    for mime, filename in (("font/ttf", "manrope.ttf"), ("image/svg+xml", "us-states.svg")):
        payload = re.search("data:" + re.escape(mime) + r";base64,([A-Za-z0-9+/=]+)", html)[1]
        assert base64.b64decode(payload, validate=True) == (site / "assets" / filename).read_bytes()
    for file in (ROOT / "LICENSE", ROOT / "DATA_LICENSE.md", site / "assets/US-Atlas-LICENSE.txt",
                 site / "assets/Manrope-OFL.txt"):
        assert file.read_text(encoding="utf-8") in unescape(html)
    assert '<script src=' not in html and 'rel="stylesheet"' not in html and 'href="./"' not in html


def test_new_file_only_from_an_unrelated_directory(tmp_path):
    command = [sys.executable, "-I", "-B", "-S", ROOT / "scripts/build_portable.py", "reader.html"]
    subprocess.run(command, check=True, cwd=tmp_path)
    html = tmp_path / "reader.html"
    assert html.read_bytes() == pack()
    html.write_text("keep")
    second = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True)
    assert second.returncode == 2 and "Choose a fresh filename" in second.stderr
    assert html.read_text() == "keep"
