from __future__ import annotations
import os
import httpx
from .model import Conflict, Retryable, Uncertain, effect_id, digest
from .faults import apply


def _remote_request(method,path,**kwargs):
    try:
        return httpx.request(method,os.getenv('REMOTE_URL','http://localhost:8090')+path,timeout=10,**kwargs)
    except httpx.RequestError as e:
        raise Retryable('remote transport failure; outcome unknown') from e


def publish(store,claim,approval,heartbeat,lease_seconds):
    request={'workflow_id':str(claim.workflow_id),'proposal_digest':approval['proposal_digest'],'proposal':approval['proposal']}
    if digest(approval['proposal'])!=approval['proposal_digest']: raise Conflict('approval payload digest mismatch')
    correlation=str(effect_id(claim.task_id,'create-pull'))
    if claim.profile=='naive':
        lose=store.consume_fault(claim,'remote_response')=='lose_response'
        r=_remote_request('POST','/pulls',json={'correlation':correlation,'mode':'naive','payload':request,'lose_response':lose})
        if r.status_code>=400: raise Retryable(f'naive remote HTTP {r.status_code}')
        apply(store.consume_fault(claim,'after_remote'),heartbeat,lease_seconds)
        return {'remote_id':r.json()['id'],'effect_id':correlation}
    record,fresh=store.prepare_effect(claim,'create-pull',request)
    if record['state']=='confirmed':
        return {'remote_id':record['remote_id'],'effect_id':correlation,'replayed':True}
    apply(store.consume_fault(claim,'after_prepare'),heartbeat,lease_seconds)
    remote_id=None
    if not fresh and claim.remote_mode!='idempotent':
        if claim.remote_mode=='opaque': raise Uncertain('remote offers neither idempotency nor reconciliation')
        r=_remote_request('GET','/pulls/lookup/'+correlation)
        if r.status_code>=400: raise Retryable('remote lookup unavailable')
        matches=r.json()['matches']
        if len(matches)==1 and matches[0]['request_digest']==record['request_digest']:
            remote_id=matches[0]['id']
        else:
            # Absence is not a proof of non-execution: the old request could
            # still be in flight. Never automatically repeat a lookup-only write.
            raise Uncertain('no unique matching remote mutation; retry is unsafe')
    if remote_id is None:
        lose=store.consume_fault(claim,'remote_response')=='lose_response'
        # consume_fault checks current ownership immediately before this boundary.
        # It cannot fence a remote service; stable keys/lookup handle ambiguity.
        r=_remote_request('POST','/pulls',json={'correlation':correlation,'mode':claim.remote_mode,'payload':request,'lose_response':lose})
        if r.status_code==409: raise Uncertain('remote idempotency payload conflict')
        if r.status_code>=400: raise Retryable(f'remote HTTP {r.status_code}; outcome unknown')
        result=r.json()
        if result['request_digest']!=record['request_digest']: raise Uncertain('remote payload mismatch')
        remote_id=result['id']
        apply(store.consume_fault(claim,'after_remote'),heartbeat,lease_seconds)
    store.confirm_effect(claim,record['effect_id'],remote_id)
    apply(store.consume_fault(claim,'after_confirm'),heartbeat,lease_seconds)
    return {'remote_id':remote_id,'effect_id':correlation,'reconciled':not fresh}
