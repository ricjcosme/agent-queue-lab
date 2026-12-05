from __future__ import annotations
import json
import os
import httpx
from .model import Retryable, Terminal


def simulated(kind, title, inputs, key):
    if kind=='developer':
        return {'files':{'health.py':'def health():\n    return {"status": "ok"}\n'},'summary':'Implemented a health response.'}
    if kind=='tests':
        return {'files':{'test_health.py':'from health import health\n\ndef test_health():\n    assert health() == {"status": "ok"}\n'},'summary':'Added a deterministic test.'}
    if kind=='review':
        files={**inputs['developer']['files'],**inputs['tests']['files']}
        return {'title':title,'files':files,'review':'Deterministic simulated review; no generated code was executed.'}
    if kind=='research':
        return {'source':key,'finding':f'Simulated finding for {title}','synthetic':True}
    if kind=='synthesis':
        return {'title':title,'findings':list(inputs.values()),'review':'Synthetic research; not a factual external investigation.'}
    raise Terminal(f'unknown agent kind {kind}')


def llm(kind,title,inputs,key):
    base=os.getenv('LLM_BASE_URL','').rstrip('/')
    model=os.getenv('LLM_MODEL','')
    if not base or not model: raise Terminal('LLM_BASE_URL and LLM_MODEL are required')
    token=os.getenv('LLM_API_KEY','')
    headers={'Authorization':f'Bearer {token}'} if token else {}
    prompt={'kind':kind,'title':title,'inputs':inputs,'key':key}
    try:
        r=httpx.post(base+'/chat/completions',headers=headers,json={
            'model':model,'messages':[
                {'role':'system','content':'Return one JSON object. For developer/tests return files (object of filenames to source text) and summary. For review return title, files and review. For research return source and finding. For synthesis return title, findings and review. Do not execute code or claim tests ran.'},
                {'role':'user','content':json.dumps(prompt)}], 'response_format':{'type':'json_object'}},timeout=60)
    except httpx.RequestError as e: raise Retryable('LLM transport failure') from e
    if r.status_code==429:
        try: delay=float(r.headers.get('Retry-After','1'))
        except ValueError: delay=1
        raise Retryable('LLM rate limit',delay)
    if r.status_code>=500: raise Retryable(f'LLM HTTP {r.status_code}')
    if r.status_code>=400: raise Terminal(f'LLM HTTP {r.status_code}')
    try:
        body=json.loads(r.json()['choices'][0]['message']['content'])
        if not isinstance(body,dict): raise ValueError('not an object')
        required={'developer':('files','summary'),'tests':('files','summary'),'review':('files','review'),'research':('source','finding'),'synthesis':('findings','review')}[kind]
        if not all(k in body for k in required): raise ValueError('missing fields')
        if 'files' in body and (not isinstance(body['files'],dict) or not all(isinstance(k,str) and isinstance(v,str) for k,v in body['files'].items())): raise ValueError('invalid files')
        return body
    except (ValueError,KeyError,IndexError,TypeError) as e: raise Terminal('invalid LLM output') from e
