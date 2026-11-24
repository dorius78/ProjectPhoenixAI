import sqlite3
from contextlib import closing
from pathlib import Path

import pytest


def _make_db(path, with_trade):
    with closing(sqlite3.connect(path)) as connection:
        with connection:
            connection.execute(
                "CREATE TABLE trades (id INTEGER PRIMARY KEY, symbol TEXT, side TEXT, "
                "pnl REAL, status TEXT, open_time TEXT, close_time TEXT)"
            )
            if with_trade:
                connection.execute(
                    "INSERT INTO trades (symbol, side, pnl, status, open_time, close_time) "
                    "VALUES ('EURUSD', 'BUY', 12.5, 'CLOSED', '2026-01-01', '2026-01-02')"
                )


def test_dashboard_renders_backtest_paper_and_pdf_without_live_option(tmp_path, monkeypatch):
    pytest.importorskip("streamlit.testing.v1")
    from streamlit.testing.v1 import AppTest
    from Dashboard import data_service
    from Dashboard import research_service

    databases = {
        "BACKTEST": tmp_path / "backtest.sqlite",
        "PAPER": tmp_path / "paper.sqlite",
    }
    _make_db(databases["BACKTEST"], with_trade=True)
    _make_db(databases["PAPER"], with_trade=False)
    monkeypatch.setattr(data_service, "DATABASES", databases)
    monkeypatch.setattr(data_service, "RUNTIME_DATABASE", tmp_path / "runtime.sqlite")
    monkeypatch.setattr(research_service, "DATABASES", databases)

    app_path = Path(__file__).resolve().parents[1] / "Dashboard" / "app.py"
    app = AppTest.from_file(str(app_path), default_timeout=30).run(timeout=30)

    assert not app.exception
    assert app.selectbox[0].options == ["BACKTEST", "PAPER"]
    assert any("Monitoraggio archivio BACKTEST" in item.value for item in app.subheader)
    assert any(
        item.label == "PnL registrato (costi non verificati)"
        for item in app.metric
    )
    assert any(
        "win rate e profit factor non includono costi verificati" in item.value
        for item in app.caption
    )
    assert any("Posizioni e rischio corrente" in item.value for item in app.subheader)
    assert any(
        item.label == "Posizioni MT5 correnti" and item.value == "N/D"
        for item in app.metric
    )
    assert any("non verificabile" in item.value for item in app.warning)
    assert any("Ricerca storica" in item.value for item in app.subheader)
    assert any("Ultima chiusura registrata: 2026-01-02" in item.value for item in app.caption)
    assert any(
        "quando la pagina viene aggiornata" in item.value
        and "cache dura al massimo 30 secondi" in item.value
        for item in app.sidebar.caption
    )
    download_buttons = app.get("download_button")
    assert len(download_buttons) == 1
    assert download_buttons[0].proto.label == "Scarica report PDF"
    assert download_buttons[0].proto.url.startswith("/mock/media/")
    assert download_buttons[0].proto.url.endswith(".pdf")
    assert len(app.button) == 1

    app.button[0].click().run(timeout=30)

    assert not app.exception
    assert any(item.label == "Archivio" and item.value == "BACKTEST" for item in app.metric)
    assert any("Risultati per simbolo" in item.value for item in app.markdown)
    assert any("Pattern registrati" in item.value for item in app.markdown)

    app.selectbox[0].select("PAPER").run(timeout=30)

    assert not app.exception
    assert any("Monitoraggio archivio PAPER" in item.value for item in app.subheader)
    assert any("Non sono ancora disponibili dati per il grafico." in item.value for item in app.info)


def test_dashboard_displays_fresh_account_currency_exposure_as_estimate(tmp_path, monkeypatch):
    pytest.importorskip("streamlit.testing.v1")
    from streamlit.testing.v1 import AppTest
    import streamlit as st
    from Dashboard import data_service
    from Dashboard import research_service
    from Database.database_manager import DatabaseManager

    databases = {
        "BACKTEST": tmp_path / "backtest.sqlite",
        "PAPER": tmp_path / "paper.sqlite",
    }
    _make_db(databases["BACKTEST"], with_trade=True)
    _make_db(databases["PAPER"], with_trade=False)
    runtime_path = tmp_path / "runtime.sqlite"
    runtime_database = DatabaseManager(runtime_path)
    runtime_database.save_mt5_position_snapshot([{
        "ticket": 81,
        "symbol": "EURUSD",
        "side": "BUY",
        "entry": 1.1,
        "stop_loss": 1.09,
        "take_profit": 1.12,
        "volume": 0.1,
        "current_price": 1.105,
        "profit": 5.0,
        "account_currency": "USD",
        "account_exposure": 10000.0,
        "magic": 260813,
    }])
    runtime_database.close()

    monkeypatch.setattr(data_service, "DATABASES", databases)
    monkeypatch.setattr(data_service, "RUNTIME_DATABASE", runtime_path)
    monkeypatch.setattr(research_service, "DATABASES", databases)
    st.cache_data.clear()
    app_path = Path(__file__).resolve().parents[1] / "Dashboard" / "app.py"
    app = AppTest.from_file(str(app_path), default_timeout=30).run(timeout=30)

    assert not app.exception
    assert any(
        item.label == "Esposizione lorda stimata (valuta conto)"
        and item.value == "10,000.00 USD"
        and item.delta == "Netta 10,000.00 USD"
        for item in app.metric
    )
    assert any("è una stima da profitto per tick" in item.value for item in app.caption)
