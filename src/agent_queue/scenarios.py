"""Executable, machine-checked acceptance scenarios against the running stack."""
from __future__ import annotations
import os
import time
from uuid import UUID, uuid4
import httpx
from .model import task_id,effect_id


def api(method,path,**kwargs):
    r=httpx.request(method,os.getenv('API_URL','http://localhost:8080')+'/api'+path,timeout=10,**kwargs)
    r.raise_for_status()
    return r.json()


def fault(task,point,action,remaining=1):
    return {'task_key':task,'point':point,'action':action,'remaining':remaining}


CASES={
    'happy':{},
    'worker-crash':{'faults':[fault('developer','after_claim','crash')]},
    'stale-worker':{'faults':[fault('developer','before_complete','pause')]},
    'planner-crash':{'faults':[fault('planner','before_complete','crash')]},
    'duplicate-effect':{'faults':[fault('publish','after_remote','crash')]},
    'lost-response':{'faults':[fault('publish','remote_response','lose_response')]},
    'lookup-effect':{'remote_mode':'lookup','faults':[fault('publish','remote_response','lose_response')]},
    'ambiguous-effect':{'remote_mode':'opaque','faults':[fault('publish','remote_response','lose_response')]},
    'lookup-absent':{'remote_mode':'lookup','faults':[fault('publish','after_prepare','crash')]},
    'after-confirm':{'faults':[fault('publish','after_confirm','crash')]},
    'dependency-race':{},
    'retry':{'faults':[fault('developer','after_claim','retry')]},
    'invalid':{'faults':[fault('developer','after_claim','invalid')]},
    'retry-exhausted':{'max_attempts':2,'faults':[fault('developer','after_claim','retry',2)]},
    'db-disconnect':{'faults':[fault('developer','before_complete','db_disconnect')]},
    'claim-budget':{'max_claims':1},
    'cancel':{'faults':[fault('developer','before_complete','pause')]},
    'stale-approval':{},
    'research':{'template':'research'},
    'operator-reconcile':{'remote_mode':'opaque','faults':[fault('publish','remote_response','lose_response')]},
}


def inspect_remote(wid):
    corr=effect_id(task_id(UUID(wid),'publish'),'create-pull')
    r=httpx.get(os.getenv('REMOTE_URL','http://localhost:8090')+'/inspect/'+str(corr),timeout=10)
    r.raise_for_status()
    return r.json()


def check(condition,message):
    if not condition: raise AssertionError(message)


def run(name,profile='durable',timeout=150):
    if name not in CASES: raise ValueError(f'unknown scenario {name}')
    if profile=='naive' and name not in ('duplicate-effect','stale-worker','lost-response','happy'):
        raise ValueError('naive comparison supports happy, stale-worker, duplicate-effect and lost-response')
    spec={'title':'Health-check endpoint','tenant':'scenario-'+uuid4().hex[:12],
          'profile':profile,'deadline_seconds':max(300,timeout+30),**CASES[name]}
    wid=api('POST','/workflows',json=spec)['id']
    print(f'{name} [{profile}] workflow={wid}',flush=True)
    deadline=time.monotonic()+timeout
    cancelled=False; rejected=False
    while time.monotonic()<deadline:
        d=api('GET','/workflows/'+wid)
        tasks={t['task_key']:t for t in d['tasks']}
        event_kinds=[e['kind'] for e in d['events']]
        if name=='cancel' and not cancelled and tasks.get('developer',{}).get('status')=='running':
            api('POST','/workflows/'+wid+'/cancel'); cancelled=True; continue
        if tasks.get('approval',{}).get('status')=='ready':
            proposal=api('GET','/workflows/'+wid+'/proposal')
            if name=='stale-approval' and not rejected:
                r=httpx.post(os.getenv('API_URL','http://localhost:8080')+'/api/workflows/'+wid+'/approve',json={'proposal_digest':'0'*64,'actor':'scenario'},timeout=10)
                check(r.status_code==409,'stale approval was accepted'); rejected=True
            api('POST','/workflows/'+wid+'/approve',json={'proposal_digest':proposal['digest'],'actor':'scenario-operator'})
            continue
        status=d['workflow']['status']
        if status!='active':
            if name in ('stale-worker','db-disconnect'):
                expected='naive.stale_write' if profile=='naive' else 'lease.stale_rejected'
                if expected not in event_kinds:
                    time.sleep(.2); continue
            break
        time.sleep(.2)
    else: raise TimeoutError(f'scenario {name} did not finish: {wid}')
    expected={'ambiguous-effect':'needs_attention','lookup-absent':'needs_attention','operator-reconcile':'needs_attention',
              'invalid':'failed','retry-exhausted':'failed','claim-budget':'failed','cancel':'cancelled'}.get(name,'succeeded')
    check(status==expected,f'expected {expected}, got {status}')
    remote=inspect_remote(wid)
    if name in ('duplicate-effect','lost-response') and profile=='naive': expected_count=2
    elif expected=='succeeded' or name in ('ambiguous-effect','operator-reconcile'): expected_count=1
    else: expected_count=0
    check(remote['count']==expected_count,f'expected {expected_count} remote mutations, got {remote["count"]}')
    if name in ('worker-crash','stale-worker','planner-crash','duplicate-effect','after-confirm','lookup-absent','db-disconnect'):
        check('lease.expired' in event_kinds,'no expired lease recorded')
    if name in ('ambiguous-effect','lookup-absent','operator-reconcile'):
        check(len(d['effects'])==1 and d['effects'][0]['state']=='uncertain','missing uncertainty record')
    if name=='operator-reconcile':
        api('POST','/workflows/'+wid+'/resolve',json={'remote_id':str(remote['pulls'][0]['id']),'actor':'scenario-operator','evidence':'Lab observer inspected independent remote database record'})
        d=api('GET','/workflows/'+wid)
        check(d['workflow']['status']=='succeeded','operator reconciliation failed')
        check(inspect_remote(wid)['count']==1,'operator reconciliation resent mutation')
        status=d['workflow']['status']
    if name=='stale-worker':
        t=tasks['developer']; a=next(x for x in d['artifacts'] if x['task_id']==t['id'])
        check(a['generation']==(1 if profile=='naive' else 2),'incorrect canonical generation')
    if name in ('happy','planner-crash','dependency-race','research'):
        check(len(d['tasks'])==6,'unexpected task count / duplicate child')
        check(len(d['dependencies'])==6,'unexpected dependency count')
        review=tasks['review']['id']
        check(sum(a['task_id']==review for a in d['attempts'])==1,'review ran more than once')
    if name=='retry-exhausted': check(tasks['developer']['attempt_count']==2,'retry budget not enforced')
    if name=='stale-approval': check(rejected,'stale approval was not tested')
    result={'scenario':name,'profile':profile,'workflow':wid,'status':status,'remote_mutations':remote['count'],'assertions':'passed'}
    print(result,flush=True)
    return result
