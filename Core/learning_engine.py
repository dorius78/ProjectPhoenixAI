"""Fail-closed, versioned learning history for already validated strategies."""

import hashlib
import json
from copy import deepcopy

from Logs.logger import Logger


_UNSET = object()


class LearningEngine:
    """Store validated strategies without promoting them into execution."""

    EVENT_VERSION = 1

    def __init__(self, database=None, policy=_UNSET):
        self.database = database
        if policy is _UNSET:
            from Config import settings
            policy = settings.STRATEGY_VALIDATION_POLICY
        self.policy = policy
        self.policy_fingerprint = self._fingerprint(policy)
        self.learned_strategies = []
        self.learning_history = []

        if self.database is not None:
            self.database.create_strategy_learning_table()
            self._load_persisted_state()
        Logger.success("Learning Engine V2 inizializzato.")

    @staticmethod
    def _json(value):
        return json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )

    @classmethod
    def _fingerprint(cls, policy):
        if not isinstance(policy, dict):
            return None
        try:
            return hashlib.sha256(cls._json(policy).encode("utf-8")).hexdigest()
        except (TypeError, ValueError, OverflowError):
            return None

    @classmethod
    def _strategy_key(cls, strategy):
        try:
            payload = cls._json(strategy).encode("utf-8")
        except (TypeError, ValueError, OverflowError):
            return None
        return hashlib.sha256(payload).hexdigest()

    def _load_persisted_state(self):
        try:
            events = self.database.load_strategy_learning_events()
        except Exception as error:
            Logger.warning(
                "Learning persistente non disponibile; promozione bloccata "
                f"({type(error).__name__})."
            )
            return

        active = {}
        for row in events:
            try:
                (
                    event_id,
                    event_version,
                    strategy_key,
                    strategy_json,
                    validation_json,
                    decision,
                    fingerprint,
                    policy_json,
                    _created_at,
                ) = row
                if int(event_version) != self.EVENT_VERSION:
                    Logger.warning(
                        "Evento learning con versione non supportata ignorato."
                    )
                    continue
                strategy = json.loads(strategy_json)
                validation = json.loads(validation_json)
                stored_policy = json.loads(policy_json) if policy_json else None
                if not isinstance(strategy, dict) or not isinstance(validation, dict):
                    continue
                if fingerprint is not None and self._fingerprint(stored_policy) != fingerprint:
                    Logger.warning("Policy learning alterata o non verificabile; evento ignorato.")
                    continue
                if decision not in {"LEARNED", "REJECTED", "ROLLED_BACK"}:
                    continue
                self.learning_history.append({
                    "event_id": int(event_id),
                    "strategy": strategy,
                    "validation": validation,
                    "decision": decision,
                    "policy_fingerprint": fingerprint,
                    "policy": stored_policy,
                })

                # A different or missing policy never restores an active
                # learned strategy. History remains available for audit.
                if (
                    self.policy_fingerprint is None
                    or fingerprint != self.policy_fingerprint
                ):
                    continue
                if decision == "LEARNED":
                    active[strategy_key] = {
                        "strategy": strategy,
                        "validation": validation,
                    }
                elif decision == "ROLLED_BACK":
                    active.pop(strategy_key, None)
            except (TypeError, ValueError, json.JSONDecodeError, OverflowError):
                Logger.warning("Evento learning persistente malformato ignorato.")
        self.learned_strategies = list(active.values())

    def _persist_event(self, strategy, validation, decision, policy):
        if self.database is None:
            return True, None
        fingerprint = self._fingerprint(policy)
        if fingerprint is None and decision != "REJECTED":
            return False, None
        if not isinstance(strategy, dict) or not isinstance(validation, dict):
            return False, None
        strategy_key = self._strategy_key(strategy)
        if strategy_key is None:
            return False, None
        try:
            strategy_json = self._json(strategy)
            validation_json = self._json(validation)
            policy_json = self._json(policy) if fingerprint is not None else None
            event_id = self.database.save_strategy_learning_event(
                strategy_key=strategy_key,
                strategy_json=strategy_json,
                validation_json=validation_json,
                decision=decision,
                policy_fingerprint=fingerprint,
                policy_json=policy_json,
            )
            return True, (event_id, strategy_key, fingerprint)
        except (TypeError, ValueError, OverflowError, ArithmeticError):
            return False, None
        except Exception as error:
            Logger.error(
                "Persistenza learning fallita; stato appreso non aggiornato "
                f"({type(error).__name__})."
            )
            return False, None

    def approve(self, strategy, validation, policy=_UNSET):
        effective_policy = self.policy if policy is _UNSET else policy
        if not isinstance(strategy, dict):
            return {"approved": False, "decision": "REJECTED", "reasons": [
                "Strategia non valida."
            ]}
        if not isinstance(validation, dict):
            return {"approved": False, "decision": "REJECTED", "reasons": [
                "Validazione strategia mancante."
            ]}
        if validation.get("valid") is not True:
            return {
                "approved": False,
                "decision": "REJECTED",
                "reasons": validation.get("reasons", ["Strategia non validata."]),
            }
        if self.database is not None:
            if self._fingerprint(effective_policy) is None:
                return {"approved": False, "decision": "REJECTED", "reasons": [
                    "Policy OOS non configurata; apprendimento persistente bloccato."
                ]}
            if (
                not isinstance(effective_policy, dict)
                or validation.get("policy_id") != effective_policy.get("policy_id")
            ):
                return {"approved": False, "decision": "REJECTED", "reasons": [
                    "Validazione non corrispondente alla policy persistente."
                ]}
        return {"approved": True, "decision": "APPROVED", "reasons": []}

    def learn(self, strategy, validation, policy=_UNSET):
        effective_policy = self.policy if policy is _UNSET else policy
        approval = self.approve(strategy, validation, policy=effective_policy)
        decision = "LEARNED" if approval["approved"] else "REJECTED"
        persisted, event = self._persist_event(
            strategy, validation, decision, effective_policy
        )
        if self.database is not None and not persisted:
            return {
                "learned": False,
                "decision": "PERSISTENCE_FAILED",
                "reasons": ["Evento learning non salvato; stato attivo invariato."],
            }

        if self.database is None:
            strategy_copy = deepcopy(strategy)
            validation_copy = deepcopy(validation)
        else:
            strategy_copy = json.loads(self._json(strategy))
            validation_copy = json.loads(self._json(validation))
        event_id, strategy_key, fingerprint = event or (None, None, None)
        self.learning_history.append({
            "event_id": event_id,
            "strategy": strategy_copy,
            "validation": validation_copy,
            "decision": decision,
            "policy_fingerprint": fingerprint,
            "policy": deepcopy(effective_policy) if isinstance(effective_policy, dict) else None,
        })

        if not approval["approved"]:
            return {
                "learned": False,
                "decision": "REJECTED",
                "reasons": approval["reasons"],
            }

        if not any(item["strategy"] == strategy_copy for item in self.learned_strategies):
            self.learned_strategies.append({
                "strategy": strategy_copy,
                "validation": validation_copy,
            })
        return {"learned": True, "decision": "LEARNED", "reasons": []}

    def rollback(self, strategy, reason="Manual rollback", policy=_UNSET):
        if not isinstance(strategy, dict):
            return {"rolled_back": False, "reasons": ["Strategia non valida."]}
        strategy_key = self._strategy_key(strategy)
        if strategy_key is None:
            return {"rolled_back": False, "reasons": ["Strategia non serializzabile."]}
        active = next(
            (item for item in self.learned_strategies
             if self._strategy_key(item.get("strategy")) == strategy_key),
            None,
        )
        if active is None:
            return {"rolled_back": False, "reasons": ["Strategia non appresa attiva."]}

        effective_policy = self.policy if policy is _UNSET else policy
        validation = {"decision": "ROLLED_BACK", "reason": str(reason)}
        persisted, event = self._persist_event(
            active["strategy"], validation, "ROLLED_BACK", effective_policy
        )
        if self.database is not None and not persisted:
            return {"rolled_back": False, "reasons": [
                "Rollback non persistito; stato attivo invariato."
            ]}

        self.learned_strategies = [
            item for item in self.learned_strategies
            if self._strategy_key(item.get("strategy")) != strategy_key
        ]
        event_id, _key, fingerprint = event or (None, strategy_key, None)
        self.learning_history.append({
            "event_id": event_id,
            "strategy": deepcopy(active["strategy"]),
            "validation": validation,
            "decision": "ROLLED_BACK",
            "policy_fingerprint": fingerprint,
            "policy": deepcopy(effective_policy) if isinstance(effective_policy, dict) else None,
        })
        return {"rolled_back": True, "decision": "ROLLED_BACK", "reasons": []}

    def get_learned_strategies(self):
        return [
            {
                "strategy": deepcopy(item["strategy"]),
                "validation": deepcopy(item["validation"]),
            }
            for item in self.learned_strategies
        ]

    def get_learning_history(self):
        return [
            {
                "event_id": item.get("event_id"),
                "strategy": deepcopy(item.get("strategy")),
                "validation": deepcopy(item.get("validation")),
                "decision": item["decision"],
                "policy_fingerprint": item.get("policy_fingerprint"),
                "policy": deepcopy(item.get("policy")),
            }
            for item in self.learning_history
        ]

    def reset(self):
        # Keep the audit append-only. Persisted learned strategies are revoked
        # rather than deleted, so a restart cannot silently restore them.
        if self.database is None:
            self.learned_strategies.clear()
            self.learning_history.clear()
            return
        for entry in self.get_learned_strategies():
            self.rollback(entry["strategy"], reason="Learning reset")
