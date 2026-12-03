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
