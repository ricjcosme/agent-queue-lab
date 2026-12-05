import json
from uuid import uuid4
import pytest
from agent_queue.model import (digest, task_id, effect_id, retry_delay, validate_graph,
                               SOFTWARE_GRAPH, RESEARCH_GRAPH)
from agent_queue.faults import validate_fault
from agent_queue.providers import simulated
from agent_queue.scenarios import CASES


def test_stable_identity_and_digest():
    w=uuid4(); t=task_id(w,'publish')
    assert t==task_id(w,'publish') and t!=task_id(w,'review')
    assert effect_id(t,'create')==effect_id(t,'create')
    assert effect_id(t,'create')!=effect_id(t,'delete')
    assert digest({'a':1,'b':2})==digest({'b':2,'a':1})
    assert digest({'a':1})!=digest({'a':2})
    with pytest.raises(ValueError): digest(float('nan'))


@pytest.mark.parametrize('graph',[SOFTWARE_GRAPH,RESEARCH_GRAPH])
def test_valid_graph(graph): validate_graph(graph,{'planner'})


@pytest.mark.parametrize('graph',[{'a':('x',['b']),'b':('x',['a'])},{'a':('x',['missing'])},{'planner':('x',[])}])
def test_invalid_graph(graph):
    with pytest.raises(ValueError): validate_graph(graph,{'planner'})


def test_retry_backoff():
    assert [retry_delay(n) for n in range(1,6)]==[1,2,4,8,16]
    assert retry_delay(100)==60
    assert retry_delay(1,400)==300
    assert retry_delay(1,-5)==0


def test_fault_contract():
    for spec in CASES.values():
        for f in spec.get('faults',[]): validate_fault(f['point'],f['action'],f['remaining'])
    with pytest.raises(ValueError): validate_fault('after_claim','lose_response',1)
    with pytest.raises(ValueError): validate_fault('after_claim','crash',0)


def test_simulated_artifacts():
    from agent_queue.providers import simulated
    developer=simulated('developer','health',{},'developer')
    tests=simulated('tests','health',{},'tests')
    review=simulated('review','health',{'developer':developer,'tests':tests},'review')
    assert set(review['files'])=={'health.py','test_health.py'}
    # Only the built-in deterministic source is compiled; never execute LLM code.
    for filename,source in review['files'].items(): compile(source,filename,'exec')
