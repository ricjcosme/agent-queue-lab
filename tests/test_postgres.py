"""Integration tests use a unique temporary PostgreSQL schema per test."""
from concurrent.futures import ThreadPoolExecutor
import os
import time
from uuid import uuid4
import pytest
from agent_queue.db import migrate, tx
from agent_queue.model import Conflict, StaleLease, SOFTWARE_GRAPH
from agent_queue.store import Store

pytestmark=pytest.mark.integration


@pytest.fixture
def store():
    psycopg=pytest.importorskip('psycopg')
    from psycopg import sql
    from psycopg.conninfo import make_conninfo
    url=os.getenv('TEST_DATABASE_URL') or os.getenv('DATABASE_URL')
    if not url: pytest.skip('no PostgreSQL connection configured')
    schema='test_'+uuid4().hex
    with psycopg.connect(url,autocommit=True) as conn:
        conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    test_url=make_conninfo(url,options=f'-c search_path={schema}')
    try:
        migrate(url=test_url)
        yield Store(test_url)
    finally:
        with psycopg.connect(url,autocommit=True) as conn:
            conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))


def spawn(store,**spec):
    wid=store.submit(**spec)
    p=store.claim('planner',30);assert p.key=='planner'
    store.complete(p,{'plan':True},SOFTWARE_GRAPH)
    return wid


def review_ready(store,wid):
    for _ in range(2):
        c=store.claim('worker',30);store.complete(c,{'artifact':c.key})
    c=store.claim('review',30);assert c.key=='review'
    store.complete(c,{'proposal':'version 1'})
    return store.proposal(wid)


def test_atomic_claim_and_dependency_join(store):
    wid=spawn(store,max_running=2)
    # SKIP LOCKED is intentionally non-blocking: contenders poll again.
    def poll_claim(i):
        end=time.monotonic()+1
        while time.monotonic()<end:
            c=store.claim(f'w{i}',30)
            if c: return c
            time.sleep(.025)
        return None
    with ThreadPoolExecutor(max_workers=8) as pool:
        claims=list(pool.map(poll_claim,range(8)))
    claims=[x for x in claims if x]
    assert len(claims)==2 and len({c.task_id for c in claims})==2
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda c:store.complete(c,{'result':c.key}),claims))
    with ThreadPoolExecutor(max_workers=6) as pool:
        next_claims=list(pool.map(lambda i:store.claim(f'next{i}',30),range(6)))
    assert [c.key for c in next_claims if c]==['review']
    d=store.detail(wid);assert len(d['tasks'])==6 and len(d['dependencies'])==6


def test_stale_worker_rejected_and_artifact_immutable(store):
    wid=store.submit();a=store.claim('a',.4)
    time.sleep(.45);store.tick();b=store.claim('b',30)
    assert b.generation==2 and a.task_id==b.task_id
    with pytest.raises(StaleLease): store.heartbeat(a,30)
    store.complete(b,{'winner':'b'},SOFTWARE_GRAPH)
    with pytest.raises(StaleLease): store.complete(a,{'winner':'a'},SOFTWARE_GRAPH)
    d=store.detail(wid)
    assert len(d['tasks'])==6 and d['artifacts'][0]['body']=={'winner':'b'}
    assert {a['outcome'] for a in d['attempts']}=={'expired','succeeded'}


def test_approval_binds_proposal(store):
    wid=spawn(store);p=review_ready(store,wid)
    assert store.claim('no-human-approval',30) is None
    with pytest.raises(Conflict): store.approve(wid,'0'*64,'operator')
    store.approve(wid,p['digest'],'operator')
    c=store.claim('publisher',30);assert c.key=='publish'
    assert store.inputs(c)['approval']['proposal_digest']==p['digest']


def test_effect_ledger_immutable_payload_and_fencing(store):
    wid=spawn(store);p=review_ready(store,wid);store.approve(wid,p['digest'],'operator')
    a=store.claim('a',.5);record,fresh=store.prepare_effect(a,'create-pull',{'x':1})
    assert fresh
    with pytest.raises(Conflict): store.prepare_effect(a,'create-pull',{'x':2})
    time.sleep(.55);store.tick();b=store.claim('b',30)
    row,fresh=store.prepare_effect(b,'create-pull',{'x':1});assert not fresh and row['effect_id']==record['effect_id']
    with pytest.raises(StaleLease): store.confirm_effect(a,row['effect_id'],'wrong')
    store.confirm_effect(b,row['effect_id'],'one');store.complete(b,{'remote_id':'one'})
    assert store.detail(wid)['workflow']['status']=='succeeded'


def test_tenant_cap_and_fairness(store):
    a=store.submit(tenant='a',max_running=1);b=store.submit(tenant='b',max_running=1)
    first=store.claim('first',30);second=store.claim('second',30)
    assert {first.workflow_id,second.workflow_id}=={a,b}
    assert store.claim('third',30) is None
    store.complete(first,{'plan':1},SOFTWARE_GRAPH)
    assert store.claim('next',30).workflow_id==first.workflow_id


def test_cancellation_and_claim_budget(store):
    wid=spawn(store,max_claims=2)
    a=store.claim('a',30);store.cancel(wid)
    with pytest.raises(StaleLease): store.complete(a,{'late':1})
    assert store.detail(wid)['workflow']['status']=='cancelled'
    other=spawn(store,max_claims=1);store.tick()
    assert store.detail(other)['workflow']['status']=='failed'


def test_uncertain_effect_needs_operator(store):
    wid=spawn(store,remote_mode='opaque');p=review_ready(store,wid);store.approve(wid,p['digest'],'operator')
    a=store.claim('a',30);store.prepare_effect(a,'create-pull',{'x':1})
    store.fail(a,'ambiguous',attention=True)
    d=store.detail(wid);assert d['workflow']['status']=='needs_attention' and d['effects'][0]['state']=='uncertain'
    store.resolve(wid,'remote-one','operator','checked external record')
    assert store.detail(wid)['workflow']['status']=='succeeded'
