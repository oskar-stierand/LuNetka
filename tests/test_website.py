"""The lunetka.com pages (website/) are built from tools/website/ and every language has
the same page: tools/website/check.py checks it (up to date, same sections, links and
images, alt texts, hreflang, "LuNetka" never declined)."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_website_pages():
    r = subprocess.run([sys.executable, str(ROOT / "tools/website/check.py")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
