"""Reproducible paired inference over net values already produced upstream.

This module does not calculate PnL or costs; callers must build its paired
observations from economically reconciled outputs and an explicit baseline.
"""

import hashlib
import json
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext

from Core.scientific_validation_policy import (
    PolicyContractError,
    ScientificValidationPolicy,
)


INFERENCE_SCHEMA_VERSION = 1
ENGINE_ID = "PHX_PAIRED_MOVING_BLOCK_BOOTSTRAP_SHA256_V1"
STATISTIC_ID = "ARITHMETIC_MEAN_PAIRED_DIFFERENCE"
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_DECIMAL_RE = re.compile(r"^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$")
_SAMPLE_FIELDS = {
    "policy_fingerprint",
    "profile_id",
    "baseline_id",
    "candidate_id",
    "statistic_id",
    "metric_id",
    "measurement_unit",
    "observation_unit",
    "evidence_origin",
    "windows",
}
_WINDOW_FIELDS = {"window_id", "trade_count", "observations"}
_OBSERVATION_FIELDS = {
    "observation_id",
    "timestamp",
    "candidate_value",
    "baseline_value",
}


def _canonical_json(value):
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def _sha256(value):
    return hashlib.sha256(_canonical_json(value)).hexdigest()


def _seal_result(result):
    sealed = dict(result)
    sealed.pop("result_fingerprint", None)
    sealed["result_fingerprint"] = _sha256(sealed)
    return sealed


def _decimal(value, name):
    if not isinstance(value, str) or not _DECIMAL_RE.fullmatch(value):
        raise PolicyContractError(f"{name} must be a finite decimal string")
    try:
        parsed = Decimal(value)
    except InvalidOperation as error:
        raise PolicyContractError(f"{name} must be a finite decimal string") from error
    if not parsed.is_finite():
        raise PolicyContractError(f"{name} must be finite")
    return parsed


def _decimal_text(value):
    if value == 0:
        return "0"
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _required_id(value, name):
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        raise PolicyContractError(f"{name} must be a canonical non-empty identifier")
    return value


def _utc_timestamp(value, name):
    if not isinstance(value, str):
        raise PolicyContractError(f"{name} must be an ISO timestamp with timezone")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise PolicyContractError(f"{name} must be an ISO timestamp with timezone") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise PolicyContractError(f"{name} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _normalize_sample(policy, sample, trial_id):
    if not isinstance(sample, dict) or set(sample) != _SAMPLE_FIELDS:
        raise PolicyContractError("Sample fields do not match inference schema")
    if sample["policy_fingerprint"] != policy.fingerprint:
        raise PolicyContractError("Sample policy fingerprint mismatch")
    if sample["profile_id"] != policy.profile_id:
        raise PolicyContractError("Sample profile mismatch")
    if (
        not isinstance(sample["baseline_id"], str)
        or not sample["baseline_id"].strip()
        or sample["baseline_id"] != sample["baseline_id"].strip()
    ):
        raise PolicyContractError("Sample baseline_id must be explicit")
    if policy.baseline_id is not None and sample["baseline_id"] != policy.baseline_id:
        raise PolicyContractError("Sample baseline does not match policy")
    if sample["candidate_id"] != trial_id:
        raise PolicyContractError("Sample candidate_id does not match trial_id")
    for key in ("metric_id", "measurement_unit"):
        if not isinstance(sample[key], str) or not sample[key].strip():
            raise PolicyContractError(f"Sample {key} must be explicit")
    if sample["statistic_id"] != STATISTIC_ID:
        raise PolicyContractError("Sample statistic_id is unsupported or not explicit")
    if not isinstance(sample["observation_unit"], str) or not sample["observation_unit"].strip():
        raise PolicyContractError("Sample observation_unit must be explicit")
    if (
        not isinstance(sample["evidence_origin"], str)
        or sample["evidence_origin"]
        not in {"SYNTHETIC", "AUTHENTICATED_HISTORICAL"}
    ):
        raise PolicyContractError("Sample evidence_origin is unsupported")
    windows = sample["windows"]
    if not isinstance(windows, list):
        raise PolicyContractError("Sample windows must be an ordered list")

    normalized_windows = []
    seen_windows = set()
    seen_observations = set()
    previous_timestamp = None
    total_trade_count = 0
    total_observation_count = 0
    for window in windows:
        if not isinstance(window, dict) or set(window) != _WINDOW_FIELDS:
            raise PolicyContractError("Window fields do not match inference schema")
        window_id = _required_id(window["window_id"], "window_id")
        if window_id in seen_windows:
            raise PolicyContractError("Window identifiers must be unique")
        seen_windows.add(window_id)
        trade_count = window["trade_count"]
        if type(trade_count) is not int or trade_count < 0:
            raise PolicyContractError("window trade_count must be a non-negative integer")
        observations = window["observations"]
        if not isinstance(observations, list):
            raise PolicyContractError("Window observations must be an ordered list")

        normalized_observations = []
        for observation in observations:
            if not isinstance(observation, dict) or set(observation) != _OBSERVATION_FIELDS:
                raise PolicyContractError("Observation fields do not match inference schema")
            observation_id = _required_id(
                observation["observation_id"], "observation_id"
            )
            if observation_id in seen_observations:
                raise PolicyContractError("Observation identifiers must be unique")
            seen_observations.add(observation_id)
            timestamp = _utc_timestamp(
                observation["timestamp"], "observation timestamp"
            )
            if previous_timestamp is not None and timestamp <= previous_timestamp:
                raise PolicyContractError(
                    "Paired observations must be strictly chronological and non-overlapping"
                )
            previous_timestamp = timestamp
            candidate_value = _decimal(
                observation["candidate_value"], "candidate_value"
            )
            baseline_value = _decimal(
                observation["baseline_value"], "baseline_value"
            )
            with localcontext() as context:
                context.prec = (
                    len(observation["candidate_value"])
                    + len(observation["baseline_value"])
                    + 4
                )
                difference = candidate_value - baseline_value
            normalized_observations.append(
                {
                    "observation_id": observation_id,
                    "timestamp": timestamp.isoformat(timespec="microseconds"),
                    "candidate_value": _decimal_text(candidate_value),
                    "baseline_value": _decimal_text(baseline_value),
                    "_difference": difference,
                }
            )
        normalized_windows.append(
            {
                "window_id": window_id,
                "trade_count": trade_count,
                "observations": normalized_observations,
            }
        )
        total_trade_count += trade_count
        total_observation_count += len(normalized_observations)

    fingerprint_payload = {
        "schema_version": INFERENCE_SCHEMA_VERSION,
        "policy_fingerprint": policy.fingerprint,
        "profile_id": policy.profile_id,
        "baseline_id": sample["baseline_id"],
        "candidate_id": sample["candidate_id"],
        "statistic_id": sample["statistic_id"],
        "metric_id": sample["metric_id"].strip(),
        "measurement_unit": sample["measurement_unit"].strip(),
        "observation_unit": sample["observation_unit"].strip(),
        "evidence_origin": sample["evidence_origin"],
        "windows": [
            {
                "window_id": window["window_id"],
                "trade_count": window["trade_count"],
                "observations": [
                    {
                        "observation_id": observation["observation_id"],
                        "timestamp": observation["timestamp"],
                        "candidate_value": observation["candidate_value"],
                        "baseline_value": observation["baseline_value"],
                    }
                    for observation in window["observations"]
                ],
            }
            for window in normalized_windows
        ],
    }
    return {
        "normalized_windows": normalized_windows,
        "total_trade_count": total_trade_count,
        "total_observation_count": total_observation_count,
        "window_trade_counts": [
            window["trade_count"] for window in normalized_windows
        ],
        "sample_fingerprint": _sha256(fingerprint_payload),
        "fingerprint_payload": fingerprint_payload,
    }


def _draw_index(seed, attempt_id, replicate, window_id, block_number, upper_bound):
    counter = 0
    limit = (1 << 256) - ((1 << 256) % upper_bound)
    seed_text = str(seed)
    while True:
        material = (
            f"{seed_text}\0{attempt_id}\0{replicate}\0{window_id}\0"
            f"{block_number}\0{counter}"
        ).encode("utf-8")
        value = int.from_bytes(hashlib.sha256(material).digest(), "big")
        if value < limit:
            return value % upper_bound
        counter += 1


def _required_arithmetic_precision(values, count):
    if not values:
        return 50
    smallest_exponent = min(value.as_tuple().exponent for value in values)
    largest_adjusted = max(
        (value.adjusted() for value in values if value != 0),
        default=0,
    )
    integer_places = max(largest_adjusted + 1, 1)
    return max(50, integer_places - smallest_exponent + len(str(count)) + 4)


def paired_block_bootstrap(
    policy: ScientificValidationPolicy,
    sample,
    *,
    block_length,
    replicates,
    random_seed,
    trial_id,
    attempt_id,
    family_id,
    family_attempt_ids,
):
    """Compute one-sided paired moving-block inference with explicit run inputs."""
    if not isinstance(policy, ScientificValidationPolicy):
        raise PolicyContractError("policy must be a ScientificValidationPolicy")
    for value, name in (
        (block_length, "block_length"),
        (replicates, "replicates"),
        (random_seed, "random_seed"),
    ):
        if type(value) is not int or value < (0 if name == "random_seed" else 1):
            raise PolicyContractError(f"{name} must be an explicit valid integer")
    if policy.bootstrap_block_length is not None and block_length != policy.bootstrap_block_length:
        raise PolicyContractError("Run block_length differs from policy")

    trial_id = _required_id(trial_id, "trial_id")
    attempt_id = _required_id(attempt_id, "attempt_id")
    family_id = _required_id(family_id, "family_id")
    if not isinstance(family_attempt_ids, (list, tuple)) or not family_attempt_ids:
        raise PolicyContractError("family_attempt_ids must explicitly list the full family")
    family_attempt_ids = [
        _required_id(value, "family_attempt_id") for value in family_attempt_ids
    ]
    if len(set(family_attempt_ids)) != len(family_attempt_ids):
        raise PolicyContractError("family_attempt_ids must be unique")
    if attempt_id not in family_attempt_ids:
        raise PolicyContractError("attempt_id must belong to family_attempt_ids")

    normalized = _normalize_sample(policy, sample, trial_id)
    windows = normalized["normalized_windows"]
    reasons = []
    if normalized["total_trade_count"] < policy.minimum_total_trades:
        reasons.append("TOTAL_TRADE_FLOOR_NOT_MET")
    if len(windows) < policy.minimum_windows:
        reasons.append("WINDOW_FLOOR_NOT_MET")
    if any(
        count < policy.minimum_trades_per_window
        for count in normalized["window_trade_counts"]
    ):
        reasons.append("PER_WINDOW_TRADE_FLOOR_NOT_MET")
    if any(not window["observations"] for window in windows):
        reasons.append("PAIRED_OBSERVATIONS_MISSING")
    if any(len(window["observations"]) < block_length for window in windows):
        reasons.append("BLOCK_LENGTH_EXCEEDS_WINDOW_OBSERVATIONS")

    differences = [
        observation["_difference"]
        for window in windows
        for observation in window["observations"]
    ]
    arithmetic_precision = _required_arithmetic_precision(
        differences, len(differences)
    )
    result = {
        "schema_version": INFERENCE_SCHEMA_VERSION,
        "engine": ENGINE_ID,
        "status": "INSUFFICIENT" if reasons else "COMPUTED",
        "reasons": reasons,
        "method": "BLOCK_BOOTSTRAP",
        "resampling_method": "STRATIFIED_MOVING_PAIRED_BLOCKS_BY_WINDOW",
        "interval_method": "ONE_SIDED_PERCENTILE_LOWER_NEAREST_RANK",
        "statistic_id": sample["statistic_id"],
        "metric_id": sample["metric_id"].strip(),
        "measurement_unit": sample["measurement_unit"].strip(),
        "observation_unit": sample["observation_unit"].strip(),
        "evidence_origin": sample["evidence_origin"],
        "confidence": _decimal_text(policy.bootstrap_confidence),
        "holm_alpha": _decimal_text(policy.holm_alpha),
        "policy_fingerprint": policy.fingerprint,
        "profile_id": policy.profile_id,
        "baseline_id": sample["baseline_id"],
        "trial_id": trial_id,
        "attempt_id": attempt_id,
        "family_id": family_id,
        "family_attempt_ids": sorted(family_attempt_ids),
        "sample_fingerprint": normalized["sample_fingerprint"],
        "total_trade_count": normalized["total_trade_count"],
        "window_count": len(windows),
        "window_trade_counts": normalized["window_trade_counts"],
        "observation_count": normalized["total_observation_count"],
        "block_length": block_length,
        "replicates": replicates,
        "random_seed": random_seed,
        "random_generator": "SHA256_COUNTER_V1",
        "quantile_rank_rule": "ceil((1-confidence)*replicates)-1",
        "arithmetic_precision": arithmetic_precision,
        "point_estimate": None,
        "confidence_interval_lower": None,
        "one_sided_p_value": None,
        "holm_adjusted_p_value": None,
        "family_size": len(family_attempt_ids),
        "complete_trial_family": False,
        "family_fingerprint": None,
    }

    if not reasons:
        with localcontext() as context:
            context.prec = arithmetic_precision
            count = len(differences)
            estimate = sum(differences, Decimal("0")) / Decimal(count)
            difference_windows = [
                [
                    observation["_difference"]
                    for observation in window["observations"]
                ]
                for window in windows
            ]
            centered_windows = [
                [
                    observation["_difference"] - estimate
                    for observation in window["observations"]
                ]
                for window in windows
            ]
            bootstrap_means = []
            exceedances = 0
            for replicate in range(replicates):
                sampled_total = Decimal("0")
                sampled_centered_total = Decimal("0")
                for window, raw_values, centered_values in zip(
                    windows, difference_windows, centered_windows
                ):
                    target_count = len(centered_values)
                    sampled_count = 0
                    block_number = 0
                    while sampled_count < target_count:
                        start = _draw_index(
                            random_seed,
                            attempt_id,
                            replicate,
                            window["window_id"],
                            block_number,
                            len(centered_values) - block_length + 1,
                        )
                        take = min(block_length, target_count - sampled_count)
                        sampled_total += sum(
                            raw_values[start:start + take], Decimal("0")
                        )
                        sampled_centered_total += sum(
                            centered_values[start:start + take], Decimal("0")
                        )
                        sampled_count += take
                        block_number += 1
                bootstrap_statistic = sampled_total / Decimal(count)
                null_statistic = sampled_centered_total / Decimal(count)
                bootstrap_means.append(bootstrap_statistic)
                if null_statistic >= estimate:
                    exceedances += 1

            bootstrap_means.sort()
            tail_probability = Decimal("1") - policy.bootstrap_confidence
            rank = max(
                0,
                int(
                    (tail_probability * Decimal(replicates)).to_integral_value(
                        rounding="ROUND_CEILING"
                    )
                ) - 1,
            )
            result["point_estimate"] = _decimal_text(estimate)
            result["confidence_interval_lower"] = _decimal_text(
                bootstrap_means[rank]
            )
            result["one_sided_p_value"] = _decimal_text(
                Decimal(exceedances + 1) / Decimal(replicates + 1)
            )

    return _seal_result(result)


def holm_step_down(p_values, alpha):
    """Return Holm-adjusted p-values and decisions for an explicit family."""
    if not isinstance(p_values, dict) or not p_values:
        raise PolicyContractError("p_values must be a non-empty attempt mapping")
    if not isinstance(alpha, Decimal) or not alpha.is_finite() or not 0 < alpha < 1:
        raise PolicyContractError("alpha must be an explicit finite Decimal in (0, 1)")
    parsed = {}
    for attempt_id, value in p_values.items():
        attempt_id = _required_id(attempt_id, "attempt_id")
        p_value = _decimal(value, "p_value")
        if not Decimal("0") <= p_value <= Decimal("1"):
            raise PolicyContractError("p_value must be within [0, 1]")
        parsed[attempt_id] = p_value
    ordered = sorted(parsed, key=lambda key: (parsed[key], key))
    family_size = len(ordered)
    precision = max(
        50,
        max(len(value.as_tuple().digits) for value in parsed.values())
        + len(str(family_size))
        + 2,
    )
    with localcontext() as context:
        context.prec = precision
        running_max = Decimal("0")
        adjusted = {}
        for index, attempt_id in enumerate(ordered):
            candidate = min(
                Decimal("1"),
                Decimal(family_size - index) * parsed[attempt_id],
            )
            running_max = max(running_max, candidate)
            adjusted[attempt_id] = {
                "raw_p_value": _decimal_text(parsed[attempt_id]),
                "holm_adjusted_p_value": _decimal_text(running_max),
                "reject_null": running_max <= alpha,
            }
    return adjusted


def _family_core(policy_fingerprint, profile_id, family_id, family_attempt_ids, results):
    attempts = [
        {
            "attempt_id": result["attempt_id"],
            "trial_id": result["trial_id"],
            "source_result_fingerprint": result.get("source_result_fingerprint"),
            "one_sided_p_value": result.get("one_sided_p_value"),
            "holm_adjusted_p_value": result.get("holm_adjusted_p_value"),
            "sample_fingerprint": result["sample_fingerprint"],
            "statistic_id": result["statistic_id"],
            "metric_id": result["metric_id"],
            "measurement_unit": result["measurement_unit"],
            "observation_unit": result["observation_unit"],
            "baseline_id": result["baseline_id"],
            "evidence_origin": result["evidence_origin"],
            "block_length": result["block_length"],
            "replicates": result["replicates"],
            "random_seed": result["random_seed"],
            "arithmetic_precision": result["arithmetic_precision"],
            "status": result["status"],
        }
        for result in sorted(results, key=lambda item: item["attempt_id"])
    ]
    return {
        "schema_version": INFERENCE_SCHEMA_VERSION,
        "method": "HOLM_STEP_DOWN",
        "policy_fingerprint": policy_fingerprint,
        "profile_id": profile_id,
        "family_id": family_id,
        "family_attempt_ids": sorted(family_attempt_ids),
        "family_size": len(family_attempt_ids),
        "attempts": attempts,
    }


def apply_holm_correction(policy, results, *, family_id, family_attempt_ids):
    """Apply Holm to the complete, explicitly declared attempt family."""
    if not isinstance(policy, ScientificValidationPolicy):
        raise PolicyContractError("policy must be a ScientificValidationPolicy")
    family_id = _required_id(family_id, "family_id")
    if not isinstance(family_attempt_ids, (list, tuple)) or not family_attempt_ids:
        raise PolicyContractError("family_attempt_ids must explicitly list the full family")
    expected_ids = [_required_id(value, "family_attempt_id") for value in family_attempt_ids]
    if len(set(expected_ids)) != len(expected_ids):
        raise PolicyContractError("family_attempt_ids must be unique")
    if not isinstance(results, (list, tuple)):
        raise PolicyContractError("results must be a sequence")

    observed = {}
    for result in results:
        if not isinstance(result, dict):
            raise PolicyContractError("Every inference result must be a mapping")
        if not _verify_result_fingerprint(result):
            raise PolicyContractError("Inference result fingerprint mismatch")
        if (
            result.get("policy_fingerprint") != policy.fingerprint
            or result.get("profile_id") != policy.profile_id
            or result.get("family_id") != family_id
            or not isinstance(result.get("family_attempt_ids"), list)
            or any(
                not isinstance(item, str)
                for item in result.get("family_attempt_ids", [])
            )
            or sorted(result["family_attempt_ids"]) != sorted(expected_ids)
            or result.get("family_size") != len(expected_ids)
        ):
            raise PolicyContractError("Inference result does not match its declared family")
        attempt_id = result.get("attempt_id")
        attempt_id = _required_id(attempt_id, "attempt_id")
        if attempt_id in observed:
            raise PolicyContractError("Duplicate attempt_id in Holm family")
        observed[attempt_id] = result

    if observed:
        reference = next(iter(observed.values()))
        family_definition = (
            reference.get("metric_id"),
            reference.get("measurement_unit"),
            reference.get("statistic_id"),
            reference.get("observation_unit"),
            reference.get("baseline_id"),
            reference.get("evidence_origin"),
        )
        if any(
            (
                result.get("metric_id"),
                result.get("measurement_unit"),
                result.get("statistic_id"),
                result.get("observation_unit"),
                result.get("baseline_id"),
                result.get("evidence_origin"),
            ) != family_definition
            for result in observed.values()
        ):
            raise PolicyContractError(
                "Holm family attempts must use the same endpoint, unit and baseline"
            )

    complete_ids = set(observed) == set(expected_ids)
    computed = complete_ids and all(
        item.get("status") == "COMPUTED"
        and item.get("one_sided_p_value") is not None
        for item in observed.values()
    )
    final_results = []
    if computed:
        adjusted = holm_step_down(
            {
                attempt_id: observed[attempt_id]["one_sided_p_value"]
                for attempt_id in expected_ids
            },
            policy.holm_alpha,
        )
        source_fingerprints = {
            attempt_id: observed[attempt_id]["result_fingerprint"]
            for attempt_id in expected_ids
        }
        for attempt_id in expected_ids:
            final = dict(observed[attempt_id])
            final["source_result_fingerprint"] = source_fingerprints[attempt_id]
            final["holm_adjusted_p_value"] = adjusted[attempt_id][
                "holm_adjusted_p_value"
            ]
            final["complete_trial_family"] = True
            final["status"] = "HOLM_ADJUSTED"
            final["reasons"] = []
            final_results.append(final)
        core = _family_core(
            policy.fingerprint,
            policy.profile_id,
            family_id,
            expected_ids,
            final_results,
        )
        family_fingerprint = _sha256(core)
        for final in final_results:
            final["family_fingerprint"] = family_fingerprint
        final_results = [_seal_result(item) for item in final_results]
        status = "ADJUSTED"
        reasons = []
    else:
        for attempt_id in sorted(observed):
            final = dict(observed[attempt_id])
            final["source_result_fingerprint"] = final["result_fingerprint"]
            final["holm_adjusted_p_value"] = None
            final["complete_trial_family"] = False
            final["family_fingerprint"] = None
            final["status"] = "INSUFFICIENT"
            final["reasons"] = (
                ["HOLM_FAMILY_INCOMPLETE"]
                if complete_ids else ["HOLM_ATTEMPT_SET_INCOMPLETE"]
            )
            final_results.append(_seal_result(final))
        status = "INSUFFICIENT"
        reasons = (
            ["HOLM_FAMILY_HAS_UNCOMPUTABLE_ATTEMPTS"]
            if complete_ids else ["HOLM_FAMILY_ATTEMPT_SET_INCOMPLETE"]
        )
        family_fingerprint = None

    family = {
        "schema_version": INFERENCE_SCHEMA_VERSION,
        "method": "HOLM_STEP_DOWN",
        "status": status,
        "reasons": reasons,
        "policy_fingerprint": policy.fingerprint,
        "profile_id": policy.profile_id,
        "family_id": family_id,
        "family_attempt_ids": sorted(expected_ids),
        "observed_attempt_ids": sorted(observed),
        "family_size": len(expected_ids),
        "complete_trial_family": computed,
        "results": final_results,
        "family_fingerprint": family_fingerprint,
    }
    if computed:
        family["family_fingerprint"] = _sha256(
            _family_core(
                policy.fingerprint,
                policy.profile_id,
                family_id,
                expected_ids,
                final_results,
            )
        )
        if family["family_fingerprint"] != family_fingerprint:
            raise PolicyContractError("Holm family fingerprint construction failed")
    return family


def _verify_result_fingerprint(result):
    fingerprint = result.get("result_fingerprint")
    if not isinstance(fingerprint, str) or not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
        return False
    try:
        return _sha256(
            {key: value for key, value in result.items() if key != "result_fingerprint"}
        ) == fingerprint
    except (TypeError, ValueError, UnicodeError):
        return False


def verify_holm_evidence(policy, sample, statistics, family):
    """Check all run, sample, policy, and family bindings before classification."""
    if not isinstance(statistics, dict) or not isinstance(family, dict):
        return "STATISTICAL_EVIDENCE_MISSING"
    if not _verify_result_fingerprint(statistics):
        return "STATISTICAL_RESULT_FINGERPRINT_MISMATCH"
    if (
        statistics.get("policy_fingerprint") != policy.fingerprint
        or statistics.get("profile_id") != policy.profile_id
        or statistics.get("method") != policy.bootstrap_method
        or statistics.get("confidence") != _decimal_text(policy.bootstrap_confidence)
        or statistics.get("holm_alpha") != _decimal_text(policy.holm_alpha)
    ):
        return "STATISTICAL_POLICY_BINDING_MISMATCH"
    try:
        normalized = _normalize_sample(policy, sample, statistics["trial_id"])
    except (KeyError, TypeError, ValueError):
        return "STATISTICAL_SAMPLE_INVALID_OR_UNBOUND"
    if normalized["sample_fingerprint"] != statistics.get("sample_fingerprint"):
        return "STATISTICAL_SAMPLE_FINGERPRINT_MISMATCH"
    sample_identity = normalized["fingerprint_payload"]
    if (
        statistics.get("baseline_id") != sample_identity["baseline_id"]
        or statistics.get("metric_id") != sample_identity["metric_id"]
        or statistics.get("measurement_unit") != sample_identity["measurement_unit"]
        or statistics.get("statistic_id") != sample_identity["statistic_id"]
        or statistics.get("observation_unit") != sample_identity["observation_unit"]
    ):
        return "STATISTICAL_SAMPLE_BINDING_MISMATCH"
    if normalized["fingerprint_payload"]["evidence_origin"] != statistics.get("evidence_origin"):
        return "STATISTICAL_SAMPLE_EVIDENCE_ORIGIN_MISMATCH"
    if (
        normalized["total_trade_count"] != statistics.get("total_trade_count")
        or normalized["window_trade_counts"] != statistics.get("window_trade_counts")
        or len(normalized["normalized_windows"]) != statistics.get("window_count")
        or normalized["total_observation_count"] != statistics.get("observation_count")
    ):
        return "STATISTICAL_SAMPLE_COUNTS_MISMATCH"
    if statistics.get("status") != "HOLM_ADJUSTED":
        return "STATISTICAL_FAMILY_INSUFFICIENT"
    if (
        type(statistics.get("block_length")) is not int
        or statistics["block_length"] < 1
        or (
            policy.bootstrap_block_length is not None
            and statistics["block_length"] != policy.bootstrap_block_length
        )
        or type(statistics.get("replicates")) is not int
        or statistics["replicates"] < 1
        or type(statistics.get("random_seed")) is not int
        or statistics["random_seed"] < 0
        or type(statistics.get("arithmetic_precision")) is not int
        or statistics["arithmetic_precision"] < 50
    ):
        return "STATISTICAL_RUN_PARAMETERS_INVALID"
    if family.get("status") != "ADJUSTED" or family.get("complete_trial_family") is not True:
        return "STATISTICAL_FAMILY_INCOMPLETE"
    expected_ids = family.get("family_attempt_ids")
    observed_ids = family.get("observed_attempt_ids")
    results = family.get("results")
    if (
        not isinstance(expected_ids, list)
        or not expected_ids
        or any(
            not isinstance(item, str) or not _ID_RE.fullmatch(item)
            for item in expected_ids
        )
        or len(set(expected_ids)) != len(expected_ids)
        or not isinstance(observed_ids, list)
        or any(not isinstance(item, str) for item in observed_ids)
        or set(observed_ids) != set(expected_ids)
        or not isinstance(results, list)
        or any(not isinstance(item, dict) for item in results)
        or any(
            not isinstance(item.get("attempt_id"), str)
            or not _ID_RE.fullmatch(item["attempt_id"])
            for item in results
        )
        or {item["attempt_id"] for item in results} != set(expected_ids)
        or family.get("family_id") != statistics.get("family_id")
        or family.get("family_size") != len(expected_ids)
        or family.get("policy_fingerprint") != policy.fingerprint
        or family.get("profile_id") != policy.profile_id
    ):
        return "STATISTICAL_FAMILY_BINDING_MISMATCH"
    required_member_fields = {
        "attempt_id",
        "trial_id",
        "source_result_fingerprint",
        "one_sided_p_value",
        "holm_adjusted_p_value",
        "sample_fingerprint",
        "metric_id",
        "measurement_unit",
        "statistic_id",
        "observation_unit",
        "baseline_id",
        "evidence_origin",
        "block_length",
        "replicates",
        "random_seed",
        "arithmetic_precision",
        "status",
    }
    if any(not required_member_fields.issubset(member) for member in results):
        return "STATISTICAL_FAMILY_BINDING_MISMATCH"
    for member in results:
        if (
            not _verify_result_fingerprint(member)
            or member.get("policy_fingerprint") != policy.fingerprint
            or member.get("profile_id") != policy.profile_id
            or member.get("family_id") != family.get("family_id")
            or member.get("family_attempt_ids") != sorted(expected_ids)
            or member.get("family_size") != len(expected_ids)
            or member.get("metric_id") != statistics.get("metric_id")
            or member.get("measurement_unit") != statistics.get("measurement_unit")
            or member.get("statistic_id") != statistics.get("statistic_id")
            or member.get("observation_unit") != statistics.get("observation_unit")
            or member.get("baseline_id") != statistics.get("baseline_id")
            or member.get("evidence_origin") != statistics.get("evidence_origin")
            or member.get("status") != "HOLM_ADJUSTED"
            or member.get("complete_trial_family") is not True
        ):
            return "STATISTICAL_FAMILY_RESULT_FINGERPRINT_MISMATCH"
    if any(
        not isinstance(member.get("source_result_fingerprint"), str)
        or not re.fullmatch(r"[0-9a-f]{64}", member["source_result_fingerprint"])
        or not isinstance(member.get("sample_fingerprint"), str)
        or not re.fullmatch(r"[0-9a-f]{64}", member["sample_fingerprint"])
        for member in results
    ):
        return "STATISTICAL_FAMILY_RESULT_FINGERPRINT_MISMATCH"
    p_values = {}
    for member in results:
        if not isinstance(member.get("one_sided_p_value"), str):
            return "STATISTICAL_FAMILY_P_VALUES_INVALID"
        p_values[member["attempt_id"]] = member["one_sided_p_value"]
    try:
        adjusted = holm_step_down(p_values, policy.holm_alpha)
    except (KeyError, PolicyContractError):
        return "STATISTICAL_FAMILY_P_VALUES_INVALID"
    for member in results:
        if (
            member.get("holm_adjusted_p_value")
            != adjusted[member["attempt_id"]]["holm_adjusted_p_value"]
            or member.get("complete_trial_family") is not True
            or member.get("status") != "HOLM_ADJUSTED"
        ):
            return "STATISTICAL_HOLM_ADJUSTMENT_MISMATCH"
    core = _family_core(
        policy.fingerprint,
        policy.profile_id,
        family["family_id"],
        expected_ids,
        results,
    )
    family_fingerprint = _sha256(core)
    if (
        family.get("family_fingerprint") != family_fingerprint
        or statistics.get("family_fingerprint") != family_fingerprint
    ):
        return "STATISTICAL_FAMILY_FINGERPRINT_MISMATCH"
    matching = [
        member for member in results
        if member.get("attempt_id") == statistics.get("attempt_id")
    ]
    if len(matching) != 1 or matching[0] != statistics:
        return "STATISTICAL_FAMILY_MEMBER_MISMATCH"
    ci_lower = statistics.get("confidence_interval_lower")
    p_value = statistics.get("holm_adjusted_p_value")
    try:
        lower = _decimal(ci_lower, "confidence_interval_lower")
        adjusted_p = _decimal(p_value, "holm_adjusted_p_value")
    except PolicyContractError:
        return "STATISTICAL_INTERVAL_INVALID"
    if not Decimal("0") <= adjusted_p <= Decimal("1"):
        return "STATISTICAL_INTERVAL_INVALID"
    if statistics.get("sample_fingerprint") != normalized["sample_fingerprint"]:
        return "STATISTICAL_SAMPLE_FINGERPRINT_MISMATCH"
    if not lower.is_finite():
        return "STATISTICAL_INTERVAL_INVALID"
    return None


