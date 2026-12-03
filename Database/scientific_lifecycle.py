"""Durable, offline OOS protocol. One explicit archive per research programme."""
import hashlib
import json
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from Core.oos_statistical_inference import (
    _canonical_json, _required_id, _utc_timestamp, apply_holm_correction,
    paired_block_bootstrap,
)
from Core.scientific_validation_policy import EVIDENCE_ORIGINS, ScientificValidationPolicy
from Core.strategy_evaluation_protocol import verify_frozen_strategy


class LifecycleError(ValueError):
    pass


def fingerprint(value):
    return hashlib.sha256(_canonical_json(value)).hexdigest()


def _digest(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        raise LifecycleError("invalid SHA-256")
    return value


_SCHEMA = (
    "CREATE TABLE events(seq INTEGER PRIMARY KEY, kind TEXT NOT NULL, entity TEXT NOT NULL, "
    "payload TEXT NOT NULL, utc TEXT NOT NULL, digest TEXT NOT NULL, UNIQUE(kind,entity))",
    "CREATE TABLE head(id INTEGER PRIMARY KEY CHECK(id=1), count INTEGER NOT NULL, digest TEXT NOT NULL)",
    "CREATE TRIGGER immutable_update BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT,'append only'); END",
    "CREATE TRIGGER immutable_delete BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT,'append only'); END",
)


class ScientificLifecycle:
    def __init__(self, path, archive_id):
        self.path = Path(path).resolve()
        self.archive_id = _required_id(archive_id, "archive_id")

    @classmethod
    def create(cls, path):
        store = cls(path, uuid4().hex)
        with store.path.open("xb"):
            pass
        with closing(sqlite3.connect(store.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            for sql in _SCHEMA:
                db.execute(sql)
            db.execute("PRAGMA user_version=1")
            db.execute("INSERT INTO head VALUES(1,0,?)", (fingerprint(store.archive_id),))
        return store

    @contextmanager
    def _transaction(self, write=False, anchor=None):
        mode = "rw" if write else "ro"
        with closing(sqlite3.connect(self.path.as_uri()+"?mode="+mode, uri=True)) as db, db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            schema = {r[0] for r in db.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL")}
            if schema != set(_SCHEMA) or db.execute("PRAGMA user_version").fetchone() != (1,):
                raise LifecycleError("unexpected archive schema")
            if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise LifecycleError("invalid SQLite archive")
            state = {}
            previous = fingerprint(self.archive_id)
            hashes = [previous]
            for seq, kind, key, payload, utc, stored in db.execute("SELECT * FROM events ORDER BY seq"):
                expected = fingerprint([previous, seq, kind, key, payload, utc])
                if seq != len(hashes) or expected != stored:
                    raise LifecycleError("invalid journal chain")
                state[kind, key] = json.loads(payload)
                hashes.append(stored)
                previous = stored
            if db.execute("SELECT * FROM head").fetchall() != [(1,len(state),previous)]:
                raise LifecycleError("inconsistent journal head")
            if anchor is not None:
                count, digest = anchor
                if type(count) is not int or not 0 <= count < len(hashes) or hashes[count] != digest:
                    raise LifecycleError("external checkpoint mismatch")
            yield db, state, previous

    @staticmethod
    def _append(db, state, previous, kind, key, value):
        if (kind,key) in state:
            raise LifecycleError("duplicate or replay")
        seq = len(state)+1
        utc = datetime.now(timezone.utc).isoformat()
        payload = _canonical_json(value).decode()
        digest = fingerprint([previous, seq, kind, key, payload, utc])
        db.execute("INSERT INTO events VALUES(?,?,?,?,?,?)",(seq,kind,key,payload,utc,digest))
        db.execute("UPDATE head SET count=?, digest=? WHERE id=1",(seq,digest))
        state[kind,key] = value
        return digest

    def checkpoint(self, expected=None):
        with self._transaction(anchor=expected) as (_,state,digest):
            return len(state),digest

    def seal(self, experiment, policy, strategies, *, origin, dataset_id, dataset_sha256,
             holdout_id, holdout_sha256, holdout_start, holdout_end, holdout_attempt):
        """Atomically register the entire family before any member may run.

        strategies maps attempt IDs to (frozen strategy, endpoint specification, bootstrap kwargs).
        Dataset digests identify immutable input artifacts supplied by the research custodian.
        """
        _required_id(experiment,"experiment")
        for value in (dataset_id,holdout_id):
            _required_id(value,"dataset id")
        _digest(dataset_sha256)
        _digest(holdout_sha256)
        if (not isinstance(policy,ScientificValidationPolicy) or origin not in EVIDENCE_ORIGINS
                or not strategies or holdout_attempt not in strategies or dataset_id==holdout_id
                or dataset_sha256==holdout_sha256):
            raise LifecycleError("invalid or overlapping registration")
        start = _utc_timestamp(holdout_start,"holdout_start")
        end = _utc_timestamp(holdout_end,"holdout_end")
        if start>end or any(v and v!=d.date().isoformat() for v,d in
                            ((policy.holdout_start,start),(policy.holdout_end,end))):
            raise LifecycleError("holdout dates conflict")
        members = {}
        for attempt,(strategy,endpoint,params) in strategies.items():
            _required_id(attempt,"attempt")
            if not verify_frozen_strategy(strategy) or strategy.window.evaluation_end>=start:
                raise LifecycleError("invalid freeze or overlapping holdout")
            if set(params)!={"random_seed","block_length","replicates"} or any(type(v) is not int for v in params.values()):
                raise LifecycleError("explicit bootstrap specification required")
            if set(endpoint)!={"metric_id","measurement_unit","observation_unit","baseline_id","statistic_id"}:
                raise LifecycleError("incomplete endpoint specification")
            for name,value in endpoint.items():
                _required_id(value,name)
            if (params["replicates"]<1 or params["block_length"]<1 or params["random_seed"]<0
                    or (policy.bootstrap_block_length is not None and params["block_length"]!=policy.bootstrap_block_length)
                    or (policy.baseline_id is not None and endpoint["baseline_id"]!=policy.baseline_id)):
                raise LifecycleError("inconsistent sealed inference plan")
            window = strategy.window
            members[attempt] = dict(trial=strategy.digest,endpoint=dict(endpoint),params=dict(params),
                selection_cutoff=window.selection_cutoff.isoformat(),oos_start=window.evaluation_start.isoformat(),
                oos_end=window.evaluation_end.isoformat())
        if len({fingerprint(v) for v in members.values()})!=len(members):
            raise LifecycleError("duplicate family member")
        if len({fingerprint(v["endpoint"]) for v in members.values()})!=1:
            raise LifecycleError("mixed endpoints")
        plan = dict(policy=policy.fingerprint,profile=policy.profile_id,origin=origin,members=members,
                    dataset=dataset_id,dataset_hash=dataset_sha256,holdout=holdout_id,holdout_hash=holdout_sha256,
                    start=start.isoformat(),end=end.isoformat(),winner=holdout_attempt)
        with self._transaction(True) as (db,state,prev):
            for (kind,key),old in state.items():
                if kind!="PLAN":
                    continue
                if old["dataset_hash"]==dataset_sha256 and old["profile"]==policy.profile_id and old["origin"]==origin:
                    raise LifecycleError("research cohort already sealed")
                if (set(old["members"]) & members.keys() or old["holdout_hash"] in (dataset_sha256,holdout_sha256)
                        or old["dataset_hash"]==holdout_sha256 or old["holdout"] in (dataset_id,holdout_id)
                        or old["dataset"]==holdout_id or
                        (old["dataset"]==dataset_id and old["dataset_hash"]!=dataset_sha256)):
                    raise LifecycleError("dataset or attempt reused inconsistently")
            return self._append(db,state,prev,"PLAN",experiment,plan)

    @staticmethod
    def _plan(state, experiment, policy):
        plan = state.get(("PLAN",experiment))
        if not plan or plan["policy"]!=policy.fingerprint or plan["profile"]!=policy.profile_id:
            raise LifecycleError("unknown experiment or policy")
        return plan

    def run_attempt(self, experiment, attempt, policy, produce_sample, *, dataset_bytes):
        with self._transaction(True) as (db,state,prev):
            plan = self._plan(state,experiment,policy)
            if attempt not in plan["members"] or ("END",attempt) in state:
                raise LifecycleError("unregistered or terminal attempt")
            self._append(db,state,prev,"START",attempt,experiment)
        member = plan["members"][attempt]
        try:
            if type(dataset_bytes) is not bytes or hashlib.sha256(dataset_bytes).hexdigest()!=plan["dataset_hash"]:
                raise LifecycleError("dataset fingerprint mismatch")
            sample = produce_sample(dataset_bytes)
            if (any(sample.get(k)!=v for k,v in member["endpoint"].items()) or
                    sample["evidence_origin"]!=plan["origin"]):
                raise LifecycleError("dataset, sample or origin mismatch")
            for window in sample["windows"]:
                for observation in window["observations"]:
                    stamp = _utc_timestamp(observation["timestamp"],"observation")
                    if not datetime.fromisoformat(member["oos_start"])<=stamp<=datetime.fromisoformat(member["oos_end"]):
                        raise LifecycleError("observation outside frozen OOS period")
            result = paired_block_bootstrap(policy,sample,trial_id=member["trial"],attempt_id=attempt,
                family_id=experiment,family_attempt_ids=sorted(plan["members"]),**member["params"])
        except Exception as exc:
            self._finish(attempt,"FAILED",type(exc).__name__)
            raise
        self._finish(attempt,"RESULT",result)
        return result

    def _finish(self, attempt, status, value):
        with self._transaction(True) as (db,state,prev):
            if ("START",attempt) not in state:
                raise LifecycleError("attempt never started")
            self._append(db,state,prev,"END",attempt,dict(status=status,value=value))

    def interrupt(self, experiment, attempt, reason):
        _required_id(reason,"reason")
        with self._transaction(True) as (db,state,prev):
            if attempt not in state["PLAN",experiment]["members"]:
                raise LifecycleError("unknown attempt")
            self._append(db,state,prev,"END",attempt,dict(status="INTERRUPTED",value=reason))

    def history(self, experiment):
        with self._transaction() as (_,state,_):
            return {a:state.get(("END",a),dict(status="RUNNING" if ("START",a) in state else "REGISTERED"))
                    for a in state["PLAN",experiment]["members"]}

    def holm(self, experiment, policy):
        with self._transaction() as (_,state,_):
            plan = self._plan(state,experiment,policy)
            results = [state["END",a]["value"] for a in plan["members"]
                       if state.get(("END",a),{}).get("status")=="RESULT"]
            return apply_holm_correction(policy,results,family_id=experiment,family_attempt_ids=sorted(plan["members"]))

    def reserve_holdout(self, experiment, policy, attempt):
        family = self.holm(experiment,policy)
        if family["status"]!="ADJUSTED":
            raise LifecycleError("family incomplete")
        with self._transaction(True) as (db,state,prev):
            plan = self._plan(state,experiment,policy)
            if plan["origin"]!="SYNTHETIC":
                raise LifecycleError("historical holdout custody and authority not configured")
            if attempt!=plan["winner"]:
                raise LifecycleError("holdout candidate differs from sealed plan")
            return self._append(db,state,prev,"RESERVE",experiment,dict(attempt=attempt,family=family["family_fingerprint"]))

    def evaluate_holdout(self, experiment, policy, reservation, load, evaluate):
        """Commit consumption before reading any bytes or running caller code."""
        with self._transaction(True) as (db,state,prev):
            plan = self._plan(state,experiment,policy)
            row = db.execute("SELECT digest FROM events WHERE kind='RESERVE' AND entity=?",(experiment,)).fetchone()
            if row!=(reservation,):
                raise LifecycleError("invalid reservation")
            self._append(db,state,prev,"CONSUME",experiment,reservation)
        data = load()
        if type(data) is not bytes or hashlib.sha256(data).hexdigest()!=plan["holdout_hash"]:
            raise LifecycleError("holdout digest mismatch; exposure consumed")
        envelope = json.loads(data)
        if _canonical_json(envelope)!=data or not isinstance(envelope,list) or not envelope:
            raise LifecycleError("noncanonical or empty holdout; exposure consumed")
        timestamps = [_utc_timestamp(row["timestamp"],"holdout observation") for row in envelope]
        if (timestamps!=sorted(set(timestamps)) or timestamps[0]<datetime.fromisoformat(plan["start"])
                or timestamps[-1]>datetime.fromisoformat(plan["end"])):
            raise LifecycleError("holdout chronology mismatch; exposure consumed")
        report = evaluate(data)
        with self._transaction(True) as (db,state,prev):
            self._append(db,state,prev,"REPORT",experiment,fingerprint(report))
        return report

    def holdout_state(self, experiment):
        with self._transaction() as (_,state,_):
            if ("PLAN",experiment) not in state:
                raise LifecycleError("unknown experiment")
            return next(k for k in ("REPORT","CONSUME","RESERVE","PLAN") if (k,experiment) in state)

    def assess(self, experiment, policy, report, **kwargs):
        from Core.scientific_validation_policy import assess_scientific_result
        with self._transaction() as (_,state,_):
            plan = self._plan(state,experiment,policy)
            bound = (state.get(("REPORT",experiment))==fingerprint(report) and
                     report.get("evidence_origin")==plan["origin"] and
                     report.get("holm_family")==self.holm(experiment,policy))
            winner = plan["members"][plan["winner"]]
            bound = bound and report.get("inference_sample",{}).get("candidate_id")==winner["trial"]
            statistics = report.get("statistics",{})
            bound = bound and statistics.get("attempt_id")==plan["winner"]
            holdout = report.get("holdout",{})
            bound = bound and holdout.get("selection_cutoff")==winner["selection_cutoff"][:10]
            bound = bound and holdout.get("start")==plan["start"][:10] and holdout.get("end")==plan["end"][:10]
            if not bound:
                raise LifecycleError("assessment differs from durable evidence")
        # Preserve the report classifier and its economic/quantitative checks.
        # Only the durable protocol emits an assessment receipt.
        decision = assess_scientific_result(policy,report,**kwargs)
        with self._transaction(True) as (db,state,prev):
            payload = dict(report=fingerprint(report),decision=decision)
            recorded = state.get(("ASSESS",experiment))
            if recorded is None:
                receipt = self._append(db,state,prev,"ASSESS",experiment,payload)
            elif recorded == payload:
                receipt = db.execute("SELECT digest FROM events WHERE kind='ASSESS' AND entity=?",
                                     (experiment,)).fetchone()[0]
            else:
                raise LifecycleError("conflicting historical assessment")
        return dict(decision, lifecycle_receipt=receipt, archive_id=self.archive_id)
