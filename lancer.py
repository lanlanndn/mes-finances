#!/usr/bin/env python3
"""Lanceur « Mes finances » (Windows, macOS, Linux) : démarre le serveur local s'il ne tourne pas
déjà, puis ouvre le tableau de bord dans le navigateur. Fermer la fenêtre arrête le serveur."""
from __future__ import annotations

import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

PORT = 8790
URL = f"http://127.0.0.1:{PORT}"


def repond() -> bool:
    try:
        with urllib.request.urlopen(URL + "/api/meta", timeout=1):
            return True
    except OSError:
        return False


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")   # console Windows
    except (AttributeError, ValueError):
        pass
    if repond():                       # déjà lancé (autre fenêtre, service…)
        webbrowser.open(URL)
        return 0
    import server
    threading.Thread(target=lambda: (time.sleep(1.0), webbrowser.open(URL)), daemon=True).start()
    print(f"Mes finances : {URL}  (Ctrl+C ou fermer cette fenêtre pour arrêter)")
    try:
        server.serve(PORT)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
