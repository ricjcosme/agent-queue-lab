from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4
import httpx
import pytest
from agent_queue import effects
from agent_queue.model import Claim, digest, effect_id, Uncertain, Retryable, Conflict


def setup(mode='idempotent',fresh=True,state='prepared',profile='durable'):
    claim=Claim(uuid4(),uuid4(),'publish','publish',{},1,'worker',profile,mode,'simulated',1)
    approval={'proposal':{'files':{}},'proposal_digest':digest({'files':{}})}
    req={'workflow_id':str(claim.workflow_id),'proposal_digest':approval['proposal_digest'],'proposal':approval['proposal']}
    eid=effect_id(claim.task_id,'create-pull')
    record={'effect_id':eid,'request_digest':digest(req),'state':state,'remote_id':'existing' if state=='confirmed' else None}
    store=Mock();store.prepare_effect.return_value=(record,fresh);store.consume_fault.return_value=None
    return store,claim,approval,record


def test_idempotent_reuses_stable_key(monkeypatch):
    store,claim,approval,rec=setup(fresh=False)
    remote=Mock(return_value=httpx.Response(200,json={'id':'one','request_digest':rec['request_digest']}))
    monkeypatch.setattr(effects,'_remote_request',remote)
    result=effects.publish(store,claim,approval,Mock(),8)
    assert result['reconciled'] and result['remote_id']=='one'
    assert remote.call_args.kwargs['json']['correlation']==str(rec['effect_id'])
    store.confirm_effect.assert_called_once_with(claim,rec['effect_id'],'one')


def test_confirmed_effect_replay_never_calls_remote(monkeypatch):
    store,claim,approval,rec=setup(fresh=False,state='confirmed')
    remote=Mock();monkeypatch.setattr(effects,'_remote_request',remote)
    assert effects.publish(store,claim,approval,Mock(),8)['remote_id']=='existing'
    remote.assert_not_called()


def test_lookup_reconciles_without_resending(monkeypatch):
    store,claim,approval,rec=setup('lookup',False)
    remote=Mock(return_value=httpx.Response(200,json={'matches':[{'id':'one','request_digest':rec['request_digest']}]}))
    monkeypatch.setattr(effects,'_remote_request',remote)
    assert effects.publish(store,claim,approval,Mock(),8)['remote_id']=='one'
    assert remote.call_count==1 and remote.call_args.args[0]=='GET'


@pytest.mark.parametrize('matches',[[],[{'id':'x','request_digest':'bad'}],[{'id':'x','request_digest':'x'},{'id':'y','request_digest':'y'}]])
def test_lookup_not_proof_of_absence(monkeypatch,matches):
    store,claim,approval,rec=setup('lookup',False)
    remote=Mock(return_value=httpx.Response(200,json={'matches':matches}))
    monkeypatch.setattr(effects,'_remote_request',remote)
    with pytest.raises(Uncertain): effects.publish(store,claim,approval,Mock(),8)
    assert remote.call_count==1 and remote.call_args.args[0]=='GET'
    store.confirm_effect.assert_not_called()


def test_opaque_recovery_is_quarantined(monkeypatch):
    store,claim,approval,rec=setup('opaque',False)
    remote=Mock();monkeypatch.setattr(effects,'_remote_request',remote)
    with pytest.raises(Uncertain): effects.publish(store,claim,approval,Mock(),8)
    remote.assert_not_called()


def test_lost_response_is_not_acknowledged(monkeypatch):
    store,claim,approval,rec=setup()
    remote=Mock(return_value=httpx.Response(503))
    monkeypatch.setattr(effects,'_remote_request',remote)
    with pytest.raises(Retryable): effects.publish(store,claim,approval,Mock(),8)
    store.confirm_effect.assert_not_called()


def test_approval_digest_mismatch_prevents_remote_call(monkeypatch):
    store,claim,approval,rec=setup();approval['proposal']={'changed':True}
    remote=Mock();monkeypatch.setattr(effects,'_remote_request',remote)
    with pytest.raises(Conflict): effects.publish(store,claim,approval,Mock(),8)
    remote.assert_not_called();store.prepare_effect.assert_not_called()
