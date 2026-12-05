#!/usr/bin/env bash
# Real Compose interruption, not the simulated heartbeat outage.
set -euo pipefail
mode=${1:-restart}
case "$mode" in restart|db-outage) ;; *) echo 'Usage: recovery.sh restart|db-outage' >&2; exit 2;; esac
# The script acts on the current lab project only. Do not run against production.
wid=$(docker compose exec -T api python - "$mode" <<'PY'
import sys,time
from uuid import uuid4
from agent_queue.scenarios import api,fault
mode=sys.argv[1]
spec={'tenant':'recovery-'+uuid4().hex,'deadline_seconds':900}
if mode=='db-outage': spec['faults']=[fault('developer','before_complete','pause')]
wid=api('POST','/workflows',json=spec)['id']
end=time.monotonic()+90
while time.monotonic()<end:
    d=api('GET','/workflows/'+wid)
    if mode=='restart' and any(t['kind']=='approval' and t['status']=='ready' for t in d['tasks']):
        print(wid);break
    if mode=='db-outage' and any(e['kind']=='fault.injected' and e['detail']['action']=='pause' for e in d['events']):
        print(wid);break
    time.sleep(.2)
else: raise RuntimeError('failed to reach interruption boundary')
PY
)
echo "Interrupting $mode workflow $wid"
if [ "$mode" = restart ]; then
  before=$(docker compose exec -T api python - "$wid" <<'PY'
import sys,json
from agent_queue.scenarios import api
print(json.dumps(sorted((a['task_id'],a['digest']) for a in api('GET','/workflows/'+sys.argv[1])['artifacts'])))
PY
)
  docker compose stop worker scheduler api mock-git db remote-db
  docker compose up -d --wait
else
  before='[]'
  lease=$(docker compose exec -T api python -c 'import os; print(float(os.getenv("LEASE_SECONDS","8"))*2+3)')
  # Restore DB on error/interruption; never remove its volume.
  trap 'docker compose up -d db >/dev/null 2>&1 || true' EXIT
  docker compose stop db
  sleep "$lease"
  docker compose up -d --wait db
fi
docker compose exec -T api python - "$wid" "$mode" "$before" <<'PY'
import sys,json,time
from agent_queue.scenarios import api,inspect_remote,check
wid,mode,before=sys.argv[1:];before=dict(json.loads(before))
end=time.monotonic()+180
while time.monotonic()<end:
    d=api('GET','/workflows/'+wid)
    for a in d['artifacts']:
        if a['task_id'] in before: check(a['digest']==before[a['task_id']],'durable artifact changed')
    if any(t['kind']=='approval' and t['status']=='ready' for t in d['tasks']):
        p=api('GET','/workflows/'+wid+'/proposal')
        api('POST','/workflows/'+wid+'/approve',json={'proposal_digest':p['digest'],'actor':'restart-scenario'})
    if d['workflow']['status']!='active': break
    time.sleep(.2)
else: raise RuntimeError('recovery timed out')
check(d['workflow']['status']=='succeeded','workflow did not succeed')
check(inspect_remote(wid)['count']==1,'incorrect remote mutation count')
check(set(before)<=set(a['task_id'] for a in d['artifacts']),'artifacts lost')
if mode=='db-outage': check(any(e['kind']=='lease.expired' for e in d['events']),'no recovered lease')
print(json.dumps({'scenario':mode,'workflow':wid,'assertions':'passed'}))
PY
