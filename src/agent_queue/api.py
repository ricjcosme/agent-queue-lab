from pathlib import Path
from uuid import UUID
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from prometheus_client import CollectorRegistry, Gauge, generate_latest, CONTENT_TYPE_LATEST
from .db import tx
from .model import Conflict
from .store import Store

app=FastAPI(title='Agent Queue Lab',version='0.1.0')
store=Store()
static=Path(__file__).parent/'dashboard'
app.mount('/static',StaticFiles(directory=static),name='static')


class Fault(BaseModel):
    task_key: str
    point: str
    action: str
    remaining: int=Field(default=1,ge=1,le=20)


class Submission(BaseModel):
    title: str=Field(default='Health-check endpoint',min_length=1,max_length=500)
    tenant: str=Field(default='demo',min_length=1,max_length=100)
    profile: str='durable'
    remote_mode: str='idempotent'
    provider: str='simulated'
    template: str='software'
    max_running: int=Field(default=2,ge=1,le=20)
    max_claims: int=Field(default=30,ge=1,le=1000)
    deadline_seconds: int=Field(default=600,ge=1,le=86400)
    max_attempts: int=Field(default=4,ge=1,le=20)
    faults: list[Fault]=Field(default_factory=list,max_length=20)


class Approval(BaseModel):
    proposal_digest: str=Field(min_length=64,max_length=64)
    actor: str=Field(min_length=1,max_length=100)


class Quota(BaseModel):
    max_running: int=Field(ge=1,le=20)


@app.exception_handler(Conflict)
def conflict(request: Request,exc: Conflict): return JSONResponse({'detail':str(exc)},status_code=409)


@app.exception_handler(ValueError)
def bad_value(request: Request,exc: ValueError): return JSONResponse({'detail':str(exc)},status_code=422)


@app.get('/')
def dashboard(): return FileResponse(static/'index.html')


@app.get('/health')
def health():
    with tx() as c: c.execute('SELECT 1 FROM schema_migrations LIMIT 1')
    return {'ok':True}


@app.post('/api/workflows',status_code=201)
def submit(spec: Submission): return {'id':store.submit(**spec.model_dump())}


@app.get('/api/workflows')
def workflows(): return store.list()


@app.get('/api/workflows/{wid}')
def detail(wid: UUID): return store.detail(wid)


@app.get('/api/workflows/{wid}/proposal')
def proposal(wid: UUID):
    result=store.proposal(wid)
    if not result: raise HTTPException(404,'proposal not available')
    return result


@app.post('/api/workflows/{wid}/approve')
def approve(wid: UUID, approval: Approval):
    store.approve(wid,approval.proposal_digest,approval.actor)
    return {'ok':True}


@app.post('/api/workflows/{wid}/cancel')
def cancel(wid: UUID):
    store.cancel(wid)
    return {'ok':True}


@app.post('/api/workflows/{wid}/faults')
def fault(wid: UUID, f: Fault):
    store.set_fault(wid,**f.model_dump())
    return {'ok':True}


@app.put('/api/tenants/{tenant}/quota')
def quota(tenant: str, q: Quota):
    store.set_quota(tenant,q.max_running)
    return {'ok':True}


@app.get('/api/metrics')
def metrics(): return store.metrics()


@app.get('/metrics')
def prometheus():
    values=store.metrics()
    registry=CollectorRegistry()
    for key,label,name in [('tasks','status','aql_tasks'),('events','kind','aql_persisted_events'),('effects','state','aql_effects')]:
        gauge=Gauge(name,'Persisted '+key,[label],registry=registry)
        for row in values[key]: gauge.labels(row[label]).set(row['n'])
    Gauge('aql_active_worker_leases','Workers currently holding unexpired leases',registry=registry).set(values['workers'])
    return Response(generate_latest(registry),media_type=CONTENT_TYPE_LATEST)


class Resolution(BaseModel):
    remote_id: str=Field(min_length=1,max_length=200)
    actor: str=Field(min_length=1,max_length=100)
    evidence: str=Field(min_length=1,max_length=2000)


@app.post('/api/workflows/{wid}/resolve')
def resolve(wid: UUID, resolution: Resolution):
    store.resolve(wid,**resolution.model_dump())
    return {'ok':True}
