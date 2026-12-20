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
const labels = {
  UNKNOWN_PO_LINE:'Unknown PO line', RECORD_MISMATCH:'Record mismatch',
  MISSING_RECEIPT:'Missing receipt', RECEIPT_SHORTFALL:'Receipt shortfall',
  OVER_ORDER_QTY:'Over ordered quantity', CURRENCY_MISMATCH:'Currency mismatch',
  PRICE_VARIANCE:'Price variance'
};
function showDetail() {
  const d=byId('detail');
  d.focus({preventScroll:true});
  d.scrollIntoView({block:'start'});
}
let selectedCase = null;
async function inspectCase(id) {
  byId('error').textContent='';
  try {
    const current=await request('/api/cases/'+id);
    selectedCase=id;
    for (const tr of byId('batch-results').querySelectorAll('tr[data-case]')) {
      const active=tr.dataset.case===String(id);
      tr.classList.toggle('selected',active);
      if (active) tr.querySelector('button').setAttribute('aria-current','true');
      else tr.querySelector('button').removeAttribute('aria-current');
    }
    render(current);showDetail();
  } catch(e) {error(e);}
}
function metric(count, label, style) {
  const card=node('div',undefined,{class:'kpi '+style});
  card.append(node('strong',String(count)),node('span',label));
  return card;
}
function batchResults(rows) {
  const dest=byId('batch-results');
  const matches=rows.filter(c => c.recommendation.match_status==='MATCH').length;
  const kpis=node('div',undefined,{class:'kpis','aria-label':'Batch totals'});
  kpis.append(metric(rows.length,'Invoice lines',''),metric(matches,'Matched','pass'),metric(rows.length-matches,'Needs review','warn'));
  const search=node('input',undefined,{id:'queue-search',type:'search',placeholder:'Invoice, PO, or flag',autocomplete:'off'});
  const status=select('queue-status',[['all','All lines'],['REVIEW','Needs review'],['MATCH','Matched']]);
  const filter=node('div',undefined,{class:'filters'}), s=node('div'), t=node('div');
  s.append(node('label','Search lines',{for:'queue-search'}),search);
  t.append(node('label','Status',{for:'queue-status'}),status);filter.append(s,t);
  const summary=node('p','',{class:'result-summary',role:'status'});
  const table=node('table',undefined,{'aria-label':'Three-way match results'});
  const header=node('thead'), hr=node('tr');
  for(const name of ['Invoice / PO','Status','Exceptions','Details']) hr.append(node('th',name,{scope:'col'}));
  header.append(hr);table.append(header);
  const body=node('tbody');
  table.append(body);
  const wrapper=node('div',undefined,{class:'table-wrap'});wrapper.append(table);
  function paint() {
    const q=search.value.trim().toLowerCase();
    const view=rows.filter(c=>{
      const d=c.recommendation;
      return (status.value==='all'||d.match_status===status.value)
        && [d.invoice_id,d.po_id,...d.flags.map(f=>labels[f.code]||f.code)].join(' ').toLowerCase().includes(q);
    });
    summary.textContent='Showing '+view.length+' of '+rows.length+' invoice lines';
    body.replaceChildren();
    if (!view.length) {
      const tr=node('tr');tr.append(node('td','No lines match these filters.',{colspan:'4'}));body.append(tr);
    }
    for(const c of view) {
      const d=c.recommendation, tr=node('tr',undefined,{'data-case':c.id});
      const inv=node('td');
      inv.append(node('strong',d.invoice_id+' / '+d.invoice_line),node('span',d.po_id+' / '+d.po_line,{class:'secondary-line'}));
      const badge=node('td'), matched=d.match_status==='MATCH';
      badge.append(node('span',matched?'Matched':'Review',{class:'pill '+(matched?'pass':'warn')}));
      const notes=node('td',d.flags.map(f=>labels[f.code]||f.code).join(' · ') || 'None',{class:d.flags.length?'flags':'muted'});
      const action=node('td'), b=node('button','View',{type:'button','aria-label':'View '+d.invoice_id+' line '+d.invoice_line});
      if(selectedCase===c.id){tr.classList.add('selected');b.setAttribute('aria-current','true');}
      b.addEventListener('click',()=>inspectCase(c.id));action.append(b);tr.append(inv,badge,notes,action);body.append(tr);
    }
  }
  search.addEventListener('input',paint);status.addEventListener('change',paint);
  dest.replaceChildren(kpis,filter,summary,wrapper);paint();
}
async function runBatch(getData) {
  const buttons=[byId('sample'),byId('empty-sample'),...byId('batch-form').querySelectorAll('button')].filter(Boolean);
  for(const button of buttons) button.disabled=true;
  const errorBox=byId('batch-error'), notice=byId('batch-announcement');
  errorBox.textContent='';notice.textContent='Comparing local documents';
  const results=byId('batch-results');
  results.setAttribute('aria-busy','true');
  try {
    const rows=await upload(await getData());selectedCase=null;batchResults(rows);
    byId('detail').replaceChildren(node('h2','Invoice details',{id:'detail-title'}),node('p','Choose View on an invoice line to inspect its evidence.',{class:'muted'}));
    setImport(false);
    notice.textContent=rows.length+' invoice lines matched or queued';
    byId('queue-title').focus({preventScroll:true});byId('queue').scrollIntoView({block:'start'});
    try {await refresh();} catch(e){error(e);}
  }
  catch(e) {errorBox.textContent=e.message;notice.textContent='';errorBox.scrollIntoView({block:'nearest'});}
  finally {results.removeAttribute('aria-busy');for(const button of buttons) button.disabled=false;}
}
byId('batch-form').addEventListener('submit',e=>{
  e.preventDefault();
  const data=new FormData(e.currentTarget);
  if (!byId('policies').files.length) data.delete('policies');
  void runBatch(async()=>data);
});
function loadSample(){return runBatch(async()=>{
  const data=new FormData();
  await Promise.all(['purchase_orders','goods_receipts','invoices'].map(async name=>{
    const f=await fetch('/samples/'+name+'.csv');
    if(!f.ok) throw new Error('Sample file could not be loaded.');
    data.append(name,await f.blob(),name+'.csv');
  }));
  return data;
});}
byId('sample').addEventListener('click',loadSample);
byId('empty-sample').addEventListener('click',loadSample);
function setImport(open){
  byId('batch').hidden=!open;
  byId('import-toggle').setAttribute('aria-expanded',String(open));
}
byId('import-toggle').addEventListener('click',()=>{
  const open=byId('batch').hidden;setImport(open);
  if(open)byId('po').focus();
});
byId('hide-import').addEventListener('click',()=>{setImport(false);byId('import-toggle').focus();});
function error(e) { byId('error').textContent = e.message; }
async function refresh() {
  const data = await request('/api/cases');
  byId('mode').textContent = 'Local workspace';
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
  const returnLink=node('a','Back to queue',{href:'#queue',class:'return-link'});
  returnLink.addEventListener('click',()=>byId('queue-title').focus({preventScroll:true}));
  const statusNames={pending:'Awaiting review',approved:'Reviewed · accepted',rejected:'Reviewed · rejected',matched:'Matched'};
  detail.replaceChildren(returnLink,node('p','Case #'+c.id,{class:'overline'}),
    node('h2',rec.invoice_id ? rec.invoice_id+' · line '+rec.invoice_line : 'Evidence & decision',{id:'detail-title'}),
    node('span',statusNames[c.status]||c.status,{class:'pill '+(c.status==='pending'?'warn':'pass')}));
  if (rec.match_status) {
    const facts=node('div',undefined,{class:'fact-grid'});
    for(const [name,value] of [['Ordered',rec.ordered_qty],['Received',rec.received_qty],['Billed',rec.billed_qty]]) {
      const f=node('div',undefined,{class:'fact'});f.append(node('small',name),node('b',value??'Not available'));facts.append(f);
    }
    detail.append(facts,node('p','Unit price: order '+(rec.po_unit_price??'not found')+' '+(rec.po_currency??'')+' / invoice '+rec.invoice_unit_price+' '+rec.invoice_currency,{class:'price'}));
    if(rec.flags.length) {
      const flags=node('ul',undefined,{class:'events'});
      for(const f of rec.flags) flags.append(node('li',(labels[f.code]||f.code)+': '+f.detail));
      detail.append(node('h3','Why this line was flagged'),flags);
    }
  } else detail.append(node('p',c.query,{class:'muted'}));
  detail.append(node('h3','Suggested next step'),node('p',rec.action),node('p',rec.reason,{class:'muted'}));
  if(rec.evidence.length) detail.append(node('h3','Policy evidence'));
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
  const reviewError=node('p','',{role:'alert',class:'review-error'});form.append(reviewError);
  form.addEventListener('submit',async e=>{
    e.preventDefault(); byId('error').textContent='';
    const save=form.querySelector('button');save.disabled=true;reviewError.textContent='';
    try {render(await request('/api/cases/'+c.id+'/review',{actor:actor.value,decision:decision.value,note:note.value}));byId('detail').focus({preventScroll:true});await refresh();}
    catch(e){reviewError.textContent=e.message;} finally {save.disabled=false;}
  });
  detail.append(form);
}
for (const b of byId('examples').querySelectorAll('button')) b.addEventListener('click',()=>{byId('query').value=b.dataset.query;});
byId('triage').addEventListener('submit',async e=>{
  e.preventDefault();byId('error').textContent='';
  const b=e.currentTarget.querySelector('button');b.disabled=true;
  try {render(await request('/api/cases',{query:byId('query').value}));showDetail();await refresh();}
  catch(e){error(e);} finally {b.disabled=false;}
});
const policyLink=document.querySelector('.navlinks a[href="#policy"]');
const queueLink=document.querySelector('.navlinks a[href="#queue"]');
function setLocation(section) {
  if(section==='policy') {
    byId('policy').open=true;policyLink.setAttribute('aria-current','location');queueLink.removeAttribute('aria-current');
  } else {
    queueLink.setAttribute('aria-current','page');policyLink.removeAttribute('aria-current');
  }
}
policyLink.addEventListener('click',()=>setLocation('policy'));
queueLink.addEventListener('click',()=>setLocation('queue'));
if(location.hash==='#policy')setLocation('policy');
refresh().catch(error);
