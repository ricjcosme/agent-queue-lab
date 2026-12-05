from __future__ import annotations
import json
import logging
import time
from pathlib import Path
from uuid import UUID
import typer
from .db import migrate as apply_migrations
from .store import Store
from .worker import run_worker, run_scheduler
from .scenarios import CASES, run, api

app=typer.Typer(no_args_is_help=True)


def out(value): typer.echo(json.dumps(value,default=str,indent=2))


@app.command()
def migrate(): apply_migrations(); typer.echo('Migrations applied')


@app.command()
def worker():
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    run_worker()


@app.command()
def scheduler():
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    run_scheduler()


@app.command()
def submit(title: str='Health-check endpoint', tenant: str='demo', profile: str='durable', remote_mode: str='idempotent', provider: str='simulated', template: str='software', spec: Path | None=None):
    data={'title':title,'tenant':tenant,'profile':profile,'remote_mode':remote_mode,'provider':provider,'template':template}
    if spec: data.update(json.loads(spec.read_text()))
    out(api('POST','/workflows',json=data))


@app.command('list')
def list_workflows(): out(api('GET','/workflows'))


@app.command()
def status(workflow: UUID): out(api('GET','/workflows/'+str(workflow)))


@app.command()
def approve(workflow: UUID, digest: str, actor: str='cli-operator'):
    out(api('POST',f'/workflows/{workflow}/approve',json={'proposal_digest':digest,'actor':actor}))


@app.command()
def proposal(workflow: UUID): out(api('GET',f'/workflows/{workflow}/proposal'))


@app.command()
def cancel(workflow: UUID): out(api('POST',f'/workflows/{workflow}/cancel'))


@app.command()
def fault(workflow: UUID,task_key: str,point: str,action: str,remaining: int=1):
    out(api('POST',f'/workflows/{workflow}/faults',json={'task_key':task_key,'point':point,'action':action,'remaining':remaining}))


@app.command()
def resolve(workflow: UUID,remote_id: str,evidence: str,actor: str='cli-operator'):
    out(api('POST',f'/workflows/{workflow}/resolve',json={'remote_id':remote_id,'evidence':evidence,'actor':actor}))


@app.command()
def quota(tenant: str,max_running: int): out(api('PUT',f'/tenants/{tenant}/quota',json={'max_running':max_running}))


@app.command()
def scenario(name: str,profile: str='durable',timeout: int=150):
    if name=='all':
        for case in CASES: run(case,profile,timeout)
    elif name=='list': out(CASES)
    else: run(name,profile,timeout)


@app.command()
def compare(timeout: int=150):
    for name in ('duplicate-effect','stale-worker'):
        for profile in ('naive','durable'): run(name,profile,timeout)


if __name__=='__main__': app()
