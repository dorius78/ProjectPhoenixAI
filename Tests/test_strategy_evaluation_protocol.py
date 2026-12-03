from dataclasses import replace

import pandas as pd
import pytest

from Core.strategy_evaluation_protocol import (
    EvaluationWindow,
    split_evaluation_data,
)


@pytest.fixture
def dataset():
    index = pd.date_range(
        "2025-01-01", periods=400, freq="h", tz="UTC"
    )
    return pd.DataFrame(
        {"Close": range(400)}, index=index
    )


@pytest.fixture
def window(dataset):
    index = dataset.index
    return EvaluationWindow(
        selection_start=index[0],
        selection_cutoff=index[199],
        evaluation_start=index[200],
        evaluation_end=index[299],
    )


def test_temporal_separation(dataset, window):
    result = split_evaluation_data(dataset, window)

    selection = result["selection_data"]
    evaluation = result["evaluation_data"]
    warmup = result["warmup_data"]
    combined = result["evaluation_input"]

    assert len(selection) == 200
    assert len(evaluation) == 100
    assert len(warmup) == 100
    assert len(combined) == 200

    assert selection.index[-1] < evaluation.index[0]
    assert warmup.index[-1] < evaluation.index[0]
    assert combined.index[100] == evaluation.index[0]

    assert selection.index.intersection(evaluation.index).empty
    assert combined.index[-1] == window.evaluation_end
    assert result["promotion_authorized"] is False


def test_dataset_isolation(dataset, window):
    result = split_evaluation_data(dataset, window)
    original = dataset.copy(deep=True)

    result["selection_data"].iloc[0, 0] = -999
    result["evaluation_data"].iloc[0, 0] = -999
    result["warmup_data"].iloc[0, 0] = -999

    pd.testing.assert_frame_equal(dataset, original)

    assert result["evaluation_input"].iloc[0, 0] == 100
    assert result["evaluation_input"].iloc[100, 0] == 200


def test_future_data_excluded(dataset, window):
    original = split_evaluation_data(dataset, window)

    changed = dataset.copy(deep=True)
    changed.loc[
        changed.index > window.evaluation_end, "Close"
    ] = -999

    result = split_evaluation_data(changed, window)

    for key in (
        "selection_data",
        "evaluation_data",
        "warmup_data",
        "evaluation_input",
    ):
        pd.testing.assert_frame_equal(original[key], result[key])


@pytest.mark.parametrize("case", [
    "overlap",
    "reversed_selection",
    "reversed_evaluation",
    "naive_timestamp",
])
def test_invalid_windows(window, case):
    changes = {
        "overlap": {
            "evaluation_start": window.selection_cutoff
        },
        "reversed_selection": {
            "selection_start": window.evaluation_start
        },
        "reversed_evaluation": {
            "evaluation_end": window.selection_cutoff
        },
        "naive_timestamp": {
            "evaluation_start":
                window.evaluation_start.replace(tzinfo=None)
        },
    }

    with pytest.raises(ValueError):
        replace(window, **changes[case])


@pytest.mark.parametrize("case", [
    "duplicate",
    "unsorted",
    "naive",
    "missing_evaluation",
    "insufficient_selection",
])
def test_invalid_datasets(dataset, window, case):
    if case == "duplicate":
        dataset = pd.concat([dataset, dataset.tail(1)])
    elif case == "unsorted":
        dataset = dataset.iloc[::-1]
    elif case == "naive":
        dataset = dataset.tz_localize(None)
    elif case == "missing_evaluation":
        dataset = dataset.iloc[:200]
    else:
        dataset = dataset.iloc[150:]

    with pytest.raises(ValueError):
        split_evaluation_data(dataset, window)


@pytest.mark.parametrize("warmup", [0, 99, True, 100.5, 500])
def test_invalid_warmup(dataset, window, warmup):
    with pytest.raises(ValueError):
        split_evaluation_data(
            dataset, window, warmup_bars=warmup
        )


def test_timezone_normalization(dataset, window):
    converted = dataset.tz_convert("Europe/Rome")

    first = split_evaluation_data(dataset, window)
    second = split_evaluation_data(converted, window)

    pd.testing.assert_frame_equal(
        first["evaluation_input"],
        second["evaluation_input"],
    )



from dataclasses import FrozenInstanceError
from Core.strategy_evaluation_protocol import (
    freeze_strategy,
    verify_frozen_strategy,
)


def test_frozen_strategy_integrity(window):
    parameters = {"EMA_FAST": 12, "EMA_SLOW": 26}
    strategy = freeze_strategy(parameters, window)

    assert verify_frozen_strategy(strategy)
    assert len(strategy.digest) == 64
    assert dict(strategy.parameters) == parameters

    parameters["EMA_FAST"] = 20

    assert dict(strategy.parameters)["EMA_FAST"] == 12
    assert verify_frozen_strategy(strategy)

    with pytest.raises(FrozenInstanceError):
        strategy.digest = "ALTERED"


def test_frozen_strategy_reproducibility(window):
    first = freeze_strategy(
        {"EMA_FAST": 12, "EMA_SLOW": 26}, window
    )
    second = freeze_strategy(
        {"EMA_SLOW": 26, "EMA_FAST": 12}, window
    )

    assert first == second
    assert first.digest == second.digest


def test_all_22_research_parameters_freeze_and_verify(window):
    from Core.strategy_research_worker import BRAIN_PARAMETERS

    parameters = {key: 1 for key in BRAIN_PARAMETERS}
    parameters.update({
        "EMA_FAST": 10,
        "EMA_SLOW": 20,
        "SMA_PERIOD": 15,
        "RSI_PERIOD": 11,
        "ATR_PERIOD": 10,
        "ADX_PERIOD": 12,
        "MACD_FAST": 5,
        "MACD_SLOW": 15,
        "MACD_SIGNAL": 3,
        "BOLLINGER_PERIOD": 18,
        "BOLLINGER_STD": 1.5,
    })

    strategy = freeze_strategy(parameters, window)

    assert verify_frozen_strategy(strategy)
    assert dict(strategy.parameters) == parameters


@pytest.mark.parametrize("parameters", [
    {"EMA_FAST": 50, "EMA_SLOW": 50},
    {"MACD_FAST": 26, "MACD_SLOW": 26},
])
def test_frozen_strategy_rejects_invalid_period_combinations(window, parameters):
    with pytest.raises(ValueError):
        freeze_strategy(parameters, window)


@pytest.mark.parametrize("case", [
    "parameters",
    "digest",
    "window",
    "duplicate",
    "invalid_type",
])
def test_frozen_strategy_tampering(window, case):
    strategy = freeze_strategy({"EMA_FAST": 12}, window)

    if case == "parameters":
        altered = replace(
            strategy, parameters=(("EMA_FAST", 20),)
        )
    elif case == "digest":
        altered = replace(strategy, digest="0"*64)
    elif case == "window":
        altered = replace(
            strategy,
            window=replace(
                window,
                evaluation_end=window.evaluation_start,
            ),
        )
    elif case == "duplicate":
        altered = replace(
            strategy,
            parameters=(("EMA_FAST", 12), ("EMA_FAST", 12)),
        )
    else:
        altered = {"digest": strategy.digest}

    assert not verify_frozen_strategy(altered)
    assert verify_frozen_strategy(strategy)


@pytest.mark.parametrize("parameters", [
    {},
    {"MODE": "LIVE"},
    {"MAX_RISK": 100},
    {"MT5_DEMO_TRADING_ENABLED": True},
    {"STRATEGY_VALIDATION_POLICY": 1},
    {"EMA_FAST": True},
    {"EMA_FAST": -1},
    {"EMA_FAST": 12.5},
    {"EMA_FAST": float("nan")},
    {"EMA_FAST": float("inf")},
])
def test_frozen_strategy_rejects_parameters(window, parameters):
    with pytest.raises(ValueError):
        freeze_strategy(parameters, window)


def test_freeze_does_not_change_settings(window):
    from Config import settings

    before = settings.EMA_FAST

    strategy = freeze_strategy({"EMA_FAST": 12}, window)

    assert verify_frozen_strategy(strategy)
    assert settings.EMA_FAST == before



from Core.strategy_evaluation_protocol import (
    build_walk_forward_windows,
)


def test_walk_forward_windows(dataset):
    windows = build_walk_forward_windows(
        dataset,
        selection_bars=200,
        evaluation_bars=50,
    )

    assert len(windows) == 4

    for i, window in enumerate(windows):
        offset = i * 50

        assert window.selection_start == dataset.index[offset]
        assert window.selection_cutoff == dataset.index[offset+199]
        assert window.evaluation_start == dataset.index[offset+200]
        assert window.evaluation_end == dataset.index[offset+249]

        parts = split_evaluation_data(dataset, window)

        assert len(parts["selection_data"]) == 200
        assert len(parts["evaluation_data"]) == 50
        assert len(parts["warmup_data"]) == 100

        if i:
            assert windows[i-1].evaluation_end < window.evaluation_start

    assert windows[-1].evaluation_end == dataset.index[-1]


def test_walk_forward_incomplete_tail(dataset):
    shortened = dataset.iloc[:380]

    windows = build_walk_forward_windows(
        shortened,
        selection_bars=200,
        evaluation_bars=50,
    )

    assert len(windows) == 3
    assert windows[-1].evaluation_end == dataset.index[349]


def test_walk_forward_reproducibility(dataset):
    arguments = {
        "selection_bars": 200,
        "evaluation_bars": 50,
    }

    first = build_walk_forward_windows(dataset, **arguments)
    second = build_walk_forward_windows(
        dataset.tz_convert("Europe/Rome"),
        **arguments,
    )

    assert first == second


@pytest.mark.parametrize("selection,evaluation,step", [
    (100, 50, None),
    (0, 50, None),
    (200, 0, None),
    (200, 50, 25),
    (200, 50, 75),
    (True, 50, None),
    (200, 50.5, None),
    (200, 50, True),
    (350, 50, None),
    (400, 50, None),
])
def test_walk_forward_invalid_sizes(
    dataset, selection, evaluation, step
):
    with pytest.raises(ValueError):
        build_walk_forward_windows(
            dataset,
            selection_bars=selection,
            evaluation_bars=evaluation,
            step_bars=step,
        )


@pytest.mark.parametrize("case", [
    "duplicate",
    "unsorted",
    "naive",
    "empty",
    "invalid_type",
])
def test_walk_forward_invalid_dataset(dataset, case):
    if case == "duplicate":
        dataset = pd.concat([dataset, dataset.tail(1)])
    elif case == "unsorted":
        dataset = dataset.iloc[::-1]
    elif case == "naive":
        dataset = dataset.tz_localize(None)
    elif case == "empty":
        dataset = dataset.iloc[:0]
    else:
        dataset = None

    with pytest.raises(ValueError):
        build_walk_forward_windows(
            dataset,
            selection_bars=200,
            evaluation_bars=50,
        )


def test_walk_forward_equity_drawdown_reconciles_across_windows():
    from datetime import datetime, timedelta, timezone
    from decimal import Decimal as D

    from Core.strategy_evaluation_protocol import (
        _reconcile_walk_forward_equity,
    )

    start = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def window(initial, final, levels, offset):
        curve = [
            {
                "timestamp": (start + timedelta(minutes=offset + index)).isoformat(),
                "equity": D(value),
            }
            for index, value in enumerate(levels)
        ]
        return {
            "initial_capital": D(initial),
            "result": {
                "monetary_balance": D(final),
                "mark_to_market": {
                    "status": "VALIDATED",
                    "equity_curve": curve,
                    "intratrade_drawdown": {
                        "status": "NOT_VALIDATED",
                    },
                },
            },
        }

    windows = [
        window("10000", "10300", ["10000", "10400", "10300"], 0),
        window("10300", "10250", ["10300", "10250"], 3),
    ]

    result = _reconcile_walk_forward_equity(windows, D("10000"))

    assert result["peak_equity"] == D("10400")
    assert result["max_observed_drawdown"] == D("150")
    assert result["observations"] == 5
    assert result["intratrade_drawdown_status"] == "NOT_VALIDATED"

    windows[1]["result"]["mark_to_market"]["equity_curve"][0][
        "timestamp"
    ] = windows[0]["result"]["mark_to_market"]["equity_curve"][-1][
        "timestamp"
    ]
    assert _reconcile_walk_forward_equity(windows, D("10000")) is None
