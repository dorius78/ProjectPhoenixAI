"""Run the read-only Phoenix dashboard with a stoppable local Streamlit server."""

import argparse
from pathlib import Path
import sys

from streamlit import config
from streamlit.web import bootstrap


def ensure_project_importable(app_path):
    """Make project packages importable when launched outside the repo root."""
    project_root = str(Path(app_path).resolve().parent.parent)
    if project_root not in sys.path:
        sys.path.insert(0, project_root)
    return project_root


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18776)
    options = parser.parse_args(argv)

    app_path = Path(__file__).resolve().parent / "Dashboard" / "app.py"
    if not app_path.is_file():
        raise FileNotFoundError(f"Dashboard app non trovato: {app_path}")
    if not 1 <= options.port <= 65535:
        parser.error("--port deve essere compresa tra 1 e 65535")

    flag_options = {
        "server.address": options.host,
        "server.port": options.port,
        "server.headless": True,
    }
    ensure_project_importable(app_path)
    config._main_script_path = str(app_path)
    bootstrap.load_config_options(flag_options=flag_options)
    print(
        f"Phoenix dashboard su http://{options.host}:{options.port} "
        "(CTRL+BREAK per arrestare su Windows).",
        flush=True,
    )
    # Streamlit installs SIGINT/SIGBREAK handlers that stop its server and
    # runtime, then wait for the shutdown coroutine to finish.
    bootstrap.run(str(app_path), False, [], flag_options)


if __name__ == "__main__":
    main()
