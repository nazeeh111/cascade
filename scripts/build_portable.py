"""Pack the checked-in Cascade replay as a single offline HTML reader."""
import argparse
from base64 import b64encode
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cascade.replay import receipt
from scripts.version_web_assets import versioned_index


def once(text, marker, replacement):
    if text.count(marker) != 1:
        raise ValueError(f"Expected one reference to {marker}")
    return text.replace(marker, replacement)


def pack():
    site = ROOT / "web" / "dist"
    assets = site / "assets"
    index = (site / "index.html").read_text(encoding="utf-8")
    if versioned_index(index) != index:
        raise ValueError("Stale app references. Run python scripts/version_web_assets.py first.")
    css = (site / "styles.css").read_text(encoding="utf-8")
    app = (site / "app.js").read_text(encoding="utf-8")
    if re.search(r"</(?:script|style)\b", app + css, re.I):
        raise ValueError("The app or stylesheet cannot be inlined safely.")
    snapshot = (site / "data" / "replay.json").read_bytes()
    data = json.loads(snapshot)
    if not data["days"] or any(not d["frames"] for d in data["days"]):
        raise ValueError("Expected an hourly replay for each recorded day.")
    for day in data["days"]:
        for frame in day["frames"]:
            receipt(data, day["date"], frame["cutoff"][11:16], "DEN", outcomes=True)

    manifest = json.loads((assets / "provenance.json").read_bytes())
    hashes = {entry["file"]: entry["sha256"] for entry in manifest["files"]}
    hashes["us-states.svg"] = json.loads((assets / "geography-provenance.json").read_bytes())["output_sha256"]
    for name, digest in hashes.items():
        if sha256((assets / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Asset differs from provenance: {name}")

    def uri(name, mime):
        return "data:" + mime + ";base64," + b64encode((assets / name).read_bytes()).decode("ascii")

    css = once(css, "assets/manrope.ttf", uri("manrope.ttf", "font/ttf"))
    app = once(app, "assets/us-states.svg", uri("us-states.svg", "image/svg+xml"))
    references = re.search(r'<link rel="preload" href="assets/manrope.ttf" [^>]+>'
                           r'<link rel="stylesheet" href="styles.css\?v=[a-f0-9]+">'
                           r'<script src="app.js\?v=[a-f0-9]+" defer></script>', index)
    if not references:
        raise ValueError("Inspect the browser asset tags before packing.")
    index = once(index, references[0], f"<style>{css}</style>")
    index = once(index, 'href="./"', 'href="#workspace"')
    files = (ROOT / "LICENSE", ROOT / "DATA_LICENSE.md",
             assets / "Manrope-OFL.txt", assets / "US-Atlas-LICENSE.txt")
    notices = "\n\n".join(p.read_text(encoding="utf-8") for p in files)
    note = ('<details style="padding:1rem 5%;background:white;color:#132b37">'
            '<summary>Offline edition · sources and licenses</summary>'
            '<p>Reopen the file to reset the forecast. Source links require an internet connection.</p>'
            f'<pre style="white-space:pre-wrap;overflow-wrap:anywhere">Snapshot SHA-256 {sha256(snapshot).hexdigest()}'
            f'\n\n{escape(notices)}</pre></details>')
    text = snapshot.decode("utf-8").replace("<", "\\u003c")
    scripts = f'<script id="localReplay" type="application/json">{text}</script>\n<script>{app}</script>'
    return once(index, "</body>", f"{note}\n{scripts}\n</body>").encode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="new HTML file in an existing directory")
    args = parser.parse_args()
    try:
        content = pack()
        with args.destination.open("xb") as out:
            out.write(content)
    except FileExistsError:
        parser.error("Destination exists. Choose a fresh filename.")
    except (OSError, KeyError, IndexError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(f"{args.destination} · {len(content):,} bytes · SHA-256 {sha256(content).hexdigest()}")


if __name__ == "__main__":
    main()
