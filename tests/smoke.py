"""The installed `knockpit` command, end to end with made-up chats: start, sign in, read the snapshot and the page, stop."""
import http.cookiejar
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fake_home  # noqa: E402

PORT = 47655


def main():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        root = fake_home.build(Path(tmp) / "claude")
        env = {**os.environ, "CLAUDE_CONFIG_DIR": str(root), "KNOCKPIT_HOME": str(Path(tmp) / "knockpit"), "PYTHONUNBUFFERED": "1"}
        p = subprocess.Popen([shutil.which("knockpit"), "--no-window", "--port", str(PORT)], env=env, stdout=subprocess.PIPE, text=True)
        try:
            url = next(m[0] for line in p.stdout if (m := re.search(r"http://\S+", line)))
            base = f"http://127.0.0.1:{PORT}"
            try:
                urllib.request.urlopen(f"{base}/api/snapshot", timeout=10)
                raise SystemExit("the snapshot was readable without signing in")
            except urllib.error.HTTPError as e:
                assert e.code == 401, e.code
            browser = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
            assert b"<title>Knockpit</title>" in browser.open(url, timeout=10).read()
            for path in ("js/main.js", "img/crew.png", "i18n/tr.json", "fonts/OFL-Figtree.txt"):
                assert browser.open(f"{base}/{path}", timeout=10).status == 200, path
            shot = json.load(browser.open(f"{base}/api/snapshot", timeout=10))
            names = {j["name"]: j["status"] for j in shot["jobs"]}
            assert names["Watering days"] == "done" and names["Member sign-in page"] == "waiting" and names["Vibration on phones"] == "problem", names
            print("ok:", names)
        finally:
            p.terminate()
            p.wait(10)


if __name__ == "__main__":
    main()
