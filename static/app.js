'use strict';
const byId = id => document.getElementById(id);
function node(tag, value, attrs={}) {
  const x = document.createElement(tag); if (value !== undefined) x.textContent = value;
  for (const [k,v] of Object.entries(attrs)) x.setAttribute(k,v);
  return x;
}
async function request(path, data) {
  const r = await fetch(path, data ? {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)} : {});
  const payload = await r.json(); if (!r.ok) throw new Error(payload.error || 'Request did not complete'); return payload;
}
async function upload(data) {
  const r = await fetch('/api/matches',{method:'POST',body:data});
  const payload = await r.json(); if (!r.ok) throw new Error(payload.error || 'Upload did not complete'); return payload.rows;
}
async function inspectCase(id) {
  byId('error').textContent='';
  try {
    render(await request('/api/cases/'+id));
    byId('detail').focus({preventScroll:true});
    byId('detail').scrollIntoView({block:'start'});
  } catch(e) {error(e);}
}
function batchResults(rows) {
  const dest=byId('batch-results');
  const matches=rows.filter(c => c.recommendation.match_status==='MATCH').length;
  dest.replaceChildren(node('h3','Match results'),node('p',rows.length+' invoice lines · '+matches+' matches · '+(rows.length-matches)+' for review',{class:'result-summary'}));
  const table=node('table',undefined,{'aria-label':'Three-way match results'});
  const header=node('thead'), hr=node('tr');
  for(const name of ['Invoice line','PO line','Status','Flags','Review desk']) hr.append(node('th',name,{scope:'col'}));
  header.append(hr);table.append(header);
  const body=node('tbody');
  for(const c of rows) {
    const d=c.recommendation, tr=node('tr');
    for(const v of [d.invoice_id+' / '+d.invoice_line,d.po_id+' / '+d.po_line,d.match_status,d.flags.map(f=>f.code).join(' · ') || 'None']) tr.append(node('td',v));
    const td=node('td'), b=node('button','View '+d.invoice_id,{type:'button'});
    b.addEventListener('click',()=>inspectCase(c.id));td.append(b);tr.append(td);body.append(tr);
  }
  table.append(body);
  const wrapper=node('div',undefined,{class:'table-wrap'});wrapper.append(table);dest.append(wrapper);
}
async function runBatch(getData) {
  const b=byId('batch-form').querySelectorAll('button');
  for(const button of b) button.disabled=true;
  byId('batch-error').textContent='';byId('batch-results').replaceChildren(node('p','Comparing local documents…'));
  try {batchResults(await upload(await getData()));await refresh();}
  catch(e) {byId('batch-results').replaceChildren();byId('batch-error').textContent=e.message;}
  finally {for(const button of b) button.disabled=false;}
}
byId('batch-form').addEventListener('submit',e=>{
  e.preventDefault();
  const data=new FormData(e.currentTarget);
  if (!byId('policies').files.length) data.delete('policies');
  void runBatch(async()=>data);
});
byId('sample').addEventListener('click',()=>runBatch(async()=>{
  const data=new FormData();
  await Promise.all(['purchase_orders','goods_receipts','invoices'].map(async name=>{
    const f=await fetch('/samples/'+name+'.csv');
    if(!f.ok) throw new Error('Sample file could not be loaded.');
    data.append(name,await f.blob(),name+'.csv');
  }));
  return data;
}));
function error(e) { byId('error').textContent = e.message; }
async function refresh() {
  const data = await request('/api/cases');
  byId('mode').textContent = 'Local three-way matching';
  byId('search-mode').textContent = data.mode === 'hybrid' ? 'BM25 + semantic embeddings' : 'BM25 keyword search';
  const recent = byId('recent'); recent.replaceChildren();
  if (!data.cases.length) recent.append(node('p','No cases yet.',{class:'muted'}));
  for (const c of data.cases) {
    const b=node('button','#'+c.id+' · '+c.status+' · '+c.query,{type:'button'});
    b.addEventListener('click',()=>inspectCase(c.id));
    recent.append(b);
  }
}
function select(id, choices) {
  const x=node('select',undefined,{id});
  for (const [v,l] of choices) x.append(node('option',l,{value:v}));
  return x;
}
function render(c) {
  const rec=c.recommendation, detail=byId('detail');
  detail.replaceChildren(node('div','REVIEW DESK / CASE #'+c.id,{class:'overline'}),
    node('h2','Evidence and decision'),node('span',c.status,{class:'pill'}),node('p',c.query,{class:'muted'}),
    node('h3','Suggested next step'),node('p',rec.action),node('p',rec.reason,{class:'muted'}));
  if (rec.match_status) {
    detail.append(node('h3',rec.match_status+' · line comparison'));
    const qty='Ordered '+(rec.ordered_qty??'not found')+' / received '+(rec.received_qty??'not compared')+' ('+rec.receipt_count+' receipt records) / billed '+rec.billed_qty;
    const price='Unit price: order '+(rec.po_unit_price??'not found')+' '+(rec.po_currency??'')+' / invoice '+rec.invoice_unit_price+' '+rec.invoice_currency;
    detail.append(node('p',qty),node('p',price));
    for(const f of rec.flags) detail.append(node('strong',f.code),node('p',f.detail));
  }
  for (const d of rec.evidence) {
    const card=node('div',undefined,{class:'evidence'});
    card.append(node('strong',d.id+' · '+d.title),node('p',d.clause),
      node('div',d.owner+' · '+d.version+(Number.isFinite(d.score)?' · Rank score '+d.score.toFixed(3)+' (not probability)':' · '+d.flag),{class:'scores'}));
    if(d.flag) card.append(node('p','Suggested follow-up: '+d.action));
    detail.append(card);
  }
  if (c.events.length) {
    const log=node('ol',undefined,{class:'events'});
    for (const event of c.events) log.append(node('li',event.actor+' · '+event.decision+' · '+event.note));
    detail.append(node('h3','Audit history'), log);
  }
  if (c.status !== 'pending') return;
  const form=node('form');
  const actor=select('actor',[['buyer','Buyer'],['controller','Controller']]);
  const decision=select('decision',[['approve','Accept review recommendation'],['reject','Reject review recommendation']]);
  const note=node('textarea',undefined,{id:'note',rows:'2',maxlength:'280',required:''});
  form.append(node('h3','Record a review'),node('label','Simulated reviewer role',{for:'actor'}),actor,
    node('label','Decision',{for:'decision'}),decision,node('label','Reason',{for:'note'}),note,
    node('button','Record decision',{class:'primary',type:'submit'}));
  form.addEventListener('submit',async e=>{
    e.preventDefault(); byId('error').textContent='';
    try {render(await request('/api/cases/'+c.id+'/review',{actor:actor.value,decision:decision.value,note:note.value}));await refresh();}
    catch(e){error(e);}
  });
  detail.append(form);
}
for (const b of byId('examples').querySelectorAll('button')) b.addEventListener('click',()=>{byId('query').value=b.dataset.query;});
byId('triage').addEventListener('submit',async e=>{
  e.preventDefault();byId('error').textContent='';
  const b=e.currentTarget.querySelector('button');b.disabled=true;
  try {render(await request('/api/cases',{query:byId('query').value}));await refresh();}
  catch(e){error(e);} finally {b.disabled=false;}
});
refresh().catch(error);
