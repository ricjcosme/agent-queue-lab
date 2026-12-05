'use strict';
const $=id=>document.getElementById(id);
let selected=null, busy=false, detailData=null;
const faultPoints={after_claim:['crash','pause','retry','invalid','db_disconnect'],before_complete:['crash','pause','retry','invalid','db_disconnect'],after_prepare:['crash','pause','db_disconnect'],remote_response:['lose_response'],after_remote:['crash','pause','db_disconnect'],after_confirm:['crash']};
const fault=(task_key,point,action,remaining=1)=>({task_key,point,action,remaining});
const scenarios={
 'Worker crash':{faults:[fault('developer','after_claim','crash')]},
 'Stale worker':{faults:[fault('developer','before_complete','pause')]},
 'Planner crash':{faults:[fault('planner','before_complete','crash')]},
 'Duplicate remote effect':{faults:[fault('publish','after_remote','crash')]},
 'Lost response':{faults:[fault('publish','remote_response','lose_response')]},
 'Lookup-only reconciliation':{remote_mode:'lookup',faults:[fault('publish','remote_response','lose_response')]},
 'Opaque remote ambiguity':{remote_mode:'opaque',faults:[fault('publish','remote_response','lose_response')]},
 'Lookup returns no match':{remote_mode:'lookup',faults:[fault('publish','after_prepare','crash')]},
 'Retryable rate limit':{faults:[fault('developer','after_claim','retry')]},
 'Invalid output':{faults:[fault('developer','after_claim','invalid')]},
 'Retry budget exhausted':{max_attempts:2,faults:[fault('developer','after_claim','retry',2)]},
 'Simulated DB disconnect':{faults:[fault('developer','before_complete','db_disconnect')]},
};
function el(tag,txt,cls){const node=document.createElement(tag);if(txt!==undefined)node.textContent=String(txt);if(cls)node.className=cls;return node;}
function option(value){const o=el('option',value);o.value=value;return o;}
function msg(text){$('message').textContent=text;}
async function request(path,method='GET',body){const r=await fetch('/api'+path,{method,headers:body?{'Content-Type':'application/json'}:{},body:body?JSON.stringify(body):undefined});if(!r.ok)throw Error(`${r.status}: ${(await r.text()).slice(0,600)}`);return r.json();}
async function act(fn){if(busy)return;busy=true;try{await fn();msg('Operation accepted.');}catch(e){msg(e.message);}finally{busy=false;await refresh();}}
function button(text,callback,cls){const b=el('button',text,cls);b.type='button';b.addEventListener('click',()=>act(callback));return b;}
function table(headers,rows){const wrap=el('div',undefined,'tablewrap'),t=el('table'),h=el('thead'),hr=el('tr');headers.forEach(x=>hr.append(el('th',x)));h.append(hr);t.append(h);const b=el('tbody');rows.forEach(row=>{const tr=el('tr');row.forEach(x=>{const td=el('td');td.append(x instanceof Node?x:document.createTextNode(String(x??'—')));tr.append(td);});b.append(tr);});t.append(b);wrap.append(t);return wrap;}
function status(s){return el('span',s,'status '+s);}
function jsonDetails(title,data){const d=el('details');d.append(el('summary',title),el('pre',JSON.stringify(data,null,2)));return d;}
function renderMetrics(m){const counts=Object.fromEntries(m.tasks.map(x=>[x.status,x.n])),events=Object.fromEntries(m.events.map(x=>[x.kind,x.n]));const values={'Total tasks':m.tasks.reduce((n,x)=>n+x.n,0),'Active leased workers':m.workers,'Expired leases':events['lease.expired']||0,'Stale writes rejected':events['lease.stale_rejected']||0,'Needs attention':counts.needs_attention||0};$('metrics').replaceChildren(...Object.entries(values).map(([k,v])=>{const b=el('div',undefined,'metric');b.append(el('span',k),el('strong',v));return b;}));}
function renderList(list){$('workflows').replaceChildren(...list.map(w=>{const b=el('button',undefined,'workflow'+(w.id===selected?' active':''));b.append(el('span',w.title),el('small',`${w.profile} · ${w.tenant_id} · ${w.status}`));b.onclick=()=>{selected=w.id;detailData=null;refresh();};return b;}));}
function renderDetail(d){const w=d.workflow,tasks=d.tasks,byId=Object.fromEntries(tasks.map(t=>[t.id,t.task_key]));const root=$('detail');const open=new Set([...root.querySelectorAll('details[open] summary')].map(e=>e.textContent));root.replaceChildren(el('h2',w.title),status(w.status),el('p',`${w.id} · ${w.profile} · ${w.remote_mode} · claims ${w.claims_used}/${w.max_claims}`,'muted'));
 const actions=el('div',undefined,'actions');if(w.status==='active')actions.append(button('Cancel workflow',()=>request(`/workflows/${w.id}/cancel`,'POST'),'secondary'));
 const approval=tasks.find(t=>t.kind==='approval'&&t.status==='ready');const review=tasks.find(t=>t.task_key==='review');const artifact=review&&d.artifacts.find(a=>a.task_id===review.id);
 if(approval&&artifact){root.append(el('h3','Approval required'),jsonDetails('Review proposal — '+artifact.digest,artifact.body));actions.append(button('Approve this exact digest',()=>request(`/workflows/${w.id}/approve`,'POST',{proposal_digest:artifact.digest,actor:'dashboard-operator'})));}
 if(w.status==='needs_attention'){root.append(el('p','Remote outcome is uncertain. Automatic resubmission is disabled. Verify the remote outcome independently; use the resolve CLI/API to record evidence.','muted'));}
 root.append(actions,el('h3','Task graph'));const graph=el('div',undefined,'graph');tasks.forEach(t=>{const deps=d.dependencies.filter(x=>x.task_id===t.id).map(x=>byId[x.prerequisite_id]);graph.append(el('span',`${deps.length?deps.join(' + ')+' → ':''}${t.task_key} [${t.status}]`,'node'));});root.append(graph,el('h3','Tasks'),table(['Task','State','Generation','Attempts','Worker','Error'],tasks.map(t=>[t.task_key,status(t.status),t.generation,`${t.attempt_count}/${t.max_attempts}`,t.worker_id,t.last_error])));
 root.append(el('h3','Attempts'),table(['Task','Generation','Worker','Outcome','Started'],d.attempts.map(a=>[byId[a.task_id],a.generation,a.worker_id,status(a.outcome),a.started_at])));
 root.append(el('h3','External effects'),table(['Task','Effect ID','State','Remote ID'],d.effects.map(e=>[byId[e.task_id],e.effect_id,status(e.state),e.remote_id])));
 root.append(el('h3','Artifacts'));d.artifacts.forEach(a=>root.append(jsonDetails(`${byId[a.task_id]} · generation ${a.generation}`,a)));
 root.append(el('h3','Event stream'));const events=el('div',undefined,'events');events.append(table(['Time','Event','Task','Detail'],d.events.slice().reverse().map(e=>[e.at,e.kind,byId[e.task_id],JSON.stringify(e.detail)])));root.append(events);
 root.querySelectorAll('details').forEach(e=>{if(open.has(e.querySelector('summary').textContent))e.open=true;});
 $('controls').hidden=w.status!=='active';const current=$('fault-task').value;const keys=[...new Set(['planner','developer','tests','research-a','research-b','review','publish',...tasks.map(t=>t.task_key)])];$('fault-task').replaceChildren(...keys.map(option));if(keys.includes(current))$('fault-task').value=current;}
async function refresh(){if(busy)return;try{const [list,metrics]=await Promise.all([request('/workflows'),request('/metrics')]);renderList(list);renderMetrics(metrics);const id=selected;if(id){const d=await request('/workflows/'+id);if(id===selected){detailData=d;renderDetail(d);}}}catch(e){msg(e.message);}}
$('scenario').append(...Object.keys(scenarios).map(option));$('fault-point').append(...Object.keys(faultPoints).map(option));function updateActions(){$('fault-action').replaceChildren(...faultPoints[$('fault-point').value].map(option));}updateActions();$('fault-point').onchange=updateActions;
$('submit-form').onsubmit=e=>{e.preventDefault();act(async()=>{const body=Object.fromEntries(new FormData(e.target));const chosen=body.scenario;delete body.scenario;const r=await request('/workflows','POST',{...body,...(scenarios[chosen]||{})});selected=r.id;detailData=null;});};
$('fault-form').onsubmit=e=>{e.preventDefault();act(async()=>{const body=Object.fromEntries(new FormData(e.target));body.remaining=Number(body.remaining);await request(`/workflows/${selected}/faults`,'POST',body);});};
refresh();setInterval(refresh,1500);
