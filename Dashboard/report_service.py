"""Build the dashboard's read-only historical PDF report."""

from Core.report_pdf import ReportPDF


ALLOWED_ARCHIVES = frozenset({"BACKTEST", "PAPER"})


def render_dashboard_report(mode, data):
    normalized_mode = str(mode).upper()
    if normalized_mode not in ALLOWED_ARCHIVES:
        raise ValueError("Il report dashboard supporta solo gli archivi BACKTEST e PAPER.")
    if not isinstance(data, dict):
        raise TypeError("I dati del report devono essere un dizionario.")
    if str(data.get("mode", "")).upper() != normalized_mode:
        raise ValueError("La modalità del report non coincide con l'archivio selezionato.")

    statistics = {
        "Operazioni chiuse": data["total"],
        "PnL registrato (costi non verificati)": data["net_profit"],
        "Win rate su PnL registrato (%)": data["win_rate"],
        "Profit factor su PnL registrato": data["profit_factor"],
        "PnL medio registrato": data["average_trade"],
        "Drawdown massimo teorico": data["max_drawdown"],
        "Capitale iniziale configurato": data["initial_capital"],
        "Equity teorica": data["equity"],
    }
    metadata = {
        "mode": normalized_mode,
        "period": data.get("period"),
        "universe": data.get("universe"),
        "limits": "non disponibili nel database storico",
    }
    return ReportPDF().render(statistics, metadata)
