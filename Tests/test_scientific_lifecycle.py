import hashlib
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone
from threading import Barrier

import pytest

from Core.oos_statistical_inference import _canonical_json
from Core.strategy_evaluation_protocol import (
    EvaluationWindow, assess_registered_scientific_result, freeze_strategy,
)
from Database.scientific_lifecycle import LifecycleError, ScientificLifecycle
from test_oos_statistical_inference import make_policy, make_sample


def dt(year, month=1, day=1):
    return datetime(year, month, day, tzinfo=timezone.utc)


def sha(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def case(tmp_path):
    store = ScientificLifecycle.create(tmp_path/"research.sqlite")
    policy = make_policy()
    window = EvaluationWindow(selection_start=dt(2024),selection_cutoff=dt(2025),
                              evaluation_start=dt(2026),evaluation_end=dt(2026,12,31))
    strategy = freeze_strategy({"EMA_FAST":12},window)
    sample = make_sample(policy,candidate_id=strategy.digest)
    data = b"synthetic pricing observations"
    holdout = _canonical_json([{"timestamp":dt(2027).isoformat(),"value":12}])
    endpoint = {k:sample[k] for k in ("metric_id","measurement_unit","observation_unit","statistic_id","baseline_id")}
    members = {"a":(strategy,endpoint,dict(replicates=20,block_length=2,random_seed=42))}
    plan = dict(origin="SYNTHETIC",dataset_id="prices",dataset_sha256=sha(data),
                holdout_id="future",holdout_sha256=sha(holdout),holdout_start=dt(2027).isoformat(),
                holdout_end=dt(2027,12,31).isoformat(),holdout_attempt="a")
    return store,policy,members,plan,sample,data,holdout


def ready(case):
    store,p,m,plan,sample,data,_ = case
    store.seal("family",p,m,**plan)
    store.run_attempt("family","a",p,lambda _:sample,dataset_bytes=data)
    return store.reserve_holdout("family",p,"a")


def test_complete_replay_and_assessment(case):
    s,p,_,_,sample,_,data=case
    token=ready(case)
    family=s.holm("family",p)
    assert family["status"]=="ADJUSTED"
    report=dict(policy_fingerprint=p.fingerprint,profile_id=p.profile_id,evidence_origin="SYNTHETIC",
                holm_family=family,inference_sample=sample,statistics=family["results"][0],
                holdout=dict(selection_cutoff="2025-01-01",start="2027-01-01",end="2027-12-31"))
    s.evaluate_holdout("family",p,token,lambda:data,lambda _:report)
    assert s.holdout_state("family")=="REPORT"
    reopened=ScientificLifecycle(s.path,s.archive_id)
    assert reopened.holdout_state("family")=="REPORT"
    decision=assess_registered_scientific_result(reopened,"family",p,report)
    assert decision["promotion_authorized"] is False
    assert decision["decision"]!="ACCEPTED"
    with pytest.raises(LifecycleError):
        reopened.evaluate_holdout("family",p,token,lambda:pytest.fail(),lambda _:None)
    assert reopened.assess("family",p,report)["lifecycle_receipt"]==decision["lifecycle_receipt"]
    with pytest.raises(LifecycleError):
        reopened.assess("family",p,dict(report,profile_id="fake"))


@pytest.mark.parametrize("error",["origin","dataset","chronology","endpoint","trial"])
def test_failed_attempt_cannot_be_omitted(case,error):
    s,p,m,plan,sample,data,_=case
    m["b"]=(m["a"][0],m["a"][1],dict(m["a"][2],random_seed=4))
    s.seal("family",p,m,**plan)
    s.run_attempt("family","b",p,lambda _:sample,dataset_bytes=data)
    bad=deepcopy(sample)
    if error=="origin":bad["evidence_origin"]="AUTHENTICATED_HISTORICAL"
    if error=="dataset":data=b"other"
    if error=="chronology":bad["windows"][0]["observations"][0]["timestamp"]=dt(2027).isoformat()
    if error=="endpoint":bad["baseline_id"]="other"
    if error=="trial":bad["candidate_id"]="other"
    with pytest.raises(ValueError):
        s.run_attempt("family","a",p,lambda _:bad,dataset_bytes=data)
    assert s.history("family")["a"]["status"]=="FAILED"
    assert s.holm("family",p)["family_size"]==2
    assert not s.holm("family",p)["complete_trial_family"]
    with pytest.raises(LifecycleError):s.reserve_holdout("family",p,"a")
    with pytest.raises(LifecycleError):s.run_attempt("family","a",p,lambda _:sample,dataset_bytes=data)


def test_seal_reuse_and_temporal_overlap(case):
    s,p,m,plan,_,_,_=case
    with pytest.raises(LifecycleError):
        s.seal("family",p,m,**dict(plan,holdout_start=dt(2026).isoformat()))
    s.seal("family",p,m,**plan)
    for change in ({},{"holdout_id":"alias"},{"dataset_sha256":plan["holdout_sha256"]}):
        with pytest.raises(LifecycleError):s.seal("alias",p,{"b":m["a"]},**dict(plan,holdout_attempt="b",**change))
    s.interrupt("family","a","cancelled")
    assert s.history("family")["a"]["status"]=="INTERRUPTED"


@pytest.mark.parametrize("crash",["start","consume"])
def test_process_death_recovery(case,crash):
    s,p,m,plan,sample,data,holdout=case
    if crash=="start":s.seal("family",p,m,**plan)
    else:token=ready(case)
    source=("import os,sys;sys.path.insert(0,'Tests');from test_oos_statistical_inference import make_policy;"
            "from Database.scientific_lifecycle import ScientificLifecycle;"
            f"s=ScientificLifecycle({str(s.path)!r},{s.archive_id!r});p=make_policy();")
    if crash=="start":source+=f"s.run_attempt('family','a',p,lambda _:os._exit(73),dataset_bytes={data!r})"
    else:source+=f"s.evaluate_holdout('family',p,{token!r},lambda:os._exit(73),lambda _:None)"
    assert subprocess.run([sys.executable,"-B","-c",source],timeout=45).returncode==73
    reopened=ScientificLifecycle(s.path,s.archive_id)
    if crash=="start":
        assert reopened.history("family")["a"]["status"]=="RUNNING"
        with pytest.raises(LifecycleError):reopened.run_attempt("family","a",p,lambda _:sample,dataset_bytes=data)
        reopened.interrupt("family","a","process_crash")
    else:
        assert reopened.holdout_state("family")=="CONSUME"
        with pytest.raises(LifecycleError):reopened.evaluate_holdout("family",p,token,lambda:holdout,lambda _:None)


def test_process_death_after_result_commit(case):
    s,p,m,plan,sample,data,_=case
    s.seal("family",p,m,**plan)
    source=("import os,sys;sys.path.insert(0,'Tests');from test_oos_statistical_inference import make_policy,make_sample;"
            "from Database.scientific_lifecycle import ScientificLifecycle;"
            f"s=ScientificLifecycle({str(s.path)!r},{s.archive_id!r});p=make_policy();"
            f"sample=make_sample(p,candidate_id={m['a'][0].digest!r});finish=s._finish\n"
            "def die_after_finish(*args):\n finish(*args)\n os._exit(74)\ns._finish=die_after_finish\n"
            f"s.run_attempt('family','a',p,lambda _:sample,dataset_bytes={data!r})")
    assert subprocess.run([sys.executable,"-B","-c",source],timeout=45).returncode==74
    reopened=ScientificLifecycle(s.path,s.archive_id)
    result=reopened.history("family")["a"]
    assert result["status"]=="RESULT"
    with pytest.raises(LifecycleError):
        reopened.run_attempt("family","a",p,lambda _:pytest.fail(),dataset_bytes=data)


def test_single_exposure_concurrent(case):
    s,p,*_,data=case
    token=ready(case)
    barrier=Barrier(4)
    seen=[]
    def contend(i):
        barrier.wait(10)
        try:
            return s.evaluate_holdout("family",p,token,lambda:(seen.append(i),data)[1],lambda _:"observed")
        except LifecycleError:
            return "blocked"
    with ThreadPoolExecutor(4) as pool:
        outcomes=list(pool.map(contend,range(4)))
    assert outcomes.count("observed")==len(seen)==1


def test_tampering_and_rollback(case):
    s,p,m,plan,*_=case
    s.seal("family",p,m,**plan)
    old=s.path.read_bytes()
    s.interrupt("family","a","stopped")
    head=s.checkpoint()
    with sqlite3.connect(s.path) as db:
        with pytest.raises(sqlite3.IntegrityError):db.execute("DELETE FROM events")
        db.execute("DROP TRIGGER immutable_update")
    with pytest.raises(LifecycleError):s.checkpoint()
    s.path.write_bytes(old)
    with pytest.raises(LifecycleError):s.checkpoint(head)
    with pytest.raises(LifecycleError):ScientificLifecycle(s.path,"foreign").checkpoint()




@pytest.mark.parametrize("when",["digest","noncanonical","before","after","duplicate","exception"])
def test_failed_exposure_is_irrevocable(case,when):
    s,p,m,plan,sample,prices,data=case
    if when=="noncanonical":
        data=b" " + data
    elif when in ("before","after","duplicate"):
        row={"timestamp":dt({"before":2026,"after":2028,"duplicate":2027}[when]).isoformat()}
        data=_canonical_json([row,row] if when=="duplicate" else [row])
    plan["holdout_sha256"]=sha(data)
    token=ready(case)
    def evaluate(_):
        if when=="exception":
            raise RuntimeError("interrupted evaluator")
        pytest.fail("invalid observations reached evaluator")
    with pytest.raises((LifecycleError,RuntimeError)):
        s.evaluate_holdout("family",p,token,lambda:b"other" if when=="digest" else data,evaluate)
    assert s.holdout_state("family")=="CONSUME"
    with pytest.raises(LifecycleError):s.reserve_holdout("family",p,"a")


def test_negative_outcome_and_all_family_members_retained(case):
    s,p,m,plan,sample,data,_=case
    m["b"]=(m["a"][0],m["a"][1],dict(m["a"][2],random_seed=3))
    s.seal("family",p,m,**plan)
    negative=deepcopy(sample)
    for window in negative["windows"]:
        for row in window["observations"]:
            row["candidate_value"]="-0.02"
    s.run_attempt("family","b",p,lambda _:negative,dataset_bytes=data)
    s.run_attempt("family","a",p,lambda _:sample,dataset_bytes=data)
    family=s.holm("family",p)
    assert family["status"]=="ADJUSTED"
    assert family["observed_attempt_ids"]==["a","b"]
    assert s.history("family")["b"]["value"]["one_sided_p_value"]=="1"
    with pytest.raises(LifecycleError):s.reserve_holdout("family",p,"b")


def test_writer_rollback_and_missing_file(case):
    s,p,m,plan,*_=case
    checkpoint=s.checkpoint()
    with pytest.raises(RuntimeError):
        with s._transaction(True) as (db,state,prev):
            s._append(db,state,prev,"START","test","family")
            raise RuntimeError("simulated failure before commit")
    assert s.checkpoint()==checkpoint
    with pytest.raises(sqlite3.OperationalError):ScientificLifecycle(s.path.with_suffix(".missing"),s.archive_id).checkpoint()


def test_attempt_race(case):
    s,p,m,plan,sample,data,_=case
    s.seal("family",p,m,**plan)
    barrier=Barrier(3)
    def start(_):
        barrier.wait(10)
        try:
            s.run_attempt("family","a",p,lambda _:sample,dataset_bytes=data)
            return True
        except LifecycleError:
            return False
    with ThreadPoolExecutor(3) as pool:
        assert sum(pool.map(start,range(3)))==1


def test_historical_claim_does_not_expose_holdout(case):
    s,p,m,plan,sample,data,_=case
    plan["origin"]=sample["evidence_origin"]="AUTHENTICATED_HISTORICAL"
    s.seal("family",p,m,**plan)
    s.run_attempt("family","a",p,lambda _:sample,dataset_bytes=data)
    with pytest.raises(LifecycleError,match="authority"):
        s.reserve_holdout("family",p,"a")
    assert s.holdout_state("family")=="PLAN"

