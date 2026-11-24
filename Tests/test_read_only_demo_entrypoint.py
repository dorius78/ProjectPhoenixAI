"""Safety checks for the standalone, read-only MT5 demo example."""

import importlib.util
from pathlib import Path


def test_importing_demo_entrypoint_does_not_connect_to_mt5(monkeypatch, capsys):
    from MT5_Bridge.mt5_bridge import MT5DataBridge

    def unexpected_connect(self):
        raise AssertionError("MT5 connection attempted during import")

    monkeypatch.setattr(MT5DataBridge, "connect", unexpected_connect)
    path = Path(__file__).resolve().parents[1] / "run_phoenix_live_demo.py"
    spec = importlib.util.spec_from_file_location("phoenix_read_only_demo", path)
    module = importlib.util.module_from_spec(spec)

    spec.loader.exec_module(module)

    assert callable(module.main)
    assert capsys.readouterr().out == ""
