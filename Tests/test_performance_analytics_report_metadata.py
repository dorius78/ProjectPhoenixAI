from Core.performance_analytics import PerformanceAnalytics


def _trade(symbol, opened, closed):
    row = [None] * 18
    row[1] = symbol
    row[12] = opened
    row[13] = closed
    return tuple(row)


def test_report_metadata_uses_observed_symbols_and_iso_timestamp_bounds():
    trades = [
        _trade("GBPUSD", "2026-02-01T10:00:00", "2026-02-01T11:00:00"),
        _trade("EURUSD", "2026-01-03T09:00:00", "2026-01-03T10:00:00"),
    ]

    metadata = PerformanceAnalytics._report_metadata(trades)

    assert metadata["universe"] == ["EURUSD", "GBPUSD"]
    assert metadata["period"] == "2026-01-03T09:00:00 - 2026-02-01T11:00:00"
    assert "non specificato" in metadata["mode"]
    assert "non disponibili" in metadata["limits"]


def test_report_metadata_normalizes_timezone_aware_timestamps_to_utc():
    trades = [
        _trade("EURUSD", "2026-01-03T10:00:00+01:00", "2026-01-03T12:00:00+01:00"),
    ]

    metadata = PerformanceAnalytics._report_metadata(trades)

    assert metadata["period"] == "2026-01-03T09:00:00+00:00 - 2026-01-03T11:00:00+00:00"


def test_report_metadata_does_not_infer_period_from_mixed_timezone_values():
    trades = [
        _trade("EURUSD", "2026-01-03T10:00:00", "2026-01-03T12:00:00+01:00"),
    ]

    metadata = PerformanceAnalytics._report_metadata(trades)

    assert metadata["period"] == "non disponibile: timestamp assenti o non interpretabili"
