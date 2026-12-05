from __future__ import annotations
import logging
import os
import socket
import threading
import time
from uuid import uuid4
from .effects import publish
from .faults import apply
from .model import (Conflict, Retryable, StaleLease, Terminal, Uncertain,
                    SOFTWARE_GRAPH, RESEARCH_GRAPH)
from .providers import simulated, llm
from .store import Store

log=logging.getLogger(__name__)


class Heartbeat:
    def __init__(self,store,claim,lease_seconds):
        self.store,self.claim,self.lease_seconds=store,claim,lease_seconds
        self.done=threading.Event()
        self.thread=threading.Thread(target=self.run,daemon=True)

    def run(self):
        while not self.done.wait(max(.05,self.lease_seconds/3)):
            try: self.store.heartbeat(self.claim,self.lease_seconds)
            except StaleLease: return
            except Exception: log.warning('heartbeat failed',exc_info=True)

    def start(self): self.thread.start()
    def stop(self):
        self.done.set()
        self.thread.join()


def execute(store,claim,lease_seconds):
    hb=Heartbeat(store,claim,lease_seconds)
    hb.start()
    try:
        apply(store.consume_fault(claim,'after_claim'),hb,lease_seconds)
        inputs=store.inputs(claim)
        graph=None
        if claim.kind=='planner':
            graph=SOFTWARE_GRAPH if claim.payload['template']=='software' else RESEARCH_GRAPH
            body={'plan':{k:{'kind':v[0],'requires':v[1]} for k,v in graph.items()},'title':claim.payload['title']}
        elif claim.kind=='publish':
            body=publish(store,claim,inputs['approval'],hb,lease_seconds)
        else:
            provider=llm if claim.provider=='llm' else simulated
            body=provider(claim.kind,claim.payload['title'],inputs,claim.key)
        # Keep a visible generation in the artifact for stale-write comparisons.
        body={**body,'executed_generation':claim.generation}
        apply(store.consume_fault(claim,'before_complete'),hb,lease_seconds)
        store.complete(claim,body,graph)
    except StaleLease:
        store.reject_stale(claim)
    except (Retryable,Terminal,Uncertain,Conflict) as e:
        try:
            store.fail(claim,str(e),retry=isinstance(e,Retryable),delay=getattr(e,'delay',None),attention=isinstance(e,Uncertain))
        except StaleLease: store.reject_stale(claim)
    finally:
        hb.stop()


def run_worker():
    store=Store()
    worker=f'{socket.gethostname()}:{uuid4().hex[:8]}'
    lease=float(os.getenv('LEASE_SECONDS','8'))
    poll=float(os.getenv('POLL_SECONDS','.25'))
    log.info('worker %s started',worker)
    while True:
        try:
            claim=store.claim(worker,lease)
            if claim: execute(store,claim,lease)
            else: time.sleep(poll)
        except Exception:
            # Unknown exceptions are not blindly acknowledged. The durable lease
            # expires and the scheduler decides whether retry remains safe.
            log.exception('worker loop failed; lease recovery will handle unfinished work')
            time.sleep(max(poll,1))


def run_scheduler():
    store=Store()
    while True:
        try: store.tick()
        except Exception: log.exception('scheduler tick failed')
        time.sleep(float(os.getenv('POLL_SECONDS','.25')))
