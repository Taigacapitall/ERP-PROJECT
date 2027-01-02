"""Session 3 : l'application de bureau est aussi produite pour Linux (.deb et AppImage)."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_tauri_targets_and_workflow_cover_linux() -> None:
    config = json.loads((ROOT / "desktop/src-tauri/tauri.conf.json").read_text(encoding="utf-8"))
    assert config["bundle"]["targets"] == ["nsis", "deb", "appimage"]
    workflow = (ROOT / ".github/workflows/desktop.yml").read_text(encoding="utf-8")
    for expected in ("\n  linux:\n", "bundle/deb/*.deb", "bundle/appimage/*.AppImage", "vorpal-linux-paquets"):
        assert expected in workflow
