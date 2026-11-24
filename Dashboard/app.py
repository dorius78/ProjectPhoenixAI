import pandas as pd
import streamlit as st

from Config.settings import MODE, MT5_DEMO_TRADING_ENABLED
from Dashboard.data_service import load_dashboard_data, load_runtime_positions
from Dashboard.report_service import render_dashboard_report
from Dashboard.research_service import load_research_data


st.set_page_config(
    page_title="PROJECT PHOENIX AI",
    page_icon="🔥",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown("""
<style>
    .stApp { background-color: #0b1120; color: #e5e7eb; }
    [data-testid="stSidebar"] { background-color: #111827; }
    div[data-testid="stMetric"] {
        background-color: #172033;
        border: 1px solid #263449;
        padding: 18px;
        border-radius: 12px;
    }
    h1, h2, h3 { color: #e5e7eb; }
</style>
""", unsafe_allow_html=True)

st.title("🔥 PROJECT PHOENIX AI")
st.caption("Dashboard di monitoraggio storico — sola lettura")
st.sidebar.title("PHOENIX CONTROL")
st.sidebar.markdown("---")

mode = st.sidebar.selectbox(
    "Archivio storico",
    ["BACKTEST", "PAPER"],
    index=0,
)

st.sidebar.markdown("---")
st.sidebar.success(f"Runtime Phoenix: {MODE}")
if str(MODE).upper() == "DEMO" and not MT5_DEMO_TRADING_ENABLED:
    st.sidebar.warning("Ordini MT5 disabilitati dal gate DEMO.")
st.sidebar.info("Questa dashboard non invia ordini e non controlla il terminale.")
st.sidebar.caption("PROJECT PHOENIX AI | Dashboard V1")


@st.cache_data(ttl=30)
def get_data(selected_mode):
    return load_dashboard_data(selected_mode)


@st.cache_data(ttl=10)
def get_runtime_position_data():
    return load_runtime_positions()


try:
    data = get_data(mode)
    st.subheader(f"Monitoraggio archivio {mode}")
    st.caption(
        f"Database: {data['database']} · Ultima chiusura registrata: "
        f"{data['data_as_of'] or 'nessuna chiusura registrata'}"
    )

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Operazioni chiuse", f"{data['total']:,}")
    col2.metric("PnL registrato (costi non verificati)", f"{data['net_profit']:,.2f}")
    col3.metric("Win rate (PnL registrato)", f"{data['win_rate']:.2f}%")
    col4.metric("Profit factor (PnL registrato)", f"{data['profit_factor']:.2f}")

    st.markdown("---")
    st.subheader("Andamento storico teorico")
    col1, col2, col3 = st.columns(3)
    col1.metric("Equity teorica", f"{data['equity']:,.2f}")
    col2.metric("ROI teorico", f"{data['roi']:.2f}%")
    col3.metric("Drawdown massimo storico", f"{data['max_drawdown']:,.2f}")
    st.caption(
        "Calcolo ricostruito dal capitale iniziale configurato "
        f"({data['initial_capital']:,.2f}) e dal PnL registrato; "
        "PnL, win rate e profit factor non includono costi verificati e non rappresentano "
        "il saldo corrente di un conto."
    )

    if data["equity_curve"]:
        st.line_chart(pd.DataFrame({"Equity teorica": data["equity_curve"]}), height=320)
    else:
        st.info("Non sono ancora disponibili dati per il grafico.")

    st.markdown("---")
    st.subheader("Posizioni e rischio corrente")
    pos_col, exposure_col, risk_col = st.columns(3)
    runtime = get_runtime_position_data()
    runtime_fresh = runtime["status"] == "fresh"
    pos_col.metric(
        "Posizioni MT5 correnti",
        len(runtime["positions"]) if runtime_fresh else "N/D",
    )
    exposure_by_currency = runtime["exposure_by_currency"]
    current_exposure = runtime.get("current_exposure")
    exposure_col.metric(
        "Esposizione lorda stimata (valuta conto)",
        (
            f"{current_exposure['gross']:,.2f} {current_exposure['currency']}"
            if runtime_fresh and current_exposure is not None
            else "N/D"
        ),
        (
            f"Netta {current_exposure['net']:,.2f} {current_exposure['currency']}"
            if runtime_fresh and current_exposure is not None
            else None
        ),
    )
    risk_value = runtime["current_risk"]
    risk_col.metric(
        "Rischio residuo fino allo SL",
        f"{risk_value:,.2f}" if runtime_fresh and risk_value is not None else "N/D",
    )
    if runtime_fresh:
        st.caption(
            "Snapshot MT5 persistito, osservato "
            f"{runtime['observed_at']} UTC ({runtime['age_seconds']:.0f}s fa). "
            "Il rischio è in valuta conto e disponibile solo se calcolato dal broker "
            "per tutte le posizioni. Il nozionale in valuta conto è una stima "
            "da profitto per tick; l’esposizione per valuta base/profitto resta "
            "espressa nelle rispettive unità."
        )
    else:
        st.warning(
            "Stato MT5 corrente non verificabile "
            f"(snapshot {runtime['status']}). I dati seguenti sono N/D, non flat."
        )
        if runtime["observed_at"]:
            st.caption(
                f"Ultimo snapshot: {runtime['observed_at']} UTC "
                f"({runtime['age_seconds']:.0f}s fa); non rappresenta lo stato corrente."
            )
    if runtime["positions"]:
        position_columns = [
            "ticket", "symbol", "side", "entry", "stop_loss", "take_profit",
            "volume", "current_price", "profit", "current_risk",
            "base_currency", "base_exposure", "quote_currency", "quote_exposure",
            "account_currency", "account_exposure",
        ]
        positions_frame = pd.DataFrame(runtime["positions"])
        for column in position_columns:
            if column not in positions_frame:
                positions_frame[column] = None
        st.dataframe(
            positions_frame[position_columns].rename(columns={
                "account_currency": "Valuta conto",
                "account_exposure": "Esposizione valuta conto",
            }),
            width="stretch",
            hide_index=True,
        )
    if runtime_fresh and exposure_by_currency:
        st.markdown("**Esposizione aggregata per valuta**")
        st.dataframe(
            pd.DataFrame([
                {
                    "Valuta": currency,
                    "Esposizione lorda": values["gross"],
                    "Esposizione netta": values["net"],
                }
                for currency, values in sorted(exposure_by_currency.items())
            ]),
            width="stretch",
            hide_index=True,
        )
        st.caption(
            "Valori in unità della valuta indicata; non vengono sommati tra valute "
            "senza conversione verificata in valuta conto."
        )
    st.caption(
        f"Trade OPEN nello storico {mode}: {data['open_positions_in_journal']} "
        "(conteggio archivio, non stato corrente del broker)."
    )

    st.markdown("---")
    st.subheader("Risultati operativi")
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Vincenti (PnL registrato)", data["wins"])
    col2.metric("Perdenti (PnL registrato)", data["losses"])
    col3.metric("Pareggio", data["breakeven"])
    col4.metric("PnL medio registrato", f"{data['average_trade']:.2f}")

    st.markdown("---")
    st.subheader("Ultime operazioni")
    trades = data["trades"]
    if trades:
        trades_df = pd.DataFrame(trades)
        preferred_columns = [
            "id", "symbol", "side", "entry", "exit", "pnl",
            "status", "open_time", "close_time",
        ]
        visible_columns = [column for column in preferred_columns if column in trades_df.columns]
        st.dataframe(
            trades_df[visible_columns],
            width="stretch",
            hide_index=True,
        )
    else:
        st.info("Nessuna operazione disponibile.")

    pdf_bytes = render_dashboard_report(mode, data)
    st.download_button(
        "Scarica report PDF",
        data=pdf_bytes,
        file_name=f"phoenix_{mode.lower()}_report.pdf",
        mime="application/pdf",
    )

    st.markdown("---")
    st.subheader("Ricerca storica")
    st.caption(
        "Analisi in sola lettura dell’archivio selezionato; "
        "non legge lo stato corrente del broker."
    )
    if st.button("Analizza la cronologia", key="run_historical_research"):
        try:
            research_data = load_research_data(mode)
            research = research_data["research"]
            market_research = research.get("market_research", {})
            overview = market_research.get("overview", {})

            research_col1, research_col2, research_col3 = st.columns(3)
            research_col1.metric("Trade analizzati", overview.get("trades", 0))
            research_col2.metric("PnL aggregato", f"{overview.get('profit', 0):,.2f}")
            research_col3.metric("Archivio", mode)

            symbol_groups = market_research.get("symbols", {})
            if symbol_groups:
                st.markdown("**Risultati per simbolo**")
                st.dataframe(
                    pd.DataFrame.from_dict(symbol_groups, orient="index")
                    .rename_axis("Simbolo")
                    .reset_index(),
                    width="stretch",
                    hide_index=True,
                )
            else:
                st.info("La cronologia non contiene gruppi per simbolo.")

            pattern_groups = research.get("pattern_analysis", {}).get("patterns", {})
            if pattern_groups:
                st.markdown("**Pattern registrati**")
                st.dataframe(
                    pd.DataFrame([
                        {"Pattern": name, **values}
                        for name, values in pattern_groups.items()
                    ]),
                    width="stretch",
                    hide_index=True,
                )
            else:
                st.info("La cronologia non contiene pattern registrati.")

            regime_data = research.get("market_regime_analysis", {})
            regime_groups = regime_data.get("regimes", {})
            st.markdown("**Regimi di mercato**")
            if regime_groups:
                st.dataframe(
                    pd.DataFrame([
                        {"Regime": name, **values}
                        for name, values in regime_groups.items()
                    ]),
                    width="stretch",
                    hide_index=True,
                )
                st.caption(
                    f"Migliore per PnL registrato: {regime_data.get('best_regime') or 'N/D'} · "
                    f"Peggiore: {regime_data.get('worst_regime') or 'N/D'}"
                )
            else:
                st.info("La cronologia non contiene regimi registrati.")
        except Exception:
            st.error("Ricerca storica non disponibile per l’archivio selezionato.")

    st.sidebar.markdown("---")
    st.sidebar.caption(
        "I dati vengono ricaricati quando la pagina viene aggiornata; "
        "la cache dura al massimo 30 secondi."
    )
except Exception as error:
    st.error("Impossibile caricare i dati della dashboard.")
    st.exception(error)

st.markdown("---")
st.caption("PROJECT PHOENIX AI | Dashboard V1 | Monitoraggio storico in sola lettura")
