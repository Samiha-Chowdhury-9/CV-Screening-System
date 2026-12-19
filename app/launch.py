"""Launch the packaged demo on loopback using its private Python runtime."""
import argparse
from pathlib import Path
import socket
import sys
import threading
import time
import urllib.request
import webbrowser


def open_when_ready(url):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(240):
        try:
            with opener.open(url + "/_stcore/health", timeout=1) as response:
                if response.read().strip() == b"ok":
                    webbrowser.open(url)
                    return
        except OSError:
            pass
        time.sleep(0.5)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-browser", action="store_true")
    options = parser.parse_args()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    print(f"Demo address: {url}", flush=True)
    print("Keep this window open while presenting. Press Ctrl+C to stop.", flush=True)
    app = Path(__file__).resolve().with_name("app.py")
    from streamlit.web import cli
    sys.argv = ["streamlit", "run", str(app), "--global.developmentMode=false", "--server.address=127.0.0.1",
                f"--server.port={port}", "--server.headless=true",
                "--browser.gatherUsageStats=false", "--server.fileWatcherType=none"]
    if not options.no_browser:
        threading.Thread(target=open_when_ready, args=(url,), daemon=True).start()
    cli.main()


if __name__ == "__main__":
    main()
