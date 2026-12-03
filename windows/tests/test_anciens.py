"""Exécute les scripts de test des versions 1.2/1.3 (non-régression), chacun dans un dossier de données neuf."""
import glob
import os
import subprocess
import sys
import tempfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = sorted(glob.glob(os.path.join(ROOT, "tests", "anciens", "ancien_*.py")))


@pytest.mark.parametrize("script", SCRIPTS, ids=[os.path.basename(s) for s in SCRIPTS])
def test_script(script):
    env = dict(os.environ, STOCK_SALIMATA_DIR=tempfile.mkdtemp(), PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, script], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-3000:]
