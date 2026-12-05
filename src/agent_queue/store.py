from __future__ import annotations

from datetime import timedelta
from uuid import UUID, uuid4

from .db import jsonb, tx
from .model import (Claim, Conflict, StaleLease, SOFTWARE_GRAPH, RESEARCH_GRAPH,
                    digest, effect_id, retry_delay, task_id, validate_graph)


TERMINAL = ('succeeded', 'failed', 'cancelled', 'needs_attention')


def event(c, wid, tid, kind, **detail):
    c.execute("INSERT INTO events(workflow_id,task_id,kind,detail) VALUES(%s,%s,%s,%s)",
              (wid, tid, kind, jsonb(detail)))


def _workflow(c, wid):
    row = c.execute("SELECT * FROM workflows WHERE id=%s FOR UPDATE", (wid,)).fetchone()
    if not row:
        raise Conflict("workflow not found")
    return row


def _task(c, tid):
    row = c.execute("SELECT *, lease_until > clock_timestamp() AS lease_valid FROM tasks WHERE id=%s FOR UPDATE", (tid,)).fetchone()
    if not row:
        raise Conflict("task not found")
    return row


def _owned(c, claim):
    w = _workflow(c, claim.workflow_id)
    t = _task(c, claim.task_id)
    if (w['status'] != 'active' or t['workflow_id'] != claim.workflow_id or
        t['status'] != 'running' or t['generation'] != claim.generation or
        t['worker_id'] != claim.worker_id or not t['lease_valid'] or
        not c.execute("SELECT deadline_at > clock_timestamp() AS ok FROM workflows WHERE id=%s", (w['id'],)).fetchone()['ok']):
        raise StaleLease(f"{claim.key} generation {claim.generation} is no longer valid")
    return w, t


def _artifact(c, tid, gen, body, overwrite=False):
    sql = "INSERT INTO artifacts(task_id,generation,body,digest) VALUES(%s,%s,%s,%s)"
    if overwrite:
        sql += " ON CONFLICT(task_id) DO UPDATE SET generation=EXCLUDED.generation,body=EXCLUDED.body,digest=EXCLUDED.digest,created_at=clock_timestamp()"
    c.execute(sql, (tid, gen, jsonb(body), digest(body)))


def _refresh(c, wid):
    # The caller holds the workflow row lock. All topology/state mutations
    # follow that rule, so concurrent prerequisite completions cannot lose a join.
    cancelled = c.execute("""
      WITH RECURSIVE doomed(id) AS (
        SELECT id FROM tasks WHERE workflow_id=%s AND status IN ('failed','cancelled')
        UNION
        SELECT d.task_id FROM dependencies d JOIN doomed x ON d.prerequisite_id=x.id
      )
      UPDATE tasks SET status='cancelled',last_error='prerequisite failed or cancelled'
      WHERE id IN (SELECT id FROM doomed) AND status IN ('blocked','ready','retry_wait') RETURNING id
    """, (wid,)).fetchall()
    for r in cancelled:
        event(c, wid, r['id'], 'dependency.cancelled')
    ready = c.execute("""
      UPDATE tasks t SET status='ready',available_at=clock_timestamp()
      WHERE t.workflow_id=%s AND t.status='blocked' AND NOT EXISTS (
        SELECT 1 FROM dependencies d JOIN tasks p ON p.id=d.prerequisite_id
        WHERE d.task_id=t.id AND p.status<>'succeeded') RETURNING t.id
    """, (wid,)).fetchall()
    for r in ready:
        event(c, wid, r['id'], 'task.ready')
    counts = {r['status']:r['n'] for r in c.execute("SELECT status,count(*) AS n FROM tasks WHERE workflow_id=%s GROUP BY status", (wid,)).fetchall()}
    if any(counts.get(s,0) for s in ('running','ready','retry_wait')):
        return
    if counts.get('needs_attention'):
        status = 'needs_attention'
    elif counts.get('failed') or counts.get('cancelled') or counts.get('blocked'):
        status = 'failed'
    else:
        status = 'succeeded'
    if c.execute("UPDATE workflows SET status=%s WHERE id=%s AND status='active' RETURNING id", (status,wid)).fetchone():
        event(c,wid,None,'workflow.'+status)


def _finish_attempt(c, t, outcome, error=None):
    c.execute("UPDATE attempts SET ended_at=clock_timestamp(),outcome=%s,error=%s WHERE task_id=%s AND generation=%s AND outcome='running'",
              (outcome,error,t['id'],t['generation']))


def _unresolved(c, tid):
    return bool(c.execute("SELECT 1 FROM effects WHERE task_id=%s AND state IN ('prepared','uncertain')", (tid,)).fetchone())


def _stop(c, t, reason, retry=False, delay=0, attention=False, cancelled=False, force_terminal=False):
    wid, tid = t['workflow_id'], t['id']
    budget = c.execute("SELECT claims_used<max_claims AND deadline_at>clock_timestamp() AS ok FROM workflows WHERE id=%s", (wid,)).fetchone()['ok']
    can_retry = retry and not force_terminal and budget and t['attempt_count'] < t['max_attempts']
    if attention or (not can_retry and _unresolved(c,tid)):
        status = 'needs_attention'
        c.execute("UPDATE effects SET state='uncertain' WHERE task_id=%s AND state='prepared'", (tid,))
    elif cancelled:
        status = 'cancelled'
    elif can_retry:
        status = 'retry_wait'
    else:
        status = 'failed'
    outcome = 'retry' if status == 'retry_wait' else status
    _finish_attempt(c,t,outcome,reason)
    c.execute("UPDATE tasks SET status=%s,worker_id=NULL,lease_until=NULL,last_error=%s,available_at=clock_timestamp()+%s WHERE id=%s",
              (status,reason,timedelta(seconds=delay),tid))
    event(c,wid,tid,'task.'+status,reason=reason,generation=t['generation'])
    return status


class Store:
    def __init__(self, url=None):
        self.url = url

    def submit(self, title='Health-check endpoint', tenant='demo', profile='durable',
               remote_mode='idempotent', provider='simulated', template='software',
               max_running=2, max_claims=30, deadline_seconds=600, max_attempts=4, faults=()):
        if profile not in ('durable','naive') or remote_mode not in ('idempotent','lookup','opaque') or provider not in ('simulated','llm') or template not in ('software','research'):
            raise Conflict('invalid workflow configuration')
        if min(max_running,max_claims,deadline_seconds,max_attempts) < 1:
            raise Conflict('budgets must be positive')
        wid = uuid4()
        with tx(self.url) as c:
            c.execute("INSERT INTO tenants(id,max_running) VALUES(%s,%s) ON CONFLICT(id) DO NOTHING", (tenant,max_running))
            c.execute("INSERT INTO workflows(id,tenant_id,title,profile,remote_mode,provider,deadline_at,max_claims) VALUES(%s,%s,%s,%s,%s,%s,clock_timestamp()+%s,%s)",
                      (wid,tenant,title,profile,remote_mode,provider,timedelta(seconds=deadline_seconds),max_claims))
            tid=task_id(wid,'planner')
            c.execute("INSERT INTO tasks(id,workflow_id,task_key,kind,payload,status,max_attempts) VALUES(%s,%s,'planner','planner',%s,'ready',%s)",
                      (tid,wid,jsonb({'template':template,'title':title,'max_attempts':max_attempts}),max_attempts))
            for f in faults:
                self._set_fault(c,wid,**f)
            event(c,wid,tid,'workflow.submitted',profile=profile,template=template)
        return wid

    def set_quota(self, tenant, max_running):
        if max_running<1: raise Conflict('quota must be positive')
        with tx(self.url) as c:
            c.execute("INSERT INTO tenants(id,max_running) VALUES(%s,%s) ON CONFLICT(id) DO UPDATE SET max_running=EXCLUDED.max_running", (tenant,max_running))

    def claim(self, worker, lease_seconds=8):
        if lease_seconds<=0: raise ValueError('lease must be positive')
        with tx(self.url) as c:
            # Lock one tenant to enforce its concurrency cap. Across tenants,
            # SKIP LOCKED allows concurrent claims. Last service orders fairness.
            tenant = c.execute("""
              SELECT n.id FROM tenants n WHERE
                (SELECT count(*) FROM tasks t JOIN workflows w ON w.id=t.workflow_id
                 WHERE w.tenant_id=n.id AND t.status='running') < n.max_running
                AND EXISTS (SELECT 1 FROM workflows w JOIN tasks t ON t.workflow_id=w.id
                  WHERE w.tenant_id=n.id AND w.status='active' AND w.deadline_at>clock_timestamp()
                  AND w.claims_used<w.max_claims AND t.status='ready' AND t.kind<>'approval'
                  AND t.available_at<=clock_timestamp() AND t.attempt_count<t.max_attempts)
              ORDER BY n.last_claimed_at,n.id LIMIT 1 FOR UPDATE OF n SKIP LOCKED
            """).fetchone()
            if not tenant: return None
            w = c.execute("""
              SELECT w.* FROM workflows w WHERE w.tenant_id=%s AND w.status='active'
                AND w.deadline_at>clock_timestamp() AND w.claims_used<w.max_claims
                AND EXISTS (SELECT 1 FROM tasks t WHERE t.workflow_id=w.id AND t.status='ready'
                  AND t.kind<>'approval' AND t.available_at<=clock_timestamp() AND t.attempt_count<t.max_attempts)
              ORDER BY w.created_at,w.id LIMIT 1 FOR UPDATE OF w SKIP LOCKED
            """, (tenant['id'],)).fetchone()
            if not w: return None
            # Recheck quota after acquiring tenant lock (statement snapshots can
            # predate a concurrent claim that committed immediately before lock).
            cap=c.execute("SELECT max_running FROM tenants WHERE id=%s",(tenant['id'],)).fetchone()['max_running']
            running=c.execute("SELECT count(*) AS n FROM tasks t JOIN workflows w ON w.id=t.workflow_id WHERE w.tenant_id=%s AND t.status='running'",(tenant['id'],)).fetchone()['n']
            if running>=cap: return None
            t=c.execute("""
              SELECT * FROM tasks WHERE workflow_id=%s AND status='ready' AND kind<>'approval'
                AND available_at<=clock_timestamp() AND attempt_count<max_attempts
              ORDER BY available_at,created_at,id LIMIT 1 FOR UPDATE SKIP LOCKED
            """, (w['id'],)).fetchone()
            if not t: return None
            updated=c.execute("""UPDATE tasks SET status='running',generation=generation+1,attempt_count=attempt_count+1,
                worker_id=%s,lease_until=clock_timestamp()+%s WHERE id=%s RETURNING generation,attempt_count""",
                (worker,timedelta(seconds=lease_seconds),t['id'])).fetchone()
            c.execute("UPDATE tenants SET last_claimed_at=clock_timestamp() WHERE id=%s",(tenant['id'],))
            c.execute("UPDATE workflows SET claims_used=claims_used+1 WHERE id=%s",(w['id'],))
            c.execute("INSERT INTO attempts(task_id,generation,worker_id) VALUES(%s,%s,%s)",(t['id'],updated['generation'],worker))
            event(c,w['id'],t['id'],'task.claimed',worker=worker,generation=updated['generation'])
            return Claim(t['id'],w['id'],t['task_key'],t['kind'],t['payload'],updated['generation'],worker,w['profile'],w['remote_mode'],w['provider'],updated['attempt_count'])

    def heartbeat(self, claim, lease_seconds):
        with tx(self.url) as c:
            _owned(c,claim)
            r=c.execute("UPDATE tasks SET lease_until=clock_timestamp()+%s WHERE id=%s AND lease_until>clock_timestamp() RETURNING id",(timedelta(seconds=lease_seconds),claim.task_id)).fetchone()
            if not r: raise StaleLease('lease expired during heartbeat')

    def inputs(self, claim):
        with tx(self.url) as c:
            _owned(c,claim)
            return {r['task_key']:r['body'] for r in c.execute("SELECT p.task_key,a.body FROM dependencies d JOIN tasks p ON p.id=d.prerequisite_id JOIN artifacts a ON a.task_id=p.id WHERE d.task_id=%s",(claim.task_id,)).fetchall()}

    def complete(self, claim, body, graph=None):
        with tx(self.url) as c:
            if claim.profile=='naive' and claim.kind!='planner':
                w=_workflow(c,claim.workflow_id); t=_task(c,claim.task_id)
                if w['profile']!='naive' or t['workflow_id']!=w['id']: raise Conflict('invalid naive claim')
                if t['generation']!=claim.generation or t['status']!='running' or not t['lease_valid']:
                    event(c,w['id'],t['id'],'naive.stale_write',generation=claim.generation)
                if t['status']=='running' and t['generation']!=claim.generation:
                    _finish_attempt(c,t,'cancelled','superseded by naive stale completion')
            else:
                w,t=_owned(c,claim)
            if graph is not None:
                if t['kind']!='planner': raise Conflict('only planner may spawn')
                validate_graph(graph,{'planner'})
                for key,(kind,_) in graph.items():
                    c.execute("INSERT INTO tasks(id,workflow_id,task_key,kind,payload,status,max_attempts) VALUES(%s,%s,%s,%s,%s,'blocked',%s)",
                              (task_id(w['id'],key),w['id'],key,kind,jsonb({'title':w['title'],'key':key}),t['max_attempts']))
                for key,(_,deps) in graph.items():
                    for parent in deps:
                        c.execute("INSERT INTO dependencies(workflow_id,task_id,prerequisite_id) VALUES(%s,%s,%s)",(w['id'],task_id(w['id'],key),task_id(w['id'],parent)))
                event(c,w['id'],t['id'],'planner.spawned',children=list(graph))
            _artifact(c,t['id'],claim.generation,body,overwrite=claim.profile=='naive')
            c.execute("UPDATE attempts SET outcome='succeeded',ended_at=clock_timestamp(),error=NULL WHERE task_id=%s AND generation=%s AND outcome='running'",(t['id'],claim.generation))
            c.execute("UPDATE tasks SET status='succeeded',worker_id=NULL,lease_until=NULL,last_error=NULL WHERE id=%s",(t['id'],))
            event(c,w['id'],t['id'],'task.succeeded',generation=claim.generation)
            _refresh(c,w['id'])

    def fail(self, claim, reason, retry=False, delay=None, attention=False):
        with tx(self.url) as c:
            w,t=_owned(c,claim)
            status=_stop(c,t,reason,retry,retry_delay(t['attempt_count'],delay),attention)
            _refresh(c,w['id'])
            return status

    def tick(self):
        with tx(self.url) as c:
            ids=[r['id'] for r in c.execute("SELECT id FROM workflows WHERE status='active' ORDER BY created_at").fetchall()]
        for wid in ids:
            with tx(self.url) as c:
                w=c.execute("SELECT *,deadline_at<=clock_timestamp() AS expired FROM workflows WHERE id=%s AND status='active' FOR UPDATE SKIP LOCKED",(wid,)).fetchone()
                if not w: continue
                if w['expired']:
                    self._cancel_locked(c,w,'deadline exceeded',deadline=True)
                    continue
                expired=c.execute("SELECT * FROM tasks WHERE workflow_id=%s AND status='running' AND lease_until<=clock_timestamp() FOR UPDATE",(wid,)).fetchall()
                for t in expired:
                    _finish_attempt(c,t,'expired','lease expired')
                    event(c,wid,t['id'],'lease.expired',generation=t['generation'])
                    _stop(c,t,'lease expired',retry=True,delay=0)
                if w['claims_used']>=w['max_claims']:
                    for t in c.execute("SELECT * FROM tasks WHERE workflow_id=%s AND status IN ('ready','retry_wait') AND kind<>'approval' FOR UPDATE",(wid,)).fetchall():
                        _stop(c,t,'workflow claim budget exhausted',force_terminal=True)
                c.execute("UPDATE tasks SET status='ready' WHERE workflow_id=%s AND status='retry_wait' AND available_at<=clock_timestamp()",(wid,))
                _refresh(c,wid)

    def _cancel_locked(self,c,w,reason,deadline=False):
        wid=w['id']
        for t in c.execute("SELECT * FROM tasks WHERE workflow_id=%s AND status NOT IN ('succeeded','failed','cancelled','needs_attention') FOR UPDATE",(wid,)).fetchall():
            _stop(c,t,reason,cancelled=not deadline,force_terminal=True)
        uncertain=c.execute("SELECT 1 FROM tasks WHERE workflow_id=%s AND status='needs_attention'",(wid,)).fetchone()
        status='needs_attention' if uncertain else ('failed' if deadline else 'cancelled')
        c.execute("UPDATE workflows SET status=%s WHERE id=%s",(status,wid))
        event(c,wid,None,'workflow.'+status,reason=reason)

    def cancel(self,wid):
        with tx(self.url) as c:
            w=_workflow(c,wid)
            if w['status']!='active': raise Conflict('workflow is not active')
            self._cancel_locked(c,w,'operator cancellation')

    def proposal(self,wid):
        with tx(self.url) as c:
            row=c.execute("SELECT a.digest,a.body FROM tasks t JOIN artifacts a ON a.task_id=t.id WHERE t.workflow_id=%s AND t.task_key='review'",(wid,)).fetchone()
            return row

    def approve(self,wid,proposal_digest,actor):
        with tx(self.url) as c:
            w=_workflow(c,wid)
            t=c.execute("SELECT * FROM tasks WHERE workflow_id=%s AND task_key='approval' FOR UPDATE",(wid,)).fetchone()
            if w['status']!='active' or not t or t['status']!='ready': raise Conflict('approval is not ready')
            if not c.execute("SELECT deadline_at>clock_timestamp() AS ok FROM workflows WHERE id=%s",(wid,)).fetchone()['ok']: raise Conflict('deadline exceeded')
            p=c.execute("SELECT a.digest,a.body FROM tasks r JOIN artifacts a ON a.task_id=r.id WHERE r.workflow_id=%s AND r.task_key='review'",(wid,)).fetchone()
            if not p or p['digest']!=proposal_digest: raise Conflict('proposal digest mismatch')
            if not actor.strip(): raise Conflict('approval actor is required')
            body={'proposal_digest':p['digest'],'approved_by':actor,'proposal':p['body']}
            c.execute("INSERT INTO approvals(task_id,proposal_digest,approved_by) VALUES(%s,%s,%s)",(t['id'],proposal_digest,actor))
            _artifact(c,t['id'],0,body)
            c.execute("UPDATE tasks SET status='succeeded' WHERE id=%s",(t['id'],))
            event(c,wid,t['id'],'approval.granted',actor=actor,digest=proposal_digest)
            _refresh(c,wid)

    def prepare_effect(self,claim,key,request):
        with tx(self.url) as c:
            _owned(c,claim)
            eid=effect_id(claim.task_id,key)
            r=c.execute("SELECT * FROM effects WHERE effect_id=%s",(eid,)).fetchone()
            if r:
                if r['request_digest']!=digest(request): raise Conflict('effect key reused with changed payload')
                return r,False
            r=c.execute("INSERT INTO effects(effect_id,task_id,effect_key,request_digest,request_body,state) VALUES(%s,%s,%s,%s,%s,'prepared') RETURNING *",(eid,claim.task_id,key,digest(request),jsonb(request))).fetchone()
            event(c,claim.workflow_id,claim.task_id,'effect.prepared',effect_id=str(eid))
            return r,True

    def confirm_effect(self,claim,eid,remote_id):
        with tx(self.url) as c:
            _owned(c,claim)
            r=c.execute("UPDATE effects SET state='confirmed',remote_id=%s,confirmed_at=clock_timestamp() WHERE effect_id=%s AND task_id=%s AND (state<>'confirmed' OR remote_id=%s) RETURNING effect_id",(remote_id,eid,claim.task_id,remote_id)).fetchone()
            if not r: raise Conflict('effect missing or remote ID conflict')
            event(c,claim.workflow_id,claim.task_id,'effect.confirmed',effect_id=str(eid),remote_id=remote_id)

    def _set_fault(self,c,wid,task_key,point,action,remaining=1):
        from .faults import validate_fault
        validate_fault(point,action,remaining)
        c.execute("INSERT INTO faults(workflow_id,task_key,point,action,remaining) VALUES(%s,%s,%s,%s,%s) ON CONFLICT(workflow_id,task_key,point) DO UPDATE SET action=EXCLUDED.action,remaining=EXCLUDED.remaining",(wid,task_key,point,action,remaining))

    def set_fault(self,wid,**fault):
        with tx(self.url) as c:
            w=_workflow(c,wid)
            if w['status']!='active': raise Conflict('workflow is not active')
            self._set_fault(c,wid,**fault)

    def consume_fault(self,claim,point):
        with tx(self.url) as c:
            _owned(c,claim)
            r=c.execute("UPDATE faults SET remaining=remaining-1 WHERE workflow_id=%s AND task_key=%s AND point=%s AND remaining>0 RETURNING action",(claim.workflow_id,claim.key,point)).fetchone()
            if r: event(c,claim.workflow_id,claim.task_id,'fault.injected',point=point,action=r['action'],generation=claim.generation)
            return r['action'] if r else None

    def reject_stale(self,claim):
        with tx(self.url) as c:
            _workflow(c,claim.workflow_id)
            event(c,claim.workflow_id,claim.task_id,'lease.stale_rejected',generation=claim.generation,worker=claim.worker_id)

    def list(self):
        with tx(self.url) as c:
            return c.execute("SELECT * FROM workflows ORDER BY created_at DESC LIMIT 100").fetchall()

    def detail(self,wid):
        with tx(self.url) as c:
            c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            w=c.execute("SELECT * FROM workflows WHERE id=%s",(wid,)).fetchone()
            if not w: raise Conflict('workflow not found')
            result={'workflow':w}
            for table,sql in {
                'tasks':'SELECT * FROM tasks WHERE workflow_id=%s ORDER BY created_at,task_key',
                'dependencies':'SELECT * FROM dependencies WHERE workflow_id=%s',
                'attempts':'SELECT a.* FROM attempts a JOIN tasks t ON t.id=a.task_id WHERE t.workflow_id=%s ORDER BY a.started_at',
                'artifacts':'SELECT a.* FROM artifacts a JOIN tasks t ON t.id=a.task_id WHERE t.workflow_id=%s ORDER BY a.created_at',
                'approvals':'SELECT a.* FROM approvals a JOIN tasks t ON t.id=a.task_id WHERE t.workflow_id=%s',
                'effects':'SELECT e.* FROM effects e JOIN tasks t ON t.id=e.task_id WHERE t.workflow_id=%s',
                'events':'SELECT * FROM events WHERE workflow_id=%s ORDER BY id',
                'faults':'SELECT * FROM faults WHERE workflow_id=%s',
            }.items(): result[table]=c.execute(sql,(wid,)).fetchall()
            return result

    def metrics(self):
        with tx(self.url) as c:
            return {'tasks':c.execute("SELECT status,count(*) AS n FROM tasks GROUP BY status").fetchall(),
                    'events':c.execute("SELECT kind,count(*) AS n FROM events GROUP BY kind").fetchall(),
                    'effects':c.execute("SELECT state,count(*) AS n FROM effects GROUP BY state").fetchall(),
                    'workers':c.execute("SELECT count(DISTINCT worker_id) AS n FROM tasks WHERE status='running' AND lease_until>clock_timestamp()").fetchone()['n']}

    def resolve(self,wid,remote_id,actor,evidence):
        """Record an operator's independently verified outcome; never resend."""
        if not actor.strip() or not evidence.strip() or not remote_id.strip():
            raise Conflict('remote ID, actor and independent evidence required')
        with tx(self.url) as c:
            w=_workflow(c,wid)
            if w['status']!='needs_attention': raise Conflict('workflow is not waiting for reconciliation')
            t=c.execute("SELECT * FROM tasks WHERE workflow_id=%s AND kind='publish' AND status='needs_attention' FOR UPDATE",(wid,)).fetchone()
            if not t: raise Conflict('no uncertain publication')
            e=c.execute("SELECT * FROM effects WHERE task_id=%s AND state='uncertain' FOR UPDATE",(t['id'],)).fetchone()
            if not e: raise Conflict('no uncertain external effect')
            c.execute("UPDATE effects SET state='confirmed',remote_id=%s,confirmed_at=clock_timestamp() WHERE effect_id=%s",(remote_id,e['effect_id']))
            _artifact(c,t['id'],t['generation'],{'remote_id':remote_id,'effect_id':str(e['effect_id']),'operator_reconciled':True})
            c.execute("UPDATE tasks SET status='succeeded',last_error=NULL WHERE id=%s",(t['id'],))
            event(c,wid,t['id'],'effect.operator_confirmed',actor=actor,evidence=evidence,remote_id=remote_id)
            # This lab's external mutation is a leaf; do not reopen cancelled or
            # deadline-expired work. For a live workflow, recompute its result.
            halted=c.execute("SELECT detail->>'reason' AS reason FROM events WHERE workflow_id=%s AND kind='workflow.needs_attention' AND detail ? 'reason' ORDER BY id DESC LIMIT 1",(wid,)).fetchone()
            if halted:
                status='cancelled' if halted['reason']=='operator cancellation' else 'failed'
                c.execute("UPDATE workflows SET status=%s WHERE id=%s",(status,wid))
                event(c,wid,None,'workflow.'+status,reason='operator reconciled halted workflow')
            else:
                c.execute("UPDATE workflows SET status='active' WHERE id=%s",(wid,))
                _refresh(c,wid)
