from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import pytest

from Core.oos_statistical_inference import (
    apply_holm_correction,
    holm_step_down,
    paired_block_bootstrap,
    verify_holm_evidence,
)
from Core.scientific_validation_policy import (
    PolicyContractError,
    PolicyProfile,
    ScientificValidationPolicy,
)


def make_policy():
    return ScientificValidationPolicy(
        profile=PolicyProfile(
            account_type="ORDINARY",
            ftmo_phase=None,
            broker_id="TEST_BROKER",
            symbol="EURUSD",
            timeframe="H4",
            account_currency="USD",
        ),
        baseline_id="CASH_NO_TRADE",
    )


def make_sample(
    policy,
    *,
    candidate_id="trial-1",
    trade_counts=None,
    observations_per_window=8,
    candidate_value="0.02",
    baseline_value="0.01",
    evidence_origin="SYNTHETIC",
):
    trade_counts = trade_counts or [40, 40, 40, 40, 40]
    first = datetime(2026, 1, 1, tzinfo=timezone.utc)
    windows = []
    for window_index, trade_count in enumerate(trade_counts):
        observations = []
        for observation_index in range(observations_per_window):
            timestamp = first + timedelta(
                days=window_index * 30 + observation_index
            )
            observations.append(
                {
                    "observation_id": f"obs-{window_index}-{observation_index}",
                    "timestamp": timestamp.isoformat(),
                    "candidate_value": candidate_value,
                    "baseline_value": baseline_value,
                }
            )
        windows.append(
            {
                "window_id": f"window-{window_index}",
                "trade_count": trade_count,
                "observations": observations,
            }
        )
    return {
        "policy_fingerprint": policy.fingerprint,
        "profile_id": policy.profile_id,
        "baseline_id": policy.baseline_id,
        "candidate_id": candidate_id,
        "statistic_id": "ARITHMETIC_MEAN_PAIRED_DIFFERENCE",
        "metric_id": "test_paired_metric",
        "measurement_unit": "test_unit",
        "observation_unit": "test_daily_observation",
        "evidence_origin": evidence_origin,
        "windows": windows,
    }


def run_inference(policy, sample, *, attempt_id="attempt-1", family_attempt_ids=None):
    if family_attempt_ids is None:
        family_attempt_ids = [attempt_id]
    return paired_block_bootstrap(
        policy,
        sample,
        block_length=2,
        replicates=80,
        random_seed=42,
        trial_id=sample["candidate_id"],
        attempt_id=attempt_id,
        family_id="family-1",
        family_attempt_ids=family_attempt_ids,
    )


def test_paired_block_bootstrap_is_deterministic_and_preserves_pairing():
    policy = make_policy()
    sample = make_sample(policy)

    result = run_inference(policy, sample)
    repeated = run_inference(policy, sample)

    assert result == repeated
    assert result["status"] == "COMPUTED"
    assert result["resampling_method"] == "STRATIFIED_MOVING_PAIRED_BLOCKS_BY_WINDOW"
    assert result["point_estimate"] == "0.01"
    assert result["confidence_interval_lower"] == "0.01"
    assert result["one_sided_p_value"].startswith(
        "0.012345679012345679012345679012"
    )
    assert result["sample_fingerprint"]
    assert result["policy_fingerprint"] == policy.fingerprint
    assert result["profile_id"] == policy.profile_id
    assert result["random_seed"] == 42

    changed_seed = paired_block_bootstrap(
        policy,
        sample,
        block_length=2,
        replicates=80,
        random_seed=43,
        trial_id="trial-1",
        attempt_id="attempt-1",
        family_id="family-1",
        family_attempt_ids=["attempt-1"],
    )
    assert changed_seed["result_fingerprint"] != result["result_fingerprint"]


@pytest.mark.parametrize(
    ("trade_counts", "block_length", "expected_reason"),
    [
        ([39, 40, 40, 40, 40], 2, "TOTAL_TRADE_FLOOR_NOT_MET"),
        ([40, 40, 40, 40], 2, "WINDOW_FLOOR_NOT_MET"),
        ([29, 43, 43, 43, 42], 2, "PER_WINDOW_TRADE_FLOOR_NOT_MET"),
        ([40, 40, 40, 40, 40], 9, "BLOCK_LENGTH_EXCEEDS_WINDOW_OBSERVATIONS"),
    ],
)
def test_insufficient_trade_or_block_samples_are_not_calculated(
    trade_counts, block_length, expected_reason
):
    policy = make_policy()
    sample = make_sample(
        policy,
        trade_counts=trade_counts,
        observations_per_window=8,
    )
    result = paired_block_bootstrap(
        policy,
        sample,
        block_length=block_length,
        replicates=80,
        random_seed=42,
        trial_id="trial-1",
        attempt_id="attempt-1",
        family_id="family-1",
        family_attempt_ids=["attempt-1"],
    )

    assert result["status"] == "INSUFFICIENT"
    assert expected_reason in result["reasons"]
    assert result["point_estimate"] is None


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        (
            lambda sample: sample["windows"][0]["observations"][0].update(
                candidate_value="NaN"
            ),
            "candidate_value",
        ),
        (
            lambda sample: sample["windows"][0]["observations"][1].update(
                timestamp="2026-01-01T00:00:00"
            ),
            "timezone",
        ),
        (
            lambda sample: sample["windows"][0]["observations"][1].update(
                observation_id=sample["windows"][0]["observations"][0]["observation_id"]
            ),
            "unique",
        ),
        (
            lambda sample: sample["windows"][0]["observations"].reverse(),
            "chronological",
        ),
    ],
)
def test_invalid_or_nonchronological_paired_data_fails_closed(mutation, message):
    policy = make_policy()
    sample = make_sample(policy)
    mutation(sample)

    with pytest.raises(PolicyContractError, match=message):
        run_inference(policy, sample)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("policy_fingerprint", "0" * 64, "policy fingerprint"),
        ("profile_id", "ORDINARY:NONE:OTHER:EURUSD:H4:USD", "profile"),
        ("baseline_id", "different-baseline", "baseline"),
        ("candidate_id", "different-trial", "candidate_id"),
        ("statistic_id", "OTHER_STATISTIC", "statistic_id"),
        ("observation_unit", "", "observation_unit"),
    ],
)
def test_sample_identity_must_match_policy_and_attempt(field, value, message):
    policy = make_policy()
    sample = make_sample(policy)
    sample[field] = value

    with pytest.raises(PolicyContractError, match=message):
        paired_block_bootstrap(
            policy,
            sample,
            block_length=2,
            replicates=80,
            random_seed=42,
            trial_id="trial-1",
            attempt_id="attempt-1",
            family_id="family-1",
            family_attempt_ids=["attempt-1"],
        )


@pytest.mark.parametrize(
    ("block_length", "replicates", "random_seed"),
    [
        (0, 80, 42),
        (2, 0, 42),
        (2, 80, True),
    ],
)
def test_invalid_run_parameters_are_rejected(block_length, replicates, random_seed):
    policy = make_policy()
    sample = make_sample(policy)

    with pytest.raises(PolicyContractError):
        paired_block_bootstrap(
            policy,
            sample,
            block_length=block_length,
            replicates=replicates,
            random_seed=random_seed,
            trial_id="trial-1",
            attempt_id="attempt-1",
            family_id="family-1",
            family_attempt_ids=["attempt-1"],
        )


def test_holm_step_down_adjusts_the_complete_attempt_family():
    adjusted = holm_step_down(
        {"attempt-a": "0.01", "attempt-b": "0.03", "attempt-c": "0.04"},
        Decimal("0.05"),
    )

    assert adjusted["attempt-a"] == {
        "raw_p_value": "0.01",
        "holm_adjusted_p_value": "0.03",
        "reject_null": True,
    }
    assert adjusted["attempt-b"]["holm_adjusted_p_value"] == "0.06"
    assert adjusted["attempt-c"]["holm_adjusted_p_value"] == "0.06"
    assert adjusted["attempt-c"]["reject_null"] is False
    assert holm_step_down(
        {"attempt-boundary": "0.05"}, Decimal("0.05")
    )["attempt-boundary"]["reject_null"] is True


def test_holm_family_records_all_attempts_and_verifies_sample_binding():
    policy = make_policy()
    attempt_ids = ["attempt-a", "attempt-b"]
    initial = []
    samples = {}
    for attempt_id, trial_id in zip(attempt_ids, ("trial-a", "trial-b")):
        sample = make_sample(policy, candidate_id=trial_id)
        samples[attempt_id] = sample
        initial.append(
            paired_block_bootstrap(
                policy,
                sample,
                block_length=2,
                replicates=80,
                random_seed=42,
                trial_id=trial_id,
                attempt_id=attempt_id,
                family_id="family-1",
                family_attempt_ids=attempt_ids,
            )
        )

    family = apply_holm_correction(
        policy,
        initial,
        family_id="family-1",
        family_attempt_ids=attempt_ids,
    )
    assert family["status"] == "ADJUSTED"
    assert family["family_size"] == 2
    assert family["observed_attempt_ids"] == sorted(attempt_ids)
    assert len(family["results"]) == 2
    for result in family["results"]:
        assert result["complete_trial_family"] is True
        assert result["family_fingerprint"] == family["family_fingerprint"]
        assert verify_holm_evidence(
            policy,
            samples[result["attempt_id"]],
            result,
            family,
        ) is None

    tampered_sample = deepcopy(samples["attempt-a"])
    tampered_sample["windows"][0]["observations"][0]["candidate_value"] = "0.99"
    assert (
        verify_holm_evidence(
            policy,
            tampered_sample,
            family["results"][0],
            family,
        )
        == "STATISTICAL_SAMPLE_FINGERPRINT_MISMATCH"
    )

    tampered_result = deepcopy(family["results"][0])
    tampered_result["confidence_interval_lower"] = "-1"
    assert (
        verify_holm_evidence(
            policy,
            samples[tampered_result["attempt_id"]],
            tampered_result,
            family,
        )
        == "STATISTICAL_RESULT_FINGERPRINT_MISMATCH"
    )


def test_missing_attempt_makes_holm_family_insufficient():
    policy = make_policy()
    sample = make_sample(policy)
    initial = run_inference(
        policy,
        sample,
        attempt_id="attempt-a",
        family_attempt_ids=["attempt-a", "attempt-b"],
    )

    family = apply_holm_correction(
        policy,
        [initial],
        family_id="family-1",
        family_attempt_ids=["attempt-a", "attempt-b"],
    )

    assert family["status"] == "INSUFFICIENT"
    assert family["complete_trial_family"] is False
    assert family["reasons"] == ["HOLM_FAMILY_ATTEMPT_SET_INCOMPLETE"]
    assert family["observed_attempt_ids"] == ["attempt-a"]


def test_holm_rejects_mixed_endpoints_within_a_comparison_family():
    policy = make_policy()
    attempt_ids = ["attempt-a", "attempt-b"]
    first_sample = make_sample(policy, candidate_id="trial-a")
    second_sample = make_sample(policy, candidate_id="trial-b")
    second_sample["metric_id"] = "different_metric"
    results = [
        paired_block_bootstrap(
            policy,
            sample,
            block_length=2,
            replicates=80,
            random_seed=42,
            trial_id=sample["candidate_id"],
            attempt_id=attempt_id,
            family_id="family-1",
            family_attempt_ids=attempt_ids,
        )
        for sample, attempt_id in zip(
            (first_sample, second_sample), attempt_ids
        )
    ]

    with pytest.raises(PolicyContractError, match="same endpoint"):
        apply_holm_correction(
            policy,
            results,
            family_id="family-1",
            family_attempt_ids=attempt_ids,
        )


def test_zero_variation_and_zero_effect_are_finite_but_not_superior():
    policy = make_policy()
    sample = make_sample(
        policy,
        candidate_value="0.01",
        baseline_value="0.01",
    )
    result = run_inference(policy, sample)

    assert result["status"] == "COMPUTED"
    assert result["point_estimate"] == "0"
    assert result["confidence_interval_lower"] == "0"
    assert result["one_sided_p_value"] == "1"


def _b44b_equity_curve(values):
    from datetime import datetime, timedelta, timezone
    from decimal import Decimal as D

    start = datetime(2026, 1, 1, 23, tzinfo=timezone.utc)

    return [
        {
            "sequence": index,
            "timestamp": (
                start + timedelta(days=index)
            ).isoformat(),
            "observation": "BAR_CLOSE",
            "closed_trade_count": 0,
            "realized_balance": D("10000"),
            "unrealized_net_pnl": D(value) - D("10000"),
            "equity": D(value),
        }
        for index, value in enumerate(values)
    ]


def test_b44b_daily_net_equity_returns():
    from decimal import Decimal as D
    from Core.oos_statistical_inference import (
        calculate_observed_daily_net_returns,
    )

    curve = _b44b_equity_curve([
        "10000", "10100", "10100", "9999"
    ])

    result = calculate_observed_daily_net_returns(curve)

    assert result["status"] == "PRELIMINARY"
    assert result["session_completeness_verified"] is False
    assert result["initial_observed_equity"] == D("10000")
    assert result["final_observed_equity"] == D("9999")

    rows = result["observations"]

    assert [row["net_return"] for row in rows] == [
        D("0.01"), D("0"), D("-0.01")
    ]

    assert all(
        row["cash_no_trade_return"] == D("0")
        for row in rows
    )

    assert sum(
        row["net_equity_change"] for row in rows
    ) == D("-1")

    assert result["execution_authorized"] is False
    assert result["promotion_authorized"] is False


def test_b44b_missing_day_not_zero_filled():
    from Core.oos_statistical_inference import (
        calculate_observed_daily_net_returns,
    )

    curve = _b44b_equity_curve(["10000", "10100", "10200"])
    curve.pop(1)
    curve[1]["sequence"] = 1

    with pytest.raises(ValueError, match="CALENDAR_GAP"):
        calculate_observed_daily_net_returns(curve)


@pytest.mark.parametrize("case", [
    "tampered_equity",
    "invalid_sequence",
    "naive_timestamp",
    "reversed_time",
    "nonfinite_equity",
    "empty",
    "single_day",
])
def test_b44b_invalid_equity_rejected(case):
    from decimal import Decimal as D
    from Core.oos_statistical_inference import (
        calculate_observed_daily_net_returns,
    )

    curve = _b44b_equity_curve(["10000", "10100"])

    if case == "tampered_equity":
        curve[1]["equity"] = D("99999")
    elif case == "invalid_sequence":
        curve[1]["sequence"] = 5
    elif case == "naive_timestamp":
        curve[1]["timestamp"] = "2026-01-02T23:00:00"
    elif case == "reversed_time":
        curve[1]["timestamp"] = "2025-12-31T23:00:00+00:00"
    elif case == "nonfinite_equity":
        curve[1]["equity"] = D("NaN")
    elif case == "empty":
        curve = []
    elif case == "single_day":
        curve = curve[:1]

    with pytest.raises(ValueError):
        calculate_observed_daily_net_returns(curve)


def test_b44b_last_observation_of_day_is_used():
    from decimal import Decimal as D
    from Core.oos_statistical_inference import (
        calculate_observed_daily_net_returns,
    )

    curve = _b44b_equity_curve(["10000", "10100"])
    earlier = dict(curve[1])
    earlier["timestamp"] = "2026-01-02T12:00:00+00:00"
    earlier["equity"] = D("10200")
    earlier["unrealized_net_pnl"] = D("200")

    curve.insert(1, earlier)
    curve[2]["sequence"] = 2

    result = calculate_observed_daily_net_returns(curve)

    assert len(result["observations"]) == 1
    assert result["observations"][0]["net_return"] == D("0.01")


@pytest.mark.parametrize("case", [
    "complete",
    "weekend",
    "missing",
    "unexpected",
    "duplicate_marks",
    "missing_timezone",
    "duplicate_schedule",
    "reversed_schedule",
    "reversed_observations",
    "empty_schedule",
])
def test_b44b2_expected_equity_coverage(case):
    from Core.oos_statistical_inference import (
        assess_expected_equity_coverage,
    )

    friday = "2026-01-02T23:00:00+00:00"
    saturday = "2026-01-03T23:00:00+00:00"
    monday = "2026-01-05T23:00:00+00:00"

    expected = [friday, monday]
    observed = [friday, monday]
    invalid = False
    status = "MATCHED"

    if case == "complete":
        expected = [friday, saturday]
        observed = expected[:]
    elif case == "missing":
        observed = [friday]
        status = "INCOMPLETE"
    elif case == "unexpected":
        observed = [friday, saturday, monday]
        status = "INCOMPLETE"
    elif case == "duplicate_marks":
        observed = [friday, friday, monday]
    elif case == "missing_timezone":
        observed = ["2026-01-02T23:00:00", monday]
        invalid = True
    elif case == "duplicate_schedule":
        expected = [friday, friday, monday]
        invalid = True
    elif case == "reversed_schedule":
        expected.reverse()
        invalid = True
    elif case == "reversed_observations":
        observed.reverse()
        invalid = True
    elif case == "empty_schedule":
        expected = []
        invalid = True

    curve = [{"timestamp": at} for at in observed]

    if invalid:
        with pytest.raises(ValueError):
            assess_expected_equity_coverage(curve, expected)
        return

    result = assess_expected_equity_coverage(curve, expected)

    assert result["status"] == status
    assert result["schedule_authenticated"] is False
    assert result["execution_authorized"] is False
    assert result["promotion_authorized"] is False

    if case == "missing":
        assert result["missing_timestamps"] == [monday]
    elif case == "unexpected":
        assert result["unexpected_timestamps"] == [saturday]
    else:
        assert result["missing_timestamps"] == []
        assert result["unexpected_timestamps"] == []


@pytest.mark.parametrize("case", [
    "weekend",
    "continuous",
    "missing_bar",
    "unexpected_bar",
    "missing_day",
    "empty_schedule",
])
def test_b44b23_calendar_return_integration(case):
    from decimal import Decimal as D
    from Core.oos_statistical_inference import (
        calculate_observed_daily_net_returns,
    )

    curve = _b44b_equity_curve(["10000", "10100"])
    curve[0]["timestamp"] = "2026-01-02T23:00:00+00:00"
    curve[1]["timestamp"] = "2026-01-05T23:00:00+00:00"

    expected = [row["timestamp"] for row in curve]
    invalid = False

    if case == "continuous":
        curve[1]["timestamp"] = "2026-01-03T23:00:00+00:00"
        expected = [row["timestamp"] for row in curve]
    elif case == "missing_bar":
        expected.insert(1, "2026-01-05T22:00:00+00:00")
        invalid = True
    elif case == "unexpected_bar":
        expected = expected[:1]
        invalid = True
    elif case == "missing_day":
        expected.insert(1, "2026-01-03T23:00:00+00:00")
        invalid = True
    elif case == "empty_schedule":
        expected = []
        invalid = True

    if invalid:
        with pytest.raises(ValueError):
            calculate_observed_daily_net_returns(
                curve, expected_timestamps=expected
            )
        return

    result = calculate_observed_daily_net_returns(
        curve, expected_timestamps=expected
    )

    assert result["status"] == "PRELIMINARY"
    assert result["schedule_coverage"]["status"] == "MATCHED"
    assert len(result["observations"]) == 1
    assert result["observations"][0]["net_return"] == D("0.01")
    assert result["session_completeness_verified"] is False
    assert result["execution_authorized"] is False
    assert result["promotion_authorized"] is False


@pytest.mark.parametrize("case", [
    "profit", "loss", "flat", "boundary",
    "duplicate", "invalid_kind", "invalid_count",
    "missing_terminal",
])
def test_b44b3_cash_paired_window(case):
    from Core.oos_statistical_inference import (
        build_preliminary_cash_paired_window,
    )

    final = {"loss": "9900", "flat": "10000"}.get(
        case, "10100"
    )
    curve = _b44b_equity_curve(["10000", final])
    expected = [row["timestamp"] for row in curve]
    invalid = case in {
        "duplicate", "invalid_kind",
        "invalid_count", "missing_terminal",
    }

    if case in {"boundary", "duplicate"}:
        extra = dict(curve[0])
        if case == "boundary":
            extra["observation"] = "BACKTEST_START"
        curve.insert(0, extra)
    elif case == "invalid_kind":
        curve[0]["observation"] = "UNKNOWN"
    elif case == "invalid_count":
        curve[1]["closed_trade_count"] = -1
    elif case == "missing_terminal":
        curve[1]["observation"] = "UTC_DAY_OPEN"

    for index, row in enumerate(curve):
        row["sequence"] = index

    if invalid:
        with pytest.raises(ValueError):
            build_preliminary_cash_paired_window(
                window_id="window-1",
                equity_curve=curve,
                expected_timestamps=expected,
            )
        return

    result = build_preliminary_cash_paired_window(
        window_id="window-1",
        equity_curve=curve,
        expected_timestamps=expected,
    )

    assert result["window_id"] == "window-1"
    assert result["trade_count"] == 0
    assert len(result["observations"]) == 1

    observation = result["observations"][0]
    assert observation["baseline_value"] == "0"
    assert observation["candidate_value"] == {
        "loss": "-0.01", "flat": "0"
    }.get(case, "0.01")


@pytest.mark.parametrize("case", [
    "complete", "overlap", "capital_gap",
    "duplicate_window", "empty_windows",
    "missing_coverage", "bootstrap",
])
def test_b44b33_synthetic_paired_sample(case):
    from Core.oos_statistical_inference import (
        build_synthetic_cash_paired_sample,
    )

    policy = make_policy()
    windows = []

    for index in range(5):
        curve = _b44b_equity_curve(
            ["10000", "10100", "10000"]
        )
        for offset, row in enumerate(curve):
            at = datetime(
                2026, 1, 1, 23, tzinfo=timezone.utc
            ) + timedelta(days=index * 3 + offset)
            row["timestamp"] = at.isoformat()

        windows.append({
            "window_id": f"window-{index}",
            "equity_curve": curve,
            "expected_timestamps": [
                row["timestamp"] for row in curve
            ],
        })

    if case == "overlap":
        windows[1]["equity_curve"][0]["timestamp"] = (
            windows[0]["equity_curve"][-1]["timestamp"]
        )
        windows[1]["expected_timestamps"][0] = (
            windows[1]["equity_curve"][0]["timestamp"]
        )
    elif case == "capital_gap":
        row = windows[1]["equity_curve"][0]
        row["equity"] += Decimal("100")
        row["unrealized_net_pnl"] += Decimal("100")
    elif case == "duplicate_window":
        windows[1]["window_id"] = windows[0]["window_id"]
    elif case == "empty_windows":
        windows = []
    elif case == "missing_coverage":
        windows[0]["expected_timestamps"].pop()

    if case not in {"complete", "bootstrap"}:
        with pytest.raises(ValueError):
            build_synthetic_cash_paired_sample(
                policy, candidate_id="trial-b44",
                windows=windows,
            )
        return

    sample = build_synthetic_cash_paired_sample(
        policy, candidate_id="trial-b44",
        windows=windows,
    )

    assert sample["evidence_origin"] == "SYNTHETIC"
    assert sample["baseline_id"] == "CASH_NO_TRADE"
    assert sample["policy_fingerprint"] == policy.fingerprint
    assert len(sample["windows"]) == 5
    assert sum(
        len(window["observations"])
        for window in sample["windows"]
    ) == 10

    if case == "bootstrap":
        result = run_inference(policy, sample)
        assert result["status"] == "INSUFFICIENT"
        assert result["total_trade_count"] == 0
        assert result["observation_count"] == 10
        assert "TOTAL_TRADE_FLOOR_NOT_MET" in result["reasons"]
        assert result["evidence_origin"] == "SYNTHETIC"


@pytest.mark.parametrize("case", [
    "valid", "tampered_ledger",
    "wrong_capital", "missing_coverage",
])
def test_b44b4_economic_window_reconciliation(case):
    from decimal import Decimal as D
    from Core.backtest_engine import BacktestEngine
    from Core.oos_statistical_inference import (
        reconcile_paired_walk_forward_window,
    )
    from Tests.test_backtest_quantitative_cycle import (
        _overnight_equity_fixture,
    )

    index, data, Analysis, sizing, economics = (
        _overnight_equity_fixture()
    )

    result = BacktestEngine().run_quantitative_backtest(
        data=data,
        symbol="TESTUSD",
        analysis=Analysis(),
        initial_capital=D("10000"),
        account_currency="USD",
        sizing_provider=sizing,
        economic_inputs_provider=economics,
    )

    assert result["quantitative_status"] == "COMPLETED"

    window = {
        "cycle": 1,
        "initial_capital": D("10000"),
        "integrity_valid": True,
        "result": result,
    }

    expected = [at.isoformat() for at in index[100:]]

    if case == "tampered_ledger":
        result["economic_validation"]["cost_ledger"][0]["net_pnl"] = "999999"
    elif case == "wrong_capital":
        window["initial_capital"] = D("9999")
    elif case == "missing_coverage":
        expected.pop()

    if case != "valid":
        with pytest.raises(ValueError):
            reconcile_paired_walk_forward_window(
                window=window,
                expected_timestamps=expected,
            )
        return

    paired = reconcile_paired_walk_forward_window(
        window=window,
        expected_timestamps=expected,
    )

    assert paired["status"] == "PRELIMINARY"
    assert paired["economic_integrity_verified"] is True
    assert paired["ledger_trade_count"] == 1
    assert paired["window"]["trade_count"] == 1

    observations = paired["window"]["observations"]
    assert len(observations) == 1
    assert observations[0]["baseline_value"] == "0"
    assert D(observations[0]["candidate_value"]) < 0

    assert paired["schedule_authenticated"] is False
    assert paired["execution_authorized"] is False
    assert paired["promotion_authorized"] is False


@pytest.mark.parametrize("case", [
    "invalid_report", "incomplete_report",
    "unsafe_report", "invalid_schedules",
])
def test_b44b43_reject_invalid_walk_forward_report(case):
    from Core.oos_statistical_inference import (
        reconcile_paired_walk_forward_report,
    )

    report = {
        "evaluation_mode": "WALK_FORWARD",
        "status": "COMPLETED",
        "promotion_authorized": False,
        "execution_authorized": False,
        "operational_gate": "BLOCKED",
        "historical_evidence_gate": {
            "status": "BLOCKED",
            "reason": "AUTHENTICATED_HISTORICAL_SOURCE_NOT_CONFIGURED",
            "execution_authorized": False,
            "promotion_authorized": False,
        },
        "planned_windows": 2,
        "processed_windows": 0,
        "windows": [],
    }

    schedules = {}

    if case == "invalid_report":
        report = None
    elif case == "incomplete_report":
        report["status"] = "NOT_VALIDATED"
    elif case == "unsafe_report":
        report["execution_authorized"] = True
    elif case == "invalid_schedules":
        schedules = {True: []}

    with pytest.raises(ValueError):
        reconcile_paired_walk_forward_report(
            report=report,
            expected_schedules=schedules,
        )


@pytest.mark.parametrize("case", [
    "valid", "missing_schedule", "extra_schedule",
    "boolean_key", "missing_bar", "tampered_ledger",
])
def test_b44b43_real_walk_forward_integration(case):
    from dataclasses import replace
    from decimal import Decimal as D
    import pandas as pd

    from Tests.test_backtest_quantitative_cycle import (
        _overnight_equity_fixture,
    )
    from Core.strategy_evaluation_protocol import (
        run_walk_forward, aggregate_walk_forward,
    )
    from Core.oos_statistical_inference import (
        reconcile_paired_walk_forward_report,
    )

    index, data, Analysis, sizing, economics = (
        _overnight_equity_fixture()
    )

    earlier = data.iloc[[0] * 100].copy()
    earlier.index = pd.date_range(
        end=index[0] - pd.Timedelta(minutes=1),
        periods=100, freq="min",
    )

    second = data.iloc[100:].copy()
    second.index = second.index + pd.Timedelta(days=1)

    complete = pd.concat([earlier, data, second])

    def extend_evidence(proof):
        return replace(
            proof,
            valid_from=complete.index[0],
            valid_until=complete.index[-1]
                + pd.Timedelta(minutes=1),
        )

    def extended_sizing(trade, at):
        inputs = sizing(trade, at)
        terms = inputs["instrument"]
        inputs["instrument"] = replace(
            terms, evidence=extend_evidence(terms.evidence)
        )
        inputs["cost_evidence"] = extend_evidence(
            inputs["cost_evidence"]
        )
        return inputs

    def extended_economics(trade):
        inputs = economics(trade)
        terms = inputs.instrument
        return replace(
            inputs,
            instrument=replace(
                terms, evidence=extend_evidence(terms.evidence)
            ),
        )

    report = run_walk_forward(
        data=complete,
        symbol="TESTUSD",
        selection_bars=200,
        evaluation_bars=4,
        strategy_selector=lambda data: {
            "EMA_FAST": 12, "EMA_SLOW": 26
        },
        analysis_factory=lambda parameters: Analysis(),
        initial_capital=D("10000"),
        account_currency="USD",
        sizing_provider=extended_sizing,
        economic_inputs_provider=extended_economics,
    )

    assert report["status"] == "COMPLETED", report["reason"]
    assert report["processed_windows"] == 2

    aggregate = aggregate_walk_forward(report)
    assert aggregate is not None
    assert aggregate["total_trades"] == 2

    schedules = {
        1: [at.isoformat() for at in index[100:]],
        2: [at.isoformat() for at in second.index],
    }

    if case == "missing_schedule":
        del schedules[2]
    elif case == "extra_schedule":
        schedules[3] = schedules[2]
    elif case == "boolean_key":
        schedules[True] = schedules.pop(1)
    elif case == "missing_bar":
        schedules[2].pop()
    elif case == "tampered_ledger":
        ledger = report["windows"][1]["result"][
            "economic_validation"
        ]["cost_ledger"]
        ledger[0]["net_pnl"] = "999999"

    if case != "valid":
        with pytest.raises(ValueError):
            reconcile_paired_walk_forward_report(
                report=report,
                expected_schedules=schedules,
            )
        return

    result = reconcile_paired_walk_forward_report(
        report=report,
        expected_schedules=schedules,
    )

    assert result["status"] == "PRELIMINARY"
    assert result["economic_integrity_verified"] is True
    assert result["total_trade_count"] == 2
    assert result["observation_count"] == 2
    assert len(result["windows"]) == 2
    assert result["initial_capital"] == D("10000")
    assert result["final_capital"] == report["final_capital"]

    for window in result["windows"]:
        assert window["trade_count"] == 1
        assert window["observations"][0]["baseline_value"] == "0"
        assert D(window["observations"][0]["candidate_value"]) < 0

    assert result["schedule_authenticated"] is False
    assert result["interwindow_return_coverage_verified"] is False
    assert result["execution_authorized"] is False
    assert result["promotion_authorized"] is False


    from Core.oos_statistical_inference import (
        reconcile_walk_forward_return_coverage,
    )

    coverage = reconcile_walk_forward_return_coverage(
        report=report,
        expected_schedules=schedules,
    )

    assert coverage["status"] == "PRELIMINARY"
    assert coverage["window_count"] == 2
    assert coverage["total_trade_count"] == 2
    assert coverage["paired_report"] == result
    assert coverage["initial_intervals_net_change"] < 0

    assert (
        coverage["initial_intervals_net_change"]
        + coverage["subsequent_intervals_net_change"]
        == coverage["total_net_change"]
    )

    assert coverage["total_net_change"] == (
        report["final_capital"] - report["initial_capital"]
    )

    assert len(coverage["window_reconciliations"]) == 2

    assert coverage["monetary_change_reconciled"] is True

    for key in (
        "initial_intervals_full_day_verified",
        "interwindow_return_coverage_verified",
        "statistical_inclusion_authorized",
        "schedule_authenticated",
        "execution_authorized",
        "promotion_authorized",
    ):
        assert coverage[key] is False


@pytest.mark.parametrize("case", [
    "valid", "wrong_capital",
    "missing_coverage", "tampered_equity",
    "unsafe_window",
])
def test_b44b5_initial_return_reconciliation(case):
    from decimal import Decimal as D
    from Core.backtest_engine import BacktestEngine
    from Core.oos_statistical_inference import (
        reconcile_window_initial_return,
    )
    from Tests.test_backtest_quantitative_cycle import (
        _overnight_equity_fixture,
    )

    index, data, Analysis, sizing, economics = (
        _overnight_equity_fixture()
    )

    result = BacktestEngine().run_quantitative_backtest(
        data=data,
        symbol="TESTUSD",
        analysis=Analysis(),
        initial_capital=D("10000"),
        account_currency="USD",
        sizing_provider=sizing,
        economic_inputs_provider=economics,
    )

    assert result["quantitative_status"] == "COMPLETED"

    window = {
        "cycle": 1,
        "initial_capital": D("10000"),
        "integrity_valid": True,
        "result": result,
    }

    expected = [at.isoformat() for at in index[100:]]

    if case == "wrong_capital":
        window["initial_capital"] = D("9999")
    elif case == "missing_coverage":
        expected.pop()
    elif case == "tampered_equity":
        result["mark_to_market"]["equity_curve"][1][
            "equity"
        ] += D("1")
    elif case == "unsafe_window":
        window["integrity_valid"] = False

    if case != "valid":
        with pytest.raises(ValueError):
            reconcile_window_initial_return(
                window=window,
                expected_timestamps=expected,
            )
        return

    recovered = reconcile_window_initial_return(
        window=window,
        expected_timestamps=expected,
    )

    assert recovered["status"] == "PRELIMINARY"
    assert recovered["window_id"] == "window-1"
    assert recovered["initial_capital"] == D("10000")
    assert recovered["final_capital"] == result["monetary_balance"]

    assert recovered["initial_interval_net_change"] < 0

    assert recovered["initial_interval_net_return"] == (
        recovered["initial_interval_net_change"]
        / recovered["initial_capital"]
    )

    assert (
        recovered["initial_interval_net_change"]
        + recovered["subsequent_net_change"]
        == recovered["total_net_change"]
    )

    assert recovered["total_net_change"] == (
        result["monetary_balance"] - D("10000")
    )

    assert recovered["monetary_change_reconciled"] is True
    assert recovered["initial_interval_full_day_verified"] is False
    assert recovered["statistical_inclusion_authorized"] is False
    assert recovered["schedule_authenticated"] is False
    assert recovered["execution_authorized"] is False
    assert recovered["promotion_authorized"] is False
