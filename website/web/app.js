'use strict';
// FAKTURA VERIFY — workspace frontend. All financial logic, approval and export rules are enforced by the server.
const $ = id => document.getElementById(id);
const metaLabels = {number:'Faktura nömrəsi',date:'Tarix',supplier:'Təchizatçı',supplier_tax_id:'Təchizatçının VÖEN-i',currency:'Valyuta'};
const columns = {name:'Məhsulun adı',unit:'Vahid',qty:'Miqdar',price:'Vahid qiyməti',amount:'PDF-dəki məbləğ'};
const pageTitles = {overview:'İcmal',documents:'Fakturalar',newCheck:'Yeni yoxlama',reports:'Hesabatlar',settings:'Tənzimləmələr',help:'Kömək mərkəzi'};
let state=null, sourceUrl='', dirty=false, revision=0, timer, busy=false, groqReady=false, approved=false;
let activePage='overview',previousPage='overview',currentUser=null,authBusy=false;

function element(tag,content){const e=document.createElement(tag);if(content!==undefined)e.textContent=content;return e;}
async function api(path,data){
  const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
  if(!r.ok){let error;try{error=(await r.json()).error;}catch{}throw Error(error||'Əməliyyat tamamlanmadı.');}
  return r;
}
function toBase64(file){return new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(r.result.split(',')[1]);r.onerror=()=>reject(Error('Fayl oxunmadı.'));r.readAsDataURL(file);});}

function authMessage(message='',error=false){
  const box=$('authMessage');if(!box)return;
  box.hidden=!message;box.textContent=message;box.className='auth-message'+(error?' error':'');
}
function setAuthMode(mode){
  const register=mode==='register';
  $('loginForm').hidden=register;$('registerForm').hidden=!register;
  $('authTabLogin').classList.toggle('active',!register);$('authTabRegister').classList.toggle('active',register);
  $('authEyebrow').textContent=register?'YENİ İŞ SAHƏSİ YARAT':'YENİDƏN XOŞ GƏLDİN';
  $('authTitle').textContent=register?'Faktura iş sahəni yarat':'İş sahənə daxil ol';
  $('authSubtitle').textContent=register?'Bir neçə məlumat daxil et və ilk sənədini yoxlamağa başla.':'Davam etmək üçün hesab məlumatlarını daxil et.';
  authMessage();
}
function showLanding(){
  closeDialog($('profileDialog'));closeDialog($('workspaceDialog'));
  $('landingPage').hidden=false;$('authScreen').hidden=true;$('appShell').hidden=true;
  document.body.classList.remove('inside-workspace');window.scrollTo({top:0,behavior:'smooth'});
}
function showAuth(mode='login'){
  $('landingPage').hidden=true;$('authScreen').hidden=false;$('appShell').hidden=true;
  setAuthMode(mode);document.body.classList.remove('inside-workspace');window.scrollTo({top:0,behavior:'smooth'});
}
function initials(name){return String(name||'F').trim().split(/\s+/).slice(0,2).map(x=>x[0]||'').join('').toLocaleUpperCase('az');}

// ============================================================================
// Workspace shell: identity, navigation, sidebar, notifications, toasts
// ============================================================================
function enterWorkspace(user){
  currentUser=user;historyCache=[];historyLoaded=false;
  $('sidebarUserName').textContent=user.name||'İstifadəçi';$('sidebarUserRole').textContent=user.role||'Lokal profil';
  $('userAvatar').textContent=initials(user.name||'F');
  $('workspaceNameText').textContent=user.company||'İş sahəm';$('workspaceSubtitle').textContent=user.demo?'Demo qum qutusu':'Şəxsi iş sahəsi';
  $('workspaceInitials').textContent=initials(user.company||'F');$('workspaceDialogInitials').textContent=initials(user.company||'F');
  $('workspaceDialogName').textContent=user.company||'İş sahəm';$('workspaceDialogUser').textContent=user.name||'—';$('workspaceDialogCompany').textContent=user.company||'—';
  $('profileInitials').textContent=initials(user.name||'F');$('profileName').textContent=user.name||'İstifadəçi';$('profileEmail').textContent=user.email||'—';$('profileCompany').textContent=user.company||'—';
  $('profileDescription').textContent=(user.role||'İstifadəçi')+' · '+(user.demo?'demo profili, 24 saat saxlanılır':'bu kompüterdə qorunan lokal hesab');
  $('settingsWorkspace').value=user.company||'—';$('settingsWsType').textContent=user.demo?'Demo qum qutusu':'Daimi lokal iş sahəsi';
  $('settingsName').textContent=user.name||'—';$('settingsEmail').textContent=user.email||'—';$('settingsRole').textContent=user.role||'—';
  $('welcomeName').textContent=(user.name||'').split(/\s+/)[0]||'xoş gəlmisən';
  $('landingPage').hidden=true;$('authScreen').hidden=true;$('appShell').hidden=false;document.body.classList.add('inside-workspace');
  showPage('overview');loadHistory();
  fetch('/status').then(r=>r.json()).then(status=>{groqReady=false;applyDefaultMode('local');modeNote();$('groqStatus').textContent=status.agent?'AI agent qoşulub. Sənədlər lokal agent tərəfindən emal olunur.':'AI agentə qoşulma yoxdur. BASLAT.bat faylını yenidən başladın.';})
    .catch(()=>announce('Lokal server cavab vermir. BASLAT.bat faylını yenidən aç.',true));
}
function startDemoSession(){ showAuth('register'); }
async function logout(){
  try{await api('/auth/logout',{});}catch(error){announce(error.message,true);return;}
  currentUser=null;historyCache=[];state=null;approved=false;dirty=false;revision++;clearTimeout(timer);
  if(sourceUrl){URL.revokeObjectURL(sourceUrl);sourceUrl='';}
  closeDialog($('profileDialog'));$('review').hidden=true;$('home').hidden=false;
  showLanding();
}

let toastTimer;
function announce(message='',error=false){
  const box=$('message');clearTimeout(toastTimer);
  if(!message){box.hidden=true;return;}
  box.textContent='';box.hidden=false;box.className='toast-message'+(error?' error':'');
  box.setAttribute('role',error?'alert':'status');
  const text=element('span',message);const x=element('button','×');x.type='button';x.className='toast-x';x.setAttribute('aria-label','Bildirişi bağla');x.addEventListener('click',()=>{box.hidden=true;});
  box.append(text,x);
  if(!error)toastTimer=setTimeout(()=>{box.hidden=true;},6500);
}
function confirmAction(text,okLabel='Davam et'){
  const dlg=$('confirmDialog');
  if(!dlg||typeof dlg.showModal!=='function')return Promise.resolve(window.confirm(text));
  $('confirmText').textContent=text;$('confirmOk').textContent=okLabel;
  return new Promise(resolve=>{
    const done=v=>{dlg.close();$('confirmOk').onclick=$('confirmCancel').onclick=null;dlg.oncancel=null;resolve(v);};
    $('confirmOk').onclick=()=>done(true);$('confirmCancel').onclick=()=>done(false);dlg.oncancel=e=>{e.preventDefault();done(false);};
    dlg.showModal();$('confirmCancel').focus();
  });
}
function openDialog(id){const dialog=$(id);if(!dialog)return;dialog.hidden=false;if(typeof dialog.showModal==='function'&&!dialog.open)dialog.showModal();}
function closeDialog(dialog){if(!dialog)return;if(typeof dialog.close==='function'){if(dialog.open)dialog.close();dialog.hidden=false;}else dialog.hidden=true;}

function showPage(name,options={}){
  if(!pageTitles[name])return;
  const preservedQuery=options.preserveSearch?String(options.query??$('globalSearch')?.value??''):'';
  activePage=name;
  document.querySelectorAll('.page-view').forEach(page=>page.hidden=page.id!==name);
  document.querySelectorAll('.nav-item[data-page]').forEach(btn=>{const on=btn.dataset.page===name;btn.classList.toggle('active',on);if(on)btn.setAttribute('aria-current','page');else btn.removeAttribute('aria-current');});
  $('pageTitle').textContent=pageTitles[name];
  if(!options.preserveSearch&&$('globalSearch'))$('globalSearch').value='';
  if(name==='documents'){$('documentSearch').value=preservedQuery;listPage=1;}
  closeMobileNav();refreshWorkspace();window.scrollTo({top:0});
}
function setCollapsed(on){
  $('fvRoot').classList.toggle('collapsed',on);
  $('sidebarCollapse').setAttribute('aria-expanded',String(!on));
  $('sidebarCollapse').setAttribute('aria-label',on?'Menyunu genişləndir':'Menyunu yığ');
  try{localStorage.setItem('faktura.sidebar',on?'collapsed':'open');}catch{}
  $('sidebarDefault').checked=on;
}
function closeMobileNav(){$('fvRoot').classList.remove('nav-open');$('sideScrim').hidden=true;$('mobileNav').setAttribute('aria-expanded','false');}
function applyTheme(theme){const dark=theme==='dark';document.body.classList.toggle('dark-mode',dark);if($('themeSelect'))$('themeSelect').value=dark?'dark':'light';document.querySelectorAll('.theme-toggle').forEach(button=>{button.textContent=dark?'☀':'☾';button.setAttribute('aria-label',dark?'Açıq rejimi aktiv et':'Tünd rejimi aktiv et');button.setAttribute('aria-pressed',String(dark));});try{localStorage.setItem('faktura.theme',dark?'dark':'light');}catch{}if(currentUser)refreshWorkspace();}
function toggleTheme(){applyTheme(document.body.classList.contains('dark-mode')?'light':'dark');}
function applyDefaultMode(mode){if($('mode'))$('mode').value=mode;if($('defaultMode'))$('defaultMode').value=mode;modeNote();try{localStorage.setItem('faktura.mode',mode);}catch{}}
function modeNote(){
  const local=$('mode').value==='local';
  $('modeNote').textContent='PDF sənədi bu kompüterdə işləyən AI agent tərəfindən oxunur və yoxlanılır; bulud xidmətinə göndərilmir.';
  $('sideModeText').textContent=local?'Lokal emal aktivdir':'Bulud emalı seçilib';
}

// ============================================================================
// Number and date helpers (display only — all financial checks run on the server in Decimal)
// ============================================================================
function cents(value){
  let s=String(value??'').replace(/[\s  ]/g,'').replace(/[^\d.,\-−]/g,'').replace('−','-');
  if(!s||!/\d/.test(s))return null;
  const neg=s.startsWith('-');s=s.replace(/-/g,'');
  const lc=s.lastIndexOf(','),ld=s.lastIndexOf('.');
  let dec=null;
  if(lc>=0&&ld>=0)dec=lc>ld?',':'.';
  else if(lc>=0||ld>=0){const sep=lc>=0?',':'.';const parts=s.split(sep);dec=(parts.length===2&&parts[1].length!==3)?sep:null;if(parts.length===2&&parts[1].length===3&&sep===',')dec=null;}
  const group=dec===','?'.':(dec==='.'?',':null);
  if(group)s=s.split(group).join('');
  if(dec)s=s.replace(dec,'.');else s=s.replace(/[.,]/g,'');
  const n=Number(s);if(!Number.isFinite(n))return null;
  return (neg?-1:1)*Math.round(n*100);
}
function money(c,cur=''){
  if(c==null)return '—';
  const neg=c<0;const abs=Math.abs(c);const int=Math.floor(abs/100).toString().replace(/\B(?=(\d{3})+(?!\d))/g,' ');
  return (neg?'−':'')+int+','+String(abs%100).padStart(2,'0')+(cur?' '+cur:'');
}
function fmtDate(value){const d=new Date(value);if(!value||isNaN(d))return '—';const p=n=>String(n).padStart(2,'0');return p(d.getDate())+'.'+p(d.getMonth()+1)+'.'+d.getFullYear()+' '+p(d.getHours())+':'+p(d.getMinutes());}
function fmtDay(value){if(!value)return '—';const m=/^(\d{4})-(\d{2})-(\d{2})/.exec(value);return m?`${m[3]}.${m[2]}.${m[1]}`:value;}
function dayKey(d){const p=n=>String(n).padStart(2,'0');return d.getFullYear()+'-'+p(d.getMonth()+1)+'-'+p(d.getDate());}
const AZ_MONTHS=['Yan','Fev','Mar','Apr','May','İyn','İyl','Avq','Sen','Okt','Noy','Dek'];
function safeText(value){return value==null?'':String(value);}
function svgUse(id,cls='i i-sm'){const ns='http://www.w3.org/2000/svg';const s=document.createElementNS(ns,'svg');s.setAttribute('class',cls);s.setAttribute('aria-hidden','true');const u=document.createElementNS(ns,'use');u.setAttribute('href','#'+id);s.append(u);return s;}

// ============================================================================
// Status vocabulary (icon + label, never colour alone)
// ============================================================================
const STATUS_UI={
  VERIFIED:{label:'Təsdiqə hazırdır',badge:'st-ok',banner:'ok',icon:'✓'},
  NEEDS_REVIEW:{label:'Yoxlama tələb olunur',badge:'st-warn',banner:'review',icon:'?'},
  DISCREPANCY:{label:'Uyğunsuzluq',badge:'st-bad',banner:'danger',icon:'!'}
};
function statusUi(status){return STATUS_UI[status]||STATUS_UI.NEEDS_REVIEW;}
function badge(text,cls){const b=element('span',text);b.className='fv-badge '+cls;return b;}
function statusBadge(status){const ui=statusUi(status);return badge(ui.label,ui.badge);}
function approvalBadge(item){
  if(item.exports)return badge(`İxrac edilib · ${item.exports}`,'st-export');
  if(item.approved)return badge('Təsdiqlənib','st-approved');
  return badge('Gözləyir','st-pending');
}

// ============================================================================
// Journal (server-side, workspace-scoped) and derived analytics
// ============================================================================
let historyCache=[],historyLoaded=false;
function readHistory(){return historyCache;}
async function loadHistory(){
  if(!currentUser)return;
  try{const r=await fetch('/history',{cache:'no-store'});if(!r.ok)throw Error();historyCache=(await r.json()).items||[];historyLoaded=true;}
  catch{historyLoaded=true;announce('Yoxlama jurnalı yüklənmədi. Lokal serverin işlədiyini yoxla.',true);}
  refreshWorkspace();
}
function itemAmount(item){return cents(item.total);}
function itemDiff(item){return cents(item.difference);}
function dupKey(item){return (safeText(item.supplier).toLocaleLowerCase('az').replace(/\b(mmc|llc|ltd|asc|qsc)\b/g,'').replace(/[^\p{L}\p{N}]/gu,''))+'|'+safeText(item.number).toUpperCase().replace(/[^0-9A-ZƏÖÜĞŞÇİ]/g,'');}
function attentionItems(){
  const h=readHistory();const seen={};const dups=new Set();
  h.forEach(x=>{const k=dupKey(x);if(!x.number||!x.supplier)return;if(seen[k])dups.add(k);seen[k]=true;});
  const items=[];const used=new Set();
  h.forEach(x=>{if(x.status==='DISCREPANCY'&&!x.approved&&!used.has(x.id)){used.add(x.id);items.push({item:x,kind:'bad',title:'Uyğunsuzluq',text:`Fərq ${x.difference||'—'} ${x.currency||''}`.trim()});}});
  const shownDup=new Set();
  h.forEach(x=>{const k=dupKey(x);if(dups.has(k)&&!shownDup.has(k)){shownDup.add(k);const n=h.filter(y=>dupKey(y)===k).length;items.push({item:x,kind:'dup',title:'Ehtimal olunan təkrar',text:`Eyni təchizatçı və nömrə ${n} dəfə emal olunub`});}});
  h.forEach(x=>{if(x.status==='NEEDS_REVIEW'&&!used.has(x.id)){used.add(x.id);items.push({item:x,kind:'warn',title:'İnsan yoxlaması gözləyir',text:x.supplier||'Təchizatçı oxunmayıb'});}});
  return items;
}
function sumByCurrency(items,fn){const out={};items.forEach(x=>{const c=fn(x);if(c==null)return;const cur=x.currency||'—';out[cur]=(out[cur]||0)+c;});return out;}
function mainCurrency(map){return Object.keys(map).sort((a,b)=>Math.abs(map[b])-Math.abs(map[a]))[0];}

function refreshWorkspace(){
  renderOverview();renderRegister();renderReports();renderNotifications();
  $('navDocumentCount').textContent=String(readHistory().length);
}

// ---------------------------------------------------------------- charts (SVG, real data only)
let tipEl;
function showTip(text,x,y){if(!tipEl){tipEl=element('div');tipEl.className='fv-tooltip';tipEl.setAttribute('role','tooltip');$('fvRoot').append(tipEl);}tipEl.textContent=text;tipEl.hidden=false;const w=tipEl.offsetWidth;tipEl.style.left=Math.min(window.innerWidth-w-8,Math.max(8,x-w/2))+'px';tipEl.style.top=(y-38)+'px';}
function hideTip(){if(tipEl)tipEl.hidden=true;}
function emptyChart(host,text){host.textContent='';const e=element('div',text);e.className='fv-chart-empty';host.append(e);}
function barChart(host,data,opts={}){
  host.textContent='';
  const max=Math.max(0,...data.map(d=>d.value));
  if(!data.length||max<=0){emptyChart(host,opts.empty||'Bu dövr üçün hələ məlumat yoxdur.');return;}
  const W=Math.max(260,Math.round(host.clientWidth||380)),H=190,pl=opts.money?58:28,pr=6,pt=10,pb=24;const iw=W-pl-pr,ih=H-pt-pb;
  const ns='http://www.w3.org/2000/svg';const svg=document.createElementNS(ns,'svg');
  svg.setAttribute('viewBox',`0 0 ${W} ${H}`);svg.setAttribute('class','fv-chart');svg.setAttribute('role','img');svg.setAttribute('aria-label',opts.label||'Qrafik');
  const nice=opts.money?(()=>{const raw=max/3;const p=Math.pow(10,Math.floor(Math.log10(raw||1)));const m=[1,2,2.5,5,10].find(k=>k*p>=raw)||10;return m*p;})():Math.max(1,Math.ceil(max/3));
  const top=nice*3;
  for(let i=0;i<=3;i++){const y=pt+ih-ih*(i/3);const l=document.createElementNS(ns,'line');l.setAttribute('x1',pl);l.setAttribute('x2',W-pr);l.setAttribute('y1',y);l.setAttribute('y2',y);l.setAttribute('class','grid');svg.append(l);
    const t=document.createElementNS(ns,'text');t.setAttribute('x',pl-6);t.setAttribute('y',y+4);t.setAttribute('text-anchor','end');t.setAttribute('class','axis');t.textContent=opts.money?money(Math.round(nice*i)).replace(/,00$/,''):String(Math.round(nice*i));svg.append(t);}
  const n=data.length;const slot=iw/n;const bw=Math.max(4,Math.min(28,slot*0.62));
  const every=Math.ceil(n/5);
  data.forEach((d,i)=>{
    const h=d.value>0?Math.max(2,ih*(d.value/top)):0;const x=pl+slot*i+(slot-bw)/2;const y=pt+ih-h;
    if(h>0){const r=document.createElementNS(ns,'path');const rr=Math.min(4,bw/2,h);
      r.setAttribute('d',`M${x},${y+h} V${y+rr} Q${x},${y} ${x+rr},${y} H${x+bw-rr} Q${x+bw},${y} ${x+bw},${y+rr} V${y+h} Z`);
      r.setAttribute('class','bar '+(opts.cls||''));r.setAttribute('tabindex','0');r.setAttribute('aria-label',d.tip||`${d.label}: ${d.value}`);
      const hit=document.createElementNS(ns,'rect');hit.setAttribute('x',pl+slot*i);hit.setAttribute('y',pt);hit.setAttribute('width',slot);hit.setAttribute('height',ih);hit.setAttribute('fill','transparent');
      const on=e=>{const b=r.getBoundingClientRect();showTip(d.tip||`${d.label}: ${d.value}`,b.left+b.width/2,b.top);};
      [hit,r].forEach(el=>{el.addEventListener('mouseenter',on);el.addEventListener('mouseleave',hideTip);});r.addEventListener('focus',on);r.addEventListener('blur',hideTip);
      svg.append(hit,r);}
    if(i===n-1||(i%every===0&&n-1-i>=every)){const t=document.createElementNS(ns,'text');t.setAttribute('x',pl+slot*i+slot/2);t.setAttribute('y',H-8);t.setAttribute('text-anchor','middle');t.setAttribute('class','axis');t.textContent=d.label;svg.append(t);}
  });
  host.append(svg);
  const table=element('table');table.className='sr-only';const tb=element('tbody');data.forEach(d=>{const tr=element('tr');tr.append(element('th',d.label),element('td',d.tip||String(d.value)));tb.append(tr);});table.append(tb);host.append(table);
}
function lastDays(items,days,fn){
  const today=new Date();today.setHours(0,0,0,0);const out=[];
  for(let i=days-1;i>=0;i--){const d=new Date(today);d.setDate(today.getDate()-i);const k=dayKey(d);
    const list=items.filter(x=>x.checkedAt&&dayKey(new Date(x.checkedAt))===k);
    out.push({label:`${d.getDate()} ${AZ_MONTHS[d.getMonth()]}`,value:fn(list),list});}
  return out;
}
function statusDistribution(host,items){
  host.textContent='';
  if(!items.length){emptyChart(host,'Hələ sənəd emal olunmayıb.');return;}
  const counts=[['VERIFIED','ok'],['NEEDS_REVIEW','warn'],['DISCREPANCY','bad']].map(([s,c])=>({s,c,n:items.filter(x=>x.status===s).length}));
  const bar=element('div');bar.className='fv-dist';bar.setAttribute('role','img');bar.setAttribute('aria-label',counts.map(x=>`${statusUi(x.s).label}: ${x.n}`).join(', '));
  counts.forEach(x=>{if(!x.n)return;const seg=element('span');seg.style.flex=String(x.n);seg.style.background=`var(--${x.c})`;seg.title=`${statusUi(x.s).label}: ${x.n}`;bar.append(seg);});
  const rows=element('div');rows.className='fv-dist-rows';
  counts.forEach(x=>{const r=element('div');r.className='fv-dist-row';const track=element('div');track.className='fv-dist';if(x.n){const f=element('span');f.style.width=(x.n/items.length*100)+'%';f.style.background=`var(--${x.c})`;track.append(f);}
    const v=element('span',String(x.n));v.className='tabnum';const p=element('span',Math.round(x.n/items.length*100)+'%');p.className='pct';r.append(statusBadge(x.s),track,v,p);rows.append(r);});
  host.append(bar,rows);
}

// ---------------------------------------------------------------- overview
function renderOverview(){
  const h=readHistory();
  const by=s=>h.filter(x=>x.status===s);
  $('statTotal').textContent=String(h.length);
  $('statTotalFoot').textContent=h.length?`${h.reduce((n,x)=>n+(x.lines||0),0)} məhsul sətri`:'hələ sənəd yoxdur';
  $('statReady').textContent=String(by('VERIFIED').length);
  $('statApprovedFoot').textContent=`${h.filter(x=>x.approved||x.exports).length} təsdiqlənib · ${h.reduce((n,x)=>n+(x.exports||0),0)} ixrac`;
  $('statReview').textContent=String(by('NEEDS_REVIEW').length);
  $('statIssues').textContent=String(by('DISCREPANCY').length);
  $('statExported').textContent=String(h.reduce((n,x)=>n+(x.exports||0),0));
  const disc=sumByCurrency(by('DISCREPANCY'),x=>{const d=itemDiff(x);return d==null?null:Math.abs(d);});
  const dk=Object.keys(disc);$('statDiscAmount').textContent=dk.length?'Cəmi fərq: '+dk.map(c=>money(disc[c],c)).join(' · '):'Cəmi fərq: —';
  const amt=sumByCurrency(h,itemAmount);const mc=mainCurrency(amt);
  $('statAmount').textContent=mc?money(amt[mc],mc):'—';
  const others=Object.keys(amt).filter(c=>c!==mc);$('statAmountFoot').textContent=others.length?'həmçinin '+others.map(c=>money(amt[c],c)).join(' · '):'sənəd yekunlarının cəmi';
  // attention
  const attn=attentionItems();$('attnCount').textContent=String(attn.length);$('attnCount').className='fv-badge '+(attn.length?'st-warn':'st-ok');
  const list=$('attentionList');list.textContent='';
  if(!historyLoaded){for(let i=0;i<3;i++){const li=element('li');li.style.padding='14px 20px';const s=element('span');s.className='fv-skel';s.style.width=(60+i*10)+'%';li.append(s);list.append(li);}}
  else if(!attn.length){const li=element('li');li.className='fv-empty';const ico=element('div');ico.className='fv-empty-ico';ico.append(svgUse('i-check','i'));li.append(ico,element('b','Hər şey qaydasındadır'),element('p',h.length?'Həll olunmamış uyğunsuzluq, təkrar faktura və ya yoxlama gözləyən sənəd yoxdur.':'Sənəd emal etdikdə diqqət tələb edənlər burada görünəcək.'));list.append(li);}
  else attn.slice(0,6).forEach(a=>{
    const li=element('li');const b=element('button');b.type='button';b.className='fv-attn-item';
    const ico=badge(a.title,a.kind==='bad'?'st-bad':(a.kind==='dup'?'st-info':'st-warn'));
    const mid=element('span');mid.append(element('b',(a.item.number||'Nömrə oxunmayıb')+' · '+(a.item.supplier||'—')),element('small',a.text+' · '+fmtDate(a.item.checkedAt)));
    const go=element('span','Aç →');go.className='fv-link';
    b.append(ico,mid,go);b.addEventListener('click',()=>openRecord(a.item));li.append(b);list.append(li);
  });
  statusDistribution($('statusDist'),h);
  barChart($('chartTrend'),lastDays(h,14,l=>l.length).map(d=>({...d,tip:`${d.label}: ${d.value} sənəd`})),{label:'Son 14 gündə gündəlik emal olunan sənəd sayı',empty:'Son 14 gündə sənəd emal olunmayıb.'});
  barChart($('chartDisc'),lastDays(h,14,l=>l.filter(x=>x.status==='DISCREPANCY').length).map(d=>({...d,tip:`${d.label}: ${d.value} uyğunsuzluq`})),{cls:'bar-bad',label:'Son 14 gündə uyğunsuzluq tapılan sənəd sayı',empty:'Son 14 gündə uyğunsuzluq tapılmayıb.'});
  monthlyChart($('chartMonthly'),h,'monthSub');
  // recent
  const host=$('overviewActivity');host.textContent='';
  if(!h.length){const tr=element('tr');const td=element('td');td.colSpan=6;td.className='fv-empty';const ico=element('div');ico.className='fv-empty-ico';ico.append(svgUse('i-files','i'));const btn=element('button','İlk PDF-i yüklə');btn.type='button';btn.className='fv-btn fv-btn-primary';btn.dataset.page='newCheck';btn.addEventListener('click',()=>showPage('newCheck'));td.append(ico,element('b','Hələ faktura yoxdur'),element('p','PDF yüklə və ya nümunə sənədlərdən birini aç.'),btn);tr.append(td);host.append(tr);}
  else h.slice(0,6).forEach(item=>host.append(registerRow(item,true)));
}
function monthlyChart(host,items,subId){
  const amt=sumByCurrency(items,itemAmount);const mc=mainCurrency(amt);
  if(!mc){emptyChart(host,'Məbləğ məlumatı hələ yoxdur.');return;}
  const now=new Date();const data=[];
  for(let i=5;i>=0;i--){const d=new Date(now.getFullYear(),now.getMonth()-i,1);const list=items.filter(x=>{const t=new Date(x.checkedAt);return x.currency===mc&&t.getFullYear()===d.getFullYear()&&t.getMonth()===d.getMonth();});
    const v=list.reduce((n,x)=>n+(itemAmount(x)||0),0);data.push({label:AZ_MONTHS[d.getMonth()],value:v,tip:`${AZ_MONTHS[d.getMonth()]} ${d.getFullYear()}: ${money(v,mc)} · ${list.length} sənəd`});}
  if(subId)$(subId).textContent=`Sənəd yekunları, ${mc}${Object.keys(amt).length>1?' (digər valyutalar daxil deyil)':''}, emal ayına görə.`;
  barChart(host,data,{money:true,label:`Son 6 ayda aylıq emal olunan məbləğ, ${mc}`,empty:'Son 6 ayda məbləğ yoxdur.'});
}

// ---------------------------------------------------------------- invoices register
let sortState={key:'updatedAt',dir:-1},listPage=1;const PAGE_SIZE=15;
function registerRow(item,compact=false){
  const tr=element('tr');tr.className='row-link';tr.tabIndex=0;tr.setAttribute('aria-label',`${item.number||'Faktura'} sənədini aç`);
  const doc=element('td');const b=element('span',item.number||'Nömrə oxunmayıb');b.className='strong';const s=element('span',item.filename||'PDF');s.className='sub';doc.append(b,s);
  const sup=element('td',item.supplier||'—');
  const date=element('td',fmtDay(item.invoiceDate));
  const amount=element('td',item.total?money(itemAmount(item),item.currency):'—');amount.className='r tabnum strong';
  const st=element('td');st.append(statusBadge(item.status));
  const cells=[doc,sup,date,amount,st];
  if(!compact){const ap=element('td');ap.append(approvalBadge(item));const up=element('td',fmtDate(item.updatedAt||item.checkedAt));cells.push(ap,up);}
  const act=element('td');act.className='r';const wrap=element('div');wrap.className='fv-row-actions';
  const open=element('button',item.sample?'Yenidən aç':'Aç');open.type='button';open.className='fv-btn fv-btn-sm';open.id='';
  open.addEventListener('click',e=>{e.stopPropagation();openRecord(item);});wrap.append(open);act.append(wrap);cells.push(act);
  cells.forEach(c=>tr.append(c));
  tr.addEventListener('click',()=>openRecord(item));
  tr.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();openRecord(item);}});
  return tr;
}
function filteredHistory(){
  const q=(($('documentSearch')?.value||'').trim()).toLocaleLowerCase('az');
  const st=$('statusFilter').value,ap=$('approvalFilter').value,from=$('dateFrom').value,to=$('dateTo').value;
  const min=$('amountMin').value===''?null:Math.round(Number($('amountMin').value)*100),max=$('amountMax').value===''?null:Math.round(Number($('amountMax').value)*100);
  return readHistory().filter(item=>{
    if(q&&![item.number,item.supplier,item.filename].some(v=>safeText(v).toLocaleLowerCase('az').includes(q)))return false;
    if(st!=='all'&&item.status!==st)return false;
    if(ap==='approved'&&!item.approved)return false;if(ap==='exported'&&!item.exports)return false;if(ap==='pending'&&(item.approved||item.exports))return false;
    const d=item.invoiceDate||(item.checkedAt||'').slice(0,10);
    if(from&&(!d||d<from))return false;if(to&&(!d||d>to))return false;
    const a=itemAmount(item);if(min!=null&&(a==null||a<min))return false;if(max!=null&&(a==null||a>max))return false;
    return true;
  });
}
function sortValue(item,key){
  if(key==='amount')return itemAmount(item)??-Infinity;
  if(key==='approval')return item.exports?2:(item.approved?1:0);
  if(key==='status')return {DISCREPANCY:0,NEEDS_REVIEW:1,VERIFIED:2}[item.status]??3;
  if(key==='updatedAt')return item.updatedAt||item.checkedAt||'';
  return safeText(item[key]).toLocaleLowerCase('az');
}
function renderRegister(){
  const host=$('historyRows');if(!host)return;
  const all=readHistory();const rows=filteredHistory().sort((a,b)=>{const x=sortValue(a,sortState.key),y=sortValue(b,sortState.key);return (x<y?-1:x>y?1:0)*sortState.dir;});
  const pages=Math.max(1,Math.ceil(rows.length/PAGE_SIZE));listPage=Math.min(listPage,pages);
  host.textContent='';
  if(!historyLoaded){for(let i=0;i<4;i++){const tr=element('tr');for(let j=0;j<8;j++){const td=element('td');const s=element('span');s.className='fv-skel';s.style.width=(40+((i+j)%4)*15)+'%';td.append(s);tr.append(td);}host.append(tr);}}
  else if(!rows.length){const tr=element('tr');const td=element('td');td.colSpan=8;td.className='fv-empty';const ico=element('div');ico.className='fv-empty-ico';ico.append(svgUse('i-search','i'));
    td.append(ico,element('b',all.length?'Filtrlərə uyğun sənəd tapılmadı':'Hələ faktura yoxdur'),element('p',all.length?'Axtarışı və ya filtrləri dəyiş.':'Yeni yoxlama bölməsindən ilk PDF-i yüklə.'));tr.append(td);host.append(tr);}
  else rows.slice((listPage-1)*PAGE_SIZE,listPage*PAGE_SIZE).forEach(item=>host.append(registerRow(item)));
  $('filterCount').textContent=`${rows.length} sənəd`+(rows.length!==all.length?` (cəmi ${all.length})`:'');
  $('pageInfo').textContent=`${listPage} / ${pages}`;$('pagePrev').disabled=listPage<=1;$('pageNext').disabled=listPage>=pages;
  document.querySelectorAll('.fv-sort').forEach(b=>{if(b.dataset.sort===sortState.key)b.setAttribute('aria-sort',sortState.dir>0?'ascending':'descending');else b.removeAttribute('aria-sort');});
}
function renderHistory(){renderRegister();}
function downloadText(name,text){const url=URL.createObjectURL(new Blob(['﻿'+text],{type:'text/csv;charset=utf-8'}));const a=element('a');a.href=url;a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),3000);}
function csvCell(v){let s=safeText(v);if(/^[=+\-@\t\r]/.test(s))s="'"+s;return /[",\n;]/.test(s)?'"'+s.replace(/"/g,'""')+'"':s;}
function journalCsv(items){
  const head=['invoice_number','supplier','invoice_date','total','currency','verification_status','approved','approved_by','approved_at','exports','recalculated_total','difference','lines','pages','filename','mode','checked_at','updated_at'];
  const rows=items.map(x=>[x.number,x.supplier,x.invoiceDate,x.total,x.currency,x.status,x.approved?'yes':'no',x.approvedBy,x.approvedAt,x.exports,x.expected,x.difference,x.lines,x.pages,x.filename,x.mode,x.checkedAt,x.updatedAt]);
  return [head,...rows].map(r=>r.map(csvCell).join(',')).join('\r\n');
}

// ---------------------------------------------------------------- reports
function reportItems(){
  const range=$('reportRange').value;let from=null,to=null;
  if(range==='custom'){from=$('reportFrom').value||null;to=$('reportTo').value||null;}
  else if(range!=='all'){const d=new Date();d.setDate(d.getDate()-Number(range)+1);from=dayKey(d);}
  $('reportFrom').disabled=$('reportTo').disabled=range!=='custom';
  return readHistory().filter(x=>{const k=x.checkedAt?dayKey(new Date(x.checkedAt)):'';return (!from||k>=from)&&(!to||k<=to);});
}
function renderReports(){
  if(!$('reportTotal'))return;
  const h=reportItems();const disc=h.filter(x=>x.status==='DISCREPANCY');
  $('reportTotal').textContent=String(h.length);
  $('reportRate').textContent=(h.length?Math.round(disc.length/h.length*100):0)+'%';
  $('reportRateFoot').textContent=`${disc.length} sənəddə riyazi fərq`;
  $('reportApproved').textContent=String(h.filter(x=>x.approved||x.exports).length);
  $('reportExports').textContent=String(h.reduce((n,x)=>n+(x.exports||0),0));
  $('reportLines').textContent=String(h.reduce((n,x)=>n+(x.lines||0),0));
  const range=$('reportRange').value;const days=range==='all'||range==='custom'?30:Number(range);
  barChart($('reportTrend'),lastDays(h,Math.min(days,31),l=>l.length).map(d=>({...d,tip:`${d.label}: ${d.value} sənəd`})),{label:'Gündəlik emal olunan sənəd sayı',empty:'Seçilmiş dövrdə sənəd yoxdur.'});
  statusDistribution($('reportBars'),h);
  const dr=$('discRows');dr.textContent='';
  if(!disc.length){const tr=element('tr');const td=element('td','Seçilmiş dövrdə uyğunsuzluq yoxdur.');td.colSpan=5;td.className='fv-empty';tr.append(td);dr.append(tr);}
  else disc.forEach(x=>{const tr=registerRowLite([x.number||'—',x.supplier||'—',fmtDate(x.checkedAt),x.total?money(itemAmount(x),x.currency):'—',x.difference?money(itemDiff(x),x.currency):'—'],[3,4]);tr.className='row-link';tr.addEventListener('click',()=>openRecord(x));dr.append(tr);});
  const sup={};h.forEach(x=>{const k=x.supplier||'Təchizatçı oxunmayıb';const s=sup[k]||(sup[k]={n:0,amt:{},d:0,r:0,a:0});s.n++;const a=itemAmount(x);if(a!=null){const c=x.currency||'—';s.amt[c]=(s.amt[c]||0)+a;}if(x.status==='DISCREPANCY')s.d++;if(x.status==='NEEDS_REVIEW')s.r++;if(x.approved||x.exports)s.a++;});
  const sr=$('supplierRows');sr.textContent='';const keys=Object.keys(sup).sort((a,b)=>sup[b].n-sup[a].n);
  if(!keys.length){const tr=element('tr');const td=element('td','Seçilmiş dövrdə məlumat yoxdur.');td.colSpan=6;td.className='fv-empty';tr.append(td);sr.append(tr);}
  else keys.forEach(k=>{const s=sup[k];sr.append(registerRowLite([k,String(s.n),Object.keys(s.amt).map(c=>money(s.amt[c],c)).join(' · ')||'—',String(s.d),String(s.r),String(s.a)],[1,2,3,4,5]));});
}
function registerRowLite(values,right=[]){const tr=element('tr');values.forEach((v,i)=>{const td=element('td',v);if(right.includes(i))td.className='r tabnum';if(i===0)td.classList.add('strong');tr.append(td);});return tr;}

// ---------------------------------------------------------------- notifications
function renderNotifications(){
  const items=attentionItems();const n=items.length;
  $('notifyCount').hidden=!n;$('notifyCount').textContent=n>9?'9+':String(n);
  $('notifyButton').setAttribute('aria-label',`Diqqət tələb edən sənədlər: ${n}`);
  $('notifyTotal').textContent=n?`${n} sənəd`:'';
  const list=$('notifyList');list.textContent='';
  if(!n){const e=element('div','Diqqət tələb edən sənəd yoxdur.');e.className='fv-menu-empty';list.append(e);return;}
  items.slice(0,12).forEach(a=>{const b=element('button');b.type='button';b.className='fv-menu-item';b.setAttribute('role','menuitem');
    const t=element('div');t.append(element('b',(a.item.number||'Nömrə oxunmayıb')+' · '+a.title),element('small',(a.item.supplier||'—')+' · '+a.text));
    b.append(badge('',a.kind==='bad'?'st-bad':(a.kind==='dup'?'st-info':'st-warn')),t);b.addEventListener('click',()=>{toggleNotify(false);openRecord(a.item);});list.append(b);});
}
function toggleNotify(force){const open=force??$('notifyMenu').hidden;$('notifyMenu').hidden=!open;$('notifyButton').setAttribute('aria-expanded',String(open));if(open)$('notifyList').querySelector('button')?.focus();}

// ============================================================================
// Upload and processing (real progress only)
// ============================================================================
const STEPS=[['upload','Sənəd yükləndi'],['text','Mətn çıxarıldı'],['lines','Məhsul sətirləri tanındı'],['finance','Maliyyə hesablamaları yoxlandı'],['done','Yoxlama tamamlandı']];
let lastUpload=null;
function renderSteps(st){
  ['uploadSteps','overlaySteps'].forEach(id=>{const host=$(id);if(!host)return;host.textContent='';
    STEPS.forEach(([k,label],i)=>{const s=st[k]||{};const li=element('li');li.className='fv-step '+(s.state||'');
      const m=element('span');m.className='fv-step-mark';const num=element('span',s.state==='done'?'✓':(s.state==='error'?'!':String(i+1)));m.append(num);
      const t=element('span',label);const small=element('small',s.note||'');li.append(m,t,small);
      if(s.state==='active')li.setAttribute('aria-current','step');host.append(li);});});
}
function setUploadBar(pct,indeterminate=false){const bar=$('uploadBar');bar.classList.toggle('indeterminate',indeterminate);bar.firstElementChild.style.width=indeterminate?'':pct+'%';bar.setAttribute('aria-valuenow',String(Math.round(pct)));}
function xhrExtract(payload,onUpload){
  return new Promise((resolve,reject)=>{
    const x=new XMLHttpRequest();x.open('POST','/extract');x.setRequestHeader('Content-Type','application/json');x.responseType='json';
    x.upload.onprogress=e=>{if(e.lengthComputable)onUpload(e.loaded/e.total*100,false);};
    x.upload.onload=()=>onUpload(100,true);
    x.onload=()=>{if(x.status>=200&&x.status<300&&x.response)resolve(x.response);else reject(Error((x.response&&x.response.error)||'Sənəd emal olunmadı.'));};
    x.onerror=()=>reject(Error('Lokal serverə qoşulmaq mümkün olmadı. BASLAT.bat pəncərəsinin açıq olduğunu yoxla.'));
    x.send(JSON.stringify(payload));
  });
}
function fmtSize(b){return b>=1024*1024?(b/1024/1024).toFixed(1).replace('.',',')+' MB':Math.max(1,Math.round(b/1024))+' KB';}
async function openDocument(file,name){
  if(busy||!file)return;
  const filename=name||file.name||'faktura.pdf';
  $('uploadError').hidden=true;
  if(!/\.pdf$/i.test(filename)&&file.type!=='application/pdf'){showUploadError('Yalnız PDF formatlı fayl qəbul edilir. Seçilən fayl: '+filename,false);return;}
  if(file.size>6*1024*1024){showUploadError(`PDF ${fmtSize(file.size)}-dır; limit 6 MB-dır. Daha kiçik fayl seç.`,false);return;}
  const mode=$('mode').value;
  if(mode!=='local'){showUploadError('Bu versiyada yalnız lokal AI agent emalı dəstəklənir.',false);return;}
  lastUpload={file,name:filename};busy=true;announce();
  const onPage=activePage==='newCheck'&&!$('home').hidden;
  $('fileCard').hidden=false;$('fileName').textContent=filename;$('fileMeta').textContent=fmtSize(file.size)+' · lokal AI agent';setUploadBar(0);
  $('loadingText').textContent=filename;$('loadingOverlay').hidden=onPage;
  setLoadState(true);
  const st={upload:{state:'active',note:'0%'}};renderSteps(st);
  try{
    const next=await xhrExtract({data:await toBase64(file),mode,filename},(pct,complete)=>{
      setUploadBar(pct);st.upload={state:complete?'done':'active',note:complete?fmtSize(file.size):Math.round(pct)+'%'};
      if(complete){st.text={state:'active',note:'serverdə emal olunur…'};setUploadBar(100,true);}
      renderSteps(st);
    });
    setUploadBar(100);
    normalizeDoc(next.doc);
    const chars=(next.pages||[]).reduce((n,p)=>n+p.length,0);
    st.upload={state:'done',note:fmtSize(file.size)};
    st.text={state:'done',note:`${(next.pages||[]).length} səhifə · ${chars.toLocaleString('az')} simvol`};
    st.lines={state:'done',note:`${next.doc.rows.length} sətir`+(next.doc.summary&&Object.values(next.doc.summary).some(Boolean)?' + yekun hissəsi':'')};
    const steps=next.check.reconciliation||[];
    const mism=steps.filter(s=>s.status==='mismatch').length,rev=steps.filter(s=>s.status==='review').length;
    st.finance={state:'done',note:`${steps.length} addım yoxlandı · `+(mism?`${mism} fərq`:(rev?`${rev} yoxlanmadı`:'fərq yoxdur'))};
    st.done={state:'done',note:statusUi(next.check.status).label};
    renderSteps(st);
    if(sourceUrl)URL.revokeObjectURL(sourceUrl);
    sourceUrl=URL.createObjectURL(new Blob([file],{type:'application/pdf'}));
    showReview(next,filename);
    loadHistory();
  }catch(e){
    for(const [k] of STEPS){if(st[k]?.state==='active'){st[k]={state:'error',note:'dayandı'};break;}if(!st[k]){st[k]={state:'error',note:'dayandı'};break;}}
    renderSteps(st);setUploadBar(0);
    showUploadError(e.message,true);
    if(!onPage){showPage('newCheck');}
  }
  finally{busy=false;setLoadState(false);$('loadingOverlay').hidden=true;$('upload').value='';}
}
function showUploadError(text,retry){
  $('uploadErrorText').textContent=text;$('uploadError').hidden=false;$('retryUpload').hidden=!retry;
  if(!$('review').hidden){announce(text,true);return;}
  if(activePage!=='newCheck')showPage('newCheck');
}
function setLoadState(v){$('drop').disabled=v;$('mode').disabled=v;document.querySelectorAll('[data-sample]').forEach(b=>b.disabled=v);}
async function openSample(name){
  if(busy)return;
  try{const r=await fetch('/samples/'+encodeURIComponent(name));if(!r.ok)throw Error('Nümunə PDF tapılmadı.');await openDocument(await r.blob(),name);}
  catch(e){announce(e.message,true);}
}
async function openRecord(item){
  if(busy)return;
  if(!$('review').hidden&&!(await leaveReview()))return;
  try{const next=await(await api('/reopen',{record_id:item.id})).json();normalizeDoc(next.doc);if(sourceUrl){URL.revokeObjectURL(sourceUrl);sourceUrl='';}showReview(next,next.filename||item.filename);announce('Sənəd bu server sessiyasının yaddaşından açıldı. Orijinal PDF faylı saxlanmadığı üçün “Orijinal PDF” düyməsi işləmir.');return;}
  catch{/* not in memory: fall through */}
  if(item.sample){await openSample(item.sample);return;}
  showPage('newCheck');announce(`“${item.number||item.filename}” yaddaşda deyil. Məxfilik üçün PDF saxlanmır — orijinal faylı yenidən seç.`,true);
}

// ============================================================================
// Review workspace
// ============================================================================
const SUMMARY_KEYS=['subtotal','discount','vat','vat_rate','charges','vat_mode'];
const SUMMARY_FIELDS=[['subtotal','Ara cəm'],['discount','Endirim'],['vat','ƏDV məbləği'],['vat_rate','ƏDV dərəcəsi, %'],['charges','Əlavə xərclər'],['total','Sənədin yekunu']];
const VAT_MODE_OPTIONS=[['','Sənəddə göstərilməyib'],['exclusive','ƏDV yekuna əlavə olunur'],['inclusive','ƏDV qiymətlərə daxildir']];
const ADJ_OPTIONS=[['','Seçilməyib'],['discount','Endirim (çıxılır)'],['charge','Əlavə xərc (əlavə olunur)'],['ignore','Məlumat üçündür (hesablanmır)']];
let fields={};

// Frontend/backend contract: every row carries every column as a string, so a value can never
// silently disappear between the JSON response and the table.
function normalizeDoc(doc){
  doc.meta=doc.meta||{};for(const k of [...Object.keys(metaLabels),'total'])doc.meta[k]=safeText(doc.meta[k]);
  doc.rows=(Array.isArray(doc.rows)?doc.rows:[]).map(r=>{const row=r&&typeof r==='object'?r:{};for(const k of Object.keys(columns))row[k]=safeText(row[k]);return row;});
  doc.summary=doc.summary||{};for(const k of SUMMARY_KEYS)doc.summary[k]=safeText(doc.summary[k]);
  doc.adjustments=Array.isArray(doc.adjustments)?doc.adjustments:[];
  return doc;
}
function showReview(next,filename){
  if($('home').hidden===false)previousPage=activePage;
  state={...next,original:JSON.parse(JSON.stringify(next.doc)),filename,downloading:false,approving:false,pending:false,voided:false,approval:next.approval||null};
  revision++;dirty=false;approved=false;
  $('reason').value='';$('dupAck').checked=false;$('reasonBox').hidden=true;
  $('home').hidden=true;$('review').hidden=false;
  $('pageTitle').textContent='Sənəd yoxlaması';
  document.querySelectorAll('.nav-item[data-page]').forEach(btn=>btn.classList.toggle('active',btn.dataset.page==='documents'));
  drawDoc();renderCheck(next.check);window.scrollTo({top:0});
  $('docTitle').focus?.();
}
function fieldCell(key,label,value,edit,opts={}){
  const wrap=element(opts.tag||'div');wrap.className='field-wrap';
  let input;
  if(opts.options){
    input=element('select');opts.options.forEach(([v,t])=>{const o=element('option',t);o.value=v;input.append(o);});
    input.value=value||'';input.addEventListener('change',()=>{edit(input.value);changed();});
  }else{
    input=element('input');input.value=value==null?'':String(value);input.maxLength=600;input.autocomplete='off';
    if(opts.numeric)input.inputMode='decimal';
    input.addEventListener('input',()=>{edit(input.value);changed();});
  }
  input.setAttribute('aria-label',label);
  const flag=element('span','Oxunmadı');flag.className='field-flag';flag.hidden=true;flag.setAttribute('aria-hidden','true');
  wrap.append(input,flag);fields[key]={input,flag,wrap};
  return wrap;
}
function drawDoc(){
  const {doc,pages,mode,filename}=state;fields={};
  $('docTitle').textContent=doc.meta.number||'Nömrə oxunmayıb';$('docTitle').tabIndex=-1;
  $('hdrSupplier').textContent=doc.meta.supplier||'oxunmayıb';$('hdrDate').textContent=doc.meta.date||'oxunmayıb';
  $('docSub').textContent=filename+' · '+(pages||[]).length+' səhifə';
  $('modeLabel').textContent='Lokal AI agent';
  $('sourceBtn').disabled=!sourceUrl;$('sourceBtn').title=sourceUrl?'':'Orijinal PDF bu sessiyada mövcud deyil';
  $('meta').textContent='';
  for(const [key,title] of Object.entries(metaLabels)){
    const label=element('label');label.append(element('span',title),fieldCell('meta.'+key,title,doc.meta[key],v=>{doc.meta[key]=v;if(key==='number')$('docTitle').textContent=v||'Nömrə oxunmayıb';if(key==='supplier')$('hdrSupplier').textContent=v||'oxunmayıb';if(key==='date')$('hdrDate').textContent=v||'oxunmayıb';}));$('meta').append(label);
  }
  $('summaryFields').textContent='';
  for(const [key,title] of SUMMARY_FIELDS){
    const label=element('label');label.className='summary-field'+(key==='total'?' summary-total':'');
    const get=key==='total'?()=>doc.meta.total:()=>doc.summary[key];
    const set=key==='total'?v=>doc.meta.total=v:v=>doc.summary[key]=v;
    label.append(element('span',title),fieldCell(key==='total'?'meta.total':'summary.'+key,title,get(),set,{numeric:true}));
    $('summaryFields').append(label);
  }
  const modeLabel=element('label');modeLabel.className='summary-field summary-mode';
  modeLabel.append(element('span','ƏDV rejimi'),fieldCell('summary.vat_mode','ƏDV rejimi',doc.summary.vat_mode,v=>doc.summary.vat_mode=v,{options:VAT_MODE_OPTIONS}));
  $('summaryFields').append(modeLabel);
  $('adjustmentRows').textContent='';$('adjustmentBox').hidden=!doc.adjustments.length;
  doc.adjustments.forEach((a,i)=>{
    const row=element('label');row.className='adjustment-row';
    row.append(element('span',safeText(a.label)+' · '+safeText(a.amount)),fieldCell('adj.'+i,'“'+safeText(a.label)+'” sətrinin növü',a.treat_as||'',v=>a.treat_as=v,{options:ADJ_OPTIONS}));
    $('adjustmentRows').append(row);
  });
  $('rows').textContent='';
  doc.rows.forEach((row,i)=>{
    const tr=element('tr');tr.append(element('td',String(i+1)));
    for(const [key,title] of Object.entries(columns))tr.append(productCell(i,key,title,row));
    const calc=element('td');calc.className='calc-cell';calc.append(element('b','—'));
    const diff=element('td');diff.className='diff-cell';diff.append(element('span','—'));
    tr.append(calc,diff,element('td',row.page||'—'));$('rows').append(tr);
  });
  $('sourceText').textContent='';
  (pages||[]).forEach((p,i)=>{$('sourceText').append(element('h4',(i+1)+'. səhifə'),element('pre',p));});
  // Exactly what the browser received for the product table (diagnostics + audit).
  $('rawRows').textContent=JSON.stringify(doc.rows.map(r=>Object.fromEntries(['page',...Object.keys(columns)].map(k=>[k,r[k]]))),null,1);
  document.querySelectorAll('.source-panel').forEach(d=>d.open=false);
}
// Product values are rendered as plain cell text (the same rendering path as the "Hesablanan"
// column), so an extracted value is always visible. Clicking the cell switches it to an input.
function productCell(i,key,title,row){
  const td=element('td');td.className='prod-cell';
  const view=element('button');view.type='button';view.className='cell-view';view.dataset.row=String(i);view.dataset.col=key;
  const label=title+' · '+(i+1)+'-ci sətir';
  const wrap=fieldCell('row.'+i+'.'+key,label,row[key],v=>{row[key]=v;paint();},{numeric:['price','qty','amount'].includes(key)});
  const f=fields['row.'+i+'.'+key];f.view=view;wrap.hidden=true;
  function paint(){const v=safeText(row[key]).trim();view.textContent=v||'Oxunmadı';view.classList.toggle('is-empty',!v);view.setAttribute('aria-label',label+': '+(v||'oxunmadı')+'. Düzəliş etmək üçün kliklə.');}
  function close(){wrap.hidden=true;view.hidden=false;paint();}
  view.addEventListener('click',()=>{view.hidden=true;wrap.hidden=false;f.input.focus();f.input.select();});
  view.addEventListener('keydown',e=>gridKey(e,i,key));
  f.input.addEventListener('blur',close);
  f.input.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key==='Escape'){e.preventDefault();f.input.blur();view.focus();}});
  paint();td.append(view,wrap);return td;
}
function gridKey(e,i,key){
  const keys=Object.keys(columns);const c=keys.indexOf(key);let r=i,k=c;
  if(e.key==='ArrowDown')r++;else if(e.key==='ArrowUp')r--;else if(e.key==='ArrowRight'&&e.ctrlKey)k++;else if(e.key==='ArrowLeft'&&e.ctrlKey)k--;else return;
  const target=document.querySelector(`.cell-view[data-row="${r}"][data-col="${keys[k]}"]`);if(target){e.preventDefault();target.focus();}
}
function markField(key,kind,note){
  const f=fields[key];if(!f)return;
  if(f.view){f.view.classList.remove('is-missing','is-invalid','is-flag');f.view.removeAttribute('title');if(kind){f.view.classList.add('is-'+kind);if(note)f.view.title=note;}}
  f.wrap.classList.remove('is-missing','is-invalid','is-flag');
  f.input.removeAttribute('aria-invalid');f.input.removeAttribute('title');f.flag.hidden=true;
  if(f.input.tagName==='INPUT')f.input.placeholder='';
  if(!kind)return;
  f.wrap.classList.add('is-'+kind);
  if(kind!=='flag')f.input.setAttribute('aria-invalid','true');
  if(note)f.input.title=note;
  if(kind==='missing'){f.flag.hidden=false;f.flag.textContent='Oxunmadı';if(f.input.tagName==='INPUT')f.input.placeholder='Oxunmadı — PDF-dən daxil et';}
  if(kind==='invalid'){f.flag.hidden=false;f.flag.textContent='Yoxla';}
}
function renderVerdict(check){
  const ui=statusUi(check.status);const verdict=$('verdict');verdict.textContent='';
  verdict.className='verdict-banner verdict-'+ui.banner;
  const head=element('div');head.className='verdict-head';
  const icon=element('span',ui.icon);icon.className='verdict-icon';icon.setAttribute('aria-hidden','true');
  const title={VERIFIED:'Bütün yoxlamalar keçdi. Sənəd təsdiq üçün hazırdır.',NEEDS_REVIEW:'İnsan yoxlaması tələb olunur. Təsdiq bağlıdır.',DISCREPANCY:'Maliyyə uyğunsuzluğu tapıldı. Təsdiq və ixrac bağlıdır.'}[check.status]||'Yoxlama tamamlanmadı.';
  const body=element('div');body.append(element('strong',title),element('p',check.explanation||''));head.append(icon,body);verdict.append(head);
  [['Təsdiqlənmiş uyğunsuzluqlar','discrepancy'],['Yoxlama tələb edən məqamlar','review']].forEach(([label,kind])=>{
    const items=(check.issues||[]).filter(x=>x.kind===kind);if(!items.length)return;
    const sec=element('div');sec.className='verdict-group verdict-'+kind;sec.append(element('b',label+' · '+items.length));
    const ul=element('ul');items.forEach(x=>ul.append(element('li',x.message)));sec.append(ul);verdict.append(sec);
  });
  if((check.info||[]).length){const sec=element('div');sec.className='verdict-group verdict-info';sec.append(element('b','Qeydlər'));const ul=element('ul');check.info.forEach(x=>ul.append(element('li',x)));sec.append(ul);verdict.append(sec);}
}
function renderDuplicates(check){
  const dup=check.duplicates||{matches:[]};const box=$('duplicateBox');
  if(!dup.matches||!dup.matches.length){box.hidden=true;return;}
  box.hidden=false;box.classList.toggle('blocking',!!dup.blocking);
  $('duplicateTitle').textContent=dup.blocking?'Ehtimal olunan təkrar faktura — təsdiq əsaslandırma tələb edir':'Bu faktura bu iş sahəsində əvvəl emal olunub';
  $('duplicateText').textContent=dup.blocking?'Uyğun gələn qeydlərdən biri artıq təsdiqlənib və ya ixrac edilib. Təkrar ödəniş riskini istisna et.':'Əvvəlki emal təsdiqlənməyib və ixrac edilməyib. Məlumat üçün göstərilir.';
  const list=$('duplicateList');list.textContent='';
  const kindText={same_file:'Eyni PDF faylı',same_number:'Eyni təchizatçı və nömrə',same_amount:'Eyni təchizatçı, tarix və məbləğ'};
  dup.matches.forEach(m=>{
    const prev=m.exports?badge(`İxrac edilib · ${m.exports}`,'st-export'):(m.approved_at?badge('Təsdiqlənib','st-approved'):badge('Yalnız yoxlanılıb','st-pending'));
    const tr=element('tr');const c0=element('td');const b=element('span',m.number||'Nömrəsiz');b.className='strong';const s=element('span',fmtDate(m.checked_at));s.className='sub';c0.append(b,s);
    const amt=element('td',(m.total||'—')+' '+(m.currency||''));amt.className='r tabnum';
    const pv=element('td');pv.append(prev);
    tr.append(c0,element('td',m.supplier||'—'),element('td',fmtDay(m.invoice_date)||'—'),amt,pv,element('td',kindText[m.kind]||m.reason));list.append(tr);
  });
  $('duplicateAckRow').hidden=!dup.blocking;
}
function renderFinance(check){
  const f=check.financials||{};const cur=f.currency||'';const host=$('financeFigures');host.textContent='';
  const steps=check.reconciliation||[];const vatStep=steps.find(s=>s.id==='vat_rate');
  const modeText={exclusive:'yekuna əlavə olunur',inclusive:'qiymətlərə daxildir','':'rejim göstərilməyib'}[f.vat_mode||''];
  const d=(a,b)=>{const x=cents(a),y=cents(b);return x==null||y==null?null:x-y;};
  const rows=[
    {op:'',label:'Məhsul sətirlərinin cəmi',doc:f.lines_reported,calc:f.lines_calculated,diff:d(f.lines_calculated,f.lines_reported),note:'Σ PDF məbləği · Σ miqdar × qiymət'},
    {op:'',label:'Ara cəm',doc:f.subtotal_printed||'',calc:f.lines_calculated,diff:f.subtotal_printed?d(f.lines_calculated,f.subtotal_printed):null,note:f.subtotal_printed?'':'Sənəddə ayrıca yoxdur'},
    {op:'−',label:'Endirim',doc:f.discount,calc:'',diff:null,note:'Sənəddən'},
    {op:'+',label:'ƏDV'+(f.vat_rate?` (${f.vat_rate}%)`:''),doc:f.vat?(f.vat_mode==='inclusive'?`(${f.vat})`:f.vat):'',calc:vatStep?vatStep.left:'',diff:vatStep?d(vatStep.left,f.vat):null,note:f.vat?modeText:'Göstərilməyib'},
    {op:'+',label:'Əlavə xərclər',doc:f.charges,calc:'',diff:null,note:'Sənəddən'},
    {op:'=',label:'Yekun',doc:f.total_printed,calc:f.total_recalculated,diff:cents(f.difference),note:'',cls:'total'},
  ];
  const table=element('table');table.className='fv-table fv-recon-table';
  const thead=element('thead');const hr=element('tr');[['',''],['Sətir',''],['Sənəddə','r'],['Yenidən hesablanan','r'],['Fərq','r']].forEach(([t,c])=>{const th=element('th',t);th.scope='col';if(c)th.className=c;hr.append(th);});thead.append(hr);
  const tb=element('tbody');
  rows.forEach(r=>{
    if(!r.doc&&!r.calc&&r.op&&r.op!=='=')return; // nothing printed, nothing to show
    const tr=element('tr');if(r.cls)tr.className=r.cls;
    const op=element('td',r.op);op.className='op';
    const lab=element('td');lab.append(element('span',r.label));if(r.note){const s=element('span',r.note);s.className='sub';lab.append(s);}
    const doc=element('td',r.doc?`${r.doc} ${cur}`:'—');doc.className='r tabnum'+(r.doc?'':' muted');
    const calc=element('td',r.calc?`${r.calc} ${cur}`:'—');calc.className='r tabnum'+(r.calc?'':' muted');
    const diff=element('td');diff.className='r tabnum st';
    if(r.diff==null)diff.textContent='—';else if(r.diff===0)diff.append(badge('0,00','st-ok'));else diff.append(badge((r.diff>0?'+':'')+money(r.diff),'st-bad'));
    tr.append(op,lab,doc,calc,diff);tb.append(tr);
  });
  table.append(thead,tb);host.append(table);
  const ol=$('reconSteps');ol.textContent='';
  steps.forEach(s=>{
    const li=element('li');li.className='recon-step step-'+s.status;
    const mark=element('span',{ok:'✓',mismatch:'!',review:'?',info:'i'}[s.status]||'·');mark.className='recon-mark';mark.setAttribute('aria-hidden','true');
    const body=element('div');body.append(element('b',s.label),element('code',s.formula||''),element('small',s.detail||''));
    const st=element('span',{ok:'Uyğundur',mismatch:'Fərq var',review:'Yoxlanmadı',info:'Məlumat'}[s.status]||s.status);st.className='recon-status';
    li.append(mark,body,st);ol.append(li);
  });
}
function exportPreference(){try{return localStorage.getItem('faktura.export')||'xlsx';}catch{return 'xlsx';}}
function updateButtons(){
  if(!state)return;
  const check=state.check||{};const dup=check.duplicates||{};
  const ack=$('dupAck').checked;const reason=$('reason').value.trim();
  const needReason=dirty||(dup.blocking&&ack);
  $('reasonBox').hidden=!(dirty||dup.blocking);
  $('reasonLabel').textContent=dirty&&dup.blocking?'Düzəlişin və təkrar faktura qərarının əsası':(dup.blocking?'Təkrar faktura qərarının əsası':'Dəyişikliyin səbəbi');
  const verified=check.status==='VERIFIED';
  const canApprove=verified&&!state.pending&&!state.approving&&!state.downloading&&(!needReason||reason.length>0);
  $('approve').disabled=approved?(state.downloading||state.approving):!canApprove;
  $('approve').classList.toggle('approved',approved);
  $('approve').setAttribute('aria-pressed',String(approved));
  $('approveTitle').textContent=approved?'Təsdiq verildi ✓':(state.approving?'Təsdiq göndərilir…':'Yoxlamanı təsdiqlə');
  $('approveSub').textContent=approved?'Ləğv etmək üçün yenidən kliklə':'Serverdə bu versiyaya bağlanır';
  $('xlsx').disabled=!approved||state.downloading||state.pending;
  $('csv').disabled=!approved||state.downloading||state.pending;
  const pref=exportPreference();$('xlsx').classList.toggle('fv-btn-primary',pref==='xlsx');$('csv').classList.toggle('fv-btn-primary',pref==='csv');
  $('stepApproval').classList.toggle('done',approved);
  let kind,title,hint;
  if(approved){kind='approved';title='Təsdiqləndi';hint=[state.approval?.by,state.approval?.at?fmtDate(state.approval.at):''].filter(Boolean).join(' · ')+'. Excel və ya CSV endir. Düzəliş etsən, təsdiq ləğv olunacaq.';}
  else if(state.pending){kind='review';title='Yenidən hesablanır';hint='Dəyişiklik serverdə yoxlanılır…';}
  else if(check.status==='DISCREPANCY'){kind='blocked';title='Təsdiq bağlıdır';hint='Təsdiqlənmiş uyğunsuzluq aradan qaldırılana qədər təsdiq mümkün deyil.';}
  else if(check.status==='NEEDS_REVIEW'){kind='review';title='Təsdiq bağlıdır — yoxlama tələb olunur';hint=dup.blocking&&!ack?'Təkrar faktura xəbərdarlığını yoxla və qutunu işarələ.':'Çatışmayan və ya qeyri-müəyyən məlumatı orijinal PDF ilə tamamla.';}
  else if(state.voided&&!(needReason&&!reason)){kind='void';title='Əvvəlki təsdiq ləğv edildi';hint='Sənəd təsdiqdən sonra dəyişdirilib. Yenidən yoxlandı — təsdiq üçün hazırdır.';}
  else if(needReason&&!reason){kind='review';title='Səbəb tələb olunur';hint=dup.blocking?'Təkrar faktura qərarının əsasını yaz.':'Sənəddə düzəliş edilib. Təsdiqdən əvvəl səbəbini yaz.';}
  else{kind='ok';title='Təsdiqə hazırdır';hint='Server bütün yoxlamaları təsdiqləyib. Təsdiq düyməsinə bir dəfə kliklə.';}
  $('approvalState').className='fv-approval-state '+kind;
  $('approvalIco').textContent={approved:'✓',ok:'✓',blocked:'!',review:'?',void:'↺'}[kind];
  $('approvalStateTitle').textContent=title;$('approvalHint').textContent=hint;
  $('exportStatus').textContent=approved?'İxrac aktivdir. Fayl təsdiqlənmiş versiyadan yaradılır.':'İxrac yalnız serverdə təsdiqdən sonra aktiv olur.';
}
function renderAgents(agents){
  const host=$('agentStatus');host.textContent='';
  (Array.isArray(agents)?agents:[]).forEach(agent=>{const card=element('article');card.append(element('b',agent.name),element('small',agent.detail));host.append(card);});
  $('agentCount').textContent=(agents||[]).length+' yoxlama modulu';
}
function renderCheck(check){
  state.check=check;state.pending=false;approved=!!check.approved;$('recheckState').hidden=true;
  const m=state.doc.meta;const f=check.financials||{};const cur=f.currency||m.currency||'';const ui=statusUi(check.status);
  $('docTitle').textContent=m.number||'Nömrə oxunmayıb';
  $('kRows').textContent=state.doc.rows.length;
  $('kStatus').textContent='';$('kStatus').append(statusBadge(check.status));
  $('kTotal').textContent=f.total_printed?f.total_printed+' '+cur:'Oxunmadı';
  $('kCalc').textContent=f.total_recalculated?f.total_recalculated+' '+cur:'—';
  const diff=f.difference;const nonzero=diff&&diff.replace(/[−\-\s]/g,'')!=='0,00';
  $('kDiff').textContent=diff?((nonzero&&!diff.startsWith('-')?'+':'')+diff+' '+cur):'—';
  $('kDiff').className=diff?(nonzero?'diff-bad':'diff-good'):'diff-unknown';
  renderVerdict(check);renderDuplicates(check);renderFinance(check);
  Object.keys(fields).forEach(k=>markField(k,null));
  (check.lines||[]).forEach((line,i)=>{
    const tr=$('rows').children[i];if(!tr)return;
    tr.classList.toggle('flag',line.status==='discrepancy');tr.classList.toggle('review',line.status==='review');
    const calc=tr.querySelector('.calc-cell');calc.firstChild.textContent=line.expected||'—';
    const d=tr.querySelector('.diff-cell').firstChild;const nz=line.delta&&line.delta.replace(/[−\-\s]/g,'')!=='0,00';
    d.textContent=nz?((line.delta.startsWith('-')?'':'+')+line.delta):(line.status==='review'?'Yoxla':(line.expected?'0,00':'—'));
    d.className=line.status==='discrepancy'?'bad':(line.status==='review'?'warn':'good');
    tr.title=[...(line.notes||[]),...(line.info||[])].join(' ');
    (line.missing||[]).forEach(k=>markField('row.'+i+'.'+k,'missing',(line.notes||[]).join(' ')));
    (line.invalid||[]).forEach(k=>markField('row.'+i+'.'+k,'invalid',(line.notes||[]).join(' ')));
    if(line.status==='discrepancy')markField('row.'+i+'.amount','flag',(line.notes||[]).join(' '));
  });
  (check.issues||[]).forEach(x=>{
    if(!x.field)return;
    if(x.scope==='meta')markField('meta.'+x.field,state.doc.meta[x.field]?'invalid':'missing',x.message);
    if(x.scope==='summary'){const key=x.field==='total'?'meta.total':'summary.'+x.field;const val=x.field==='total'?state.doc.meta.total:state.doc.summary[x.field];markField(key,x.kind==='discrepancy'?'flag':(val?'invalid':'missing'),x.message);}
  });
  renderAgents(check.agents);
  $('reviewStatus').textContent=ui.label;$('reviewStatus').className='fv-badge '+ui.badge;
  updateButtons();
}
function changed(){
  if(!state)return;
  const version=++revision;clearTimeout(timer);state.pending=true;
  if(approved)state.voided=true;
  approved=false;state.approval=null;
  dirty=JSON.stringify(state.doc)!==JSON.stringify(state.original);
  $('recheckState').hidden=false;
  updateButtons();
  timer=setTimeout(async()=>{
    try{
      const check=await(await api('/check',{id:state.id,doc:state.doc,acknowledge_duplicate:$('dupAck').checked})).json();
      if(version===revision&&state){renderCheck(check);}
    }catch(e){if(version===revision&&state){state.pending=false;$('recheckState').hidden=true;state.check={...(state.check||{}),status:'NEEDS_REVIEW',ready:false};$('reviewStatus').textContent='Yenidən yoxlama alınmadı';$('reviewStatus').className='fv-badge st-warn';$('verdict').textContent='Təkrar yoxlama tamamlanmadı. Təsdiq və ixrac təhlükəsizlik üçün bağlı saxlanılıb.';$('verdict').className='verdict-banner verdict-review';updateButtons();announce(e.message,true);}}
  },260);
}
async function toggleApproval(){
  if(!state||state.pending||state.approving||state.downloading)return;
  state.approving=true;updateButtons();
  try{
    if(approved){
      await api('/approve',{id:state.id,doc:state.doc,revoke:true});
      approved=false;state.approval=null;announce('Təsdiq ləğv edildi.');
    }else{
      const res=await(await api('/approve',{id:state.id,doc:state.doc,reason:$('reason').value,acknowledge_duplicate:$('dupAck').checked})).json();
      state.approving=false;state.voided=false;renderCheck({...res.check,approved:res.approved});state.approval=res.approval;
      announce('Təsdiq serverdə qeydə alındı. Excel və CSV ixracı aktivdir.');
    }
    loadHistory();
  }catch(e){announce(e.message,true);}
  finally{if(state){state.approving=false;updateButtons();}}
}
async function download(format){
  if(!state||state.downloading||!approved)return;
  state.downloading=true;updateButtons();
  try{
    const r=await api('/export',{id:state.id,doc:state.doc,format,reason:$('reason').value});
    const url=URL.createObjectURL(await r.blob()),a=element('a');
    a.href=url;a.download=(state.doc.meta.number||'faktura').replace(/[^\w.-]/g,'_')+'_ERP.'+format;
    document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),3000);
    announce(format.toUpperCase()+' faylı hazırdır. Kompüterinin Downloads qovluğuna bax.');loadHistory();
  }catch(e){announce(e.message,true);}
  finally{if(state){state.downloading=false;updateButtons();}}
}
async function leaveReview(){
  if(state?.downloading)return false;
  if(dirty&&!(await confirmAction('Bu sənəddə yadda saxlanmamış düzəlişlər var. Bağlanılsın? Düzəlişlər itəcək.','Bağla')))return false;
  closeReview();return true;
}
function closeReview(){
  revision++;clearTimeout(timer);state=null;dirty=false;approved=false;fields={};
  $('review').hidden=true;$('home').hidden=false;announce();
  if(sourceUrl){URL.revokeObjectURL(sourceUrl);sourceUrl='';}
  showPage(previousPage||'overview');
}

// ============================================================================
// Event wiring
// ============================================================================
document.querySelectorAll('[data-page]').forEach(btn=>btn.addEventListener('click',async()=>{
  if(state?.downloading)return;
  if(!$('review').hidden){if(!(await leaveReview()))return;}
  showPage(btn.dataset.page);
}));
document.querySelectorAll('[data-page-link]').forEach(link=>link.addEventListener('click',async e=>{
  e.preventDefault();
  if(!$('review').hidden){if(!(await leaveReview()))return;}
  showPage(link.dataset.pageLink);
}));
$('headerNew').addEventListener('click',async()=>{if(!$('review').hidden&&!(await leaveReview()))return;showPage('newCheck');});
$('overviewNew').addEventListener('click',()=>showPage('newCheck'));
$('startDemo').addEventListener('click',()=>openSample('01_yoxlama.pdf'));
$('drop').addEventListener('click',()=>$('upload').click());
$('upload').addEventListener('change',()=>openDocument($('upload').files[0],$('upload').files[0]?.name));
for(const type of ['dragenter','dragover','dragleave','drop'])$('drop').addEventListener(type,e=>{
  e.preventDefault();$('drop').classList.toggle('over',type==='dragover'||type==='dragenter');
  if(type==='drop')openDocument(e.dataTransfer.files[0],e.dataTransfer.files[0]?.name);
});
$('retryUpload').addEventListener('click',()=>{if(lastUpload)openDocument(lastUpload.file,lastUpload.name);});
document.querySelectorAll('[data-sample]').forEach(b=>b.addEventListener('click',()=>openSample(b.dataset.sample)));
$('back').addEventListener('click',leaveReview);
$('sourceBtn').addEventListener('click',()=>{if(sourceUrl)window.open(sourceUrl,'_blank','noopener');});
$('approve').addEventListener('click',toggleApproval);
$('reason').addEventListener('input',updateButtons);
$('dupAck').addEventListener('change',changed);
$('xlsx').addEventListener('click',()=>download('xlsx'));
$('csv').addEventListener('click',()=>download('csv'));
$('mode').addEventListener('change',()=>{modeNote();try{localStorage.setItem('faktura.mode',$('mode').value);}catch{}});
// sidebar, mobile nav, notifications
$('sidebarCollapse').addEventListener('click',()=>setCollapsed(!$('fvRoot').classList.contains('collapsed')));
$('sidebarDefault').addEventListener('change',()=>setCollapsed($('sidebarDefault').checked));
$('mobileNav').addEventListener('click',()=>{$('fvRoot').classList.add('nav-open');$('sideScrim').hidden=false;$('mobileNav').setAttribute('aria-expanded','true');document.querySelector('.fv-nav.active')?.focus();});
$('sideScrim').addEventListener('click',closeMobileNav);
$('notifyButton').addEventListener('click',e=>{e.stopPropagation();toggleNotify();});
document.addEventListener('click',e=>{if(!$('notifyMenu').hidden&&!e.target.closest('.fv-menu-wrap'))toggleNotify(false);});
document.addEventListener('keydown',e=>{
  if(e.key==='Escape'){if(!$('notifyMenu').hidden){toggleNotify(false);$('notifyButton').focus();}closeMobileNav();}
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'&&!$('appShell').hidden){e.preventDefault();$('globalSearch').focus();}
});
// register filters, sorting, paging, exports
['documentSearch','statusFilter','approvalFilter','dateFrom','dateTo','amountMin','amountMax'].forEach(id=>$(id).addEventListener(id==='documentSearch'||id.startsWith('amount')?'input':'change',()=>{listPage=1;renderRegister();}));
$('clearFilters').addEventListener('click',()=>{['documentSearch','dateFrom','dateTo','amountMin','amountMax'].forEach(id=>$(id).value='');$('statusFilter').value='all';$('approvalFilter').value='all';listPage=1;renderRegister();});
document.querySelectorAll('[data-sort]').forEach(b=>b.addEventListener('click',()=>{const k=b.dataset.sort;sortState=sortState.key===k?{key:k,dir:-sortState.dir}:{key:k,dir:k==='updatedAt'||k==='amount'?-1:1};renderRegister();}));
$('pagePrev').addEventListener('click',()=>{listPage=Math.max(1,listPage-1);renderRegister();});
$('pageNext').addEventListener('click',()=>{listPage++;renderRegister();});
$('exportRegister').addEventListener('click',()=>{const rows=filteredHistory();if(!rows.length){announce('İxrac üçün sənəd yoxdur.',true);return;}downloadText('faktura_siyahisi.csv',journalCsv(rows));announce(`${rows.length} sənəd CSV kimi endirildi.`);});
$('exportJournal').addEventListener('click',()=>{const rows=readHistory();if(!rows.length){announce('Jurnal boşdur.',true);return;}downloadText('yoxlama_jurnali.csv',journalCsv(rows));announce('Jurnal CSV kimi endirildi.');});
['reportRange','reportFrom','reportTo'].forEach(id=>$(id).addEventListener('change',renderReports));
$('exportReport').addEventListener('click',()=>{const rows=reportItems();if(!rows.length){announce('Seçilmiş dövrdə məlumat yoxdur.',true);return;}downloadText('yoxlama_hesabati.csv',journalCsv(rows));announce('Hesabat CSV kimi endirildi.');});
$('globalSearch').addEventListener('input',async()=>{
  const q=$('globalSearch').value;
  if(!$('review').hidden){if(!(await leaveReview()))return;}
  if(activePage!=='documents')showPage('documents',{preserveSearch:true,query:q});
  else $('documentSearch').value=q;
  renderHistory();
});
$('themeSelect').addEventListener('change',()=>applyTheme($('themeSelect').value));
$('themeToggle').addEventListener('click',toggleTheme);
$('landingThemeToggle').addEventListener('click',toggleTheme);
$('defaultMode').addEventListener('change',()=>applyDefaultMode($('defaultMode').value));
$('defaultExport').addEventListener('change',()=>{try{localStorage.setItem('faktura.export',$('defaultExport').value);}catch{}announce('Əsas ixrac formatı yadda saxlanıldı.');});
async function clearHistory(){
  if(!readHistory().length){announce('Silinəcək jurnal yoxdur.');return;}
  if(!(await confirmAction('Bu iş sahəsinin bütün yoxlama jurnalı silinsin? Duplicate Guard silinmiş qeydləri artıq görməyəcək. PDF fayllarına toxunulmur.','Jurnalı sil')))return;
  try{await api('/history/clear',{});historyCache=[];refreshWorkspace();announce('Yoxlama jurnalı silindi.');}catch(e){announce(e.message,true);}
}
$('clearHistory').addEventListener('click',clearHistory);
$('clearHistoryInline').addEventListener('click',clearHistory);
$('settingsLogout').addEventListener('click',logout);
document.querySelectorAll('.fv-subnav a').forEach(a=>a.addEventListener('click',e=>{e.preventDefault();const t=document.querySelector(a.getAttribute('href'));if(t){t.scrollIntoView({behavior:'smooth',block:'start'});t.querySelector('h2')?.setAttribute('tabindex','-1');}a.parentElement.querySelectorAll('a').forEach(x=>x.classList.toggle('active',x===a));}));
$('workspaceInfo').addEventListener('click',()=>openDialog('workspaceDialog'));
$('profileButton').addEventListener('click',()=>openDialog('profileDialog'));
document.querySelector('.fv-user').addEventListener('click',e=>{if($('fvRoot').classList.contains('collapsed')&&e.target===e.currentTarget)openDialog('profileDialog');});
document.querySelectorAll('[data-close-dialog]').forEach(btn=>btn.addEventListener('click',()=>closeDialog($(btn.dataset.closeDialog))));
document.querySelectorAll('dialog.product-dialog').forEach(dialog=>dialog.addEventListener('click',event=>{if(event.target===dialog&&dialog.id!=='confirmDialog')closeDialog(dialog);}));
$('profileHelp').addEventListener('click',()=>{closeDialog($('profileDialog'));showPage('help');});
let resizeTimer;window.addEventListener('resize',()=>{clearTimeout(resizeTimer);resizeTimer=setTimeout(()=>{if(currentUser&&$('review').hidden){renderOverview();renderReports();}},150);});

// Landing, local account registration and sign-in.
document.querySelectorAll('[data-auth]').forEach(button=>button.addEventListener('click',()=>showAuth(button.dataset.auth)));
$('authTabLogin').addEventListener('click',()=>setAuthMode('login'));
$('authTabRegister').addEventListener('click',()=>setAuthMode('register'));
$('switchToRegister').addEventListener('click',()=>setAuthMode('register'));
$('switchToLogin').addEventListener('click',()=>setAuthMode('login'));
$('backToLanding').addEventListener('click',showLanding);
$('heroDemo').addEventListener('click',startDemoSession);
$('footerDemo').addEventListener('click',startDemoSession);
$('authDemo').addEventListener('click',startDemoSession);
$('mobileMenuToggle').addEventListener('click',()=>document.querySelector('.marketing-nav').classList.toggle('mobile-open'));
document.querySelectorAll('[data-toggle-password]').forEach(button=>button.addEventListener('click',()=>{
  const input=$(button.dataset.togglePassword);if(!input)return;
  input.type=input.type==='password'?'text':'password';button.textContent=input.type==='password'?'Göstər':'Gizlət';
}));
$('loginForm').addEventListener('submit',async event=>{
  event.preventDefault();if(authBusy)return;authBusy=true;$('loginSubmit').disabled=true;authMessage();
  try{const response=await api('/auth/login',{email:$('loginEmail').value,password:$('loginPassword').value});const data=await response.json();$('loginForm').reset();enterWorkspace(data.user);}
  catch(error){authMessage(error.message,true);}
  finally{authBusy=false;$('loginSubmit').disabled=false;}
});
$('registerForm').addEventListener('submit',async event=>{
  event.preventDefault();if(authBusy)return;authMessage();
  if($('registerPassword').value!==$('registerPasswordConfirm').value){authMessage('Daxil etdiyin şifrələr eyni deyil.',true);return;}
  authBusy=true;$('registerSubmit').disabled=true;
  try{const response=await api('/auth/register',{name:$('registerName').value,company:$('registerCompany').value,email:$('registerEmail').value,password:$('registerPassword').value});const data=await response.json();$('registerForm').reset();enterWorkspace(data.user);}
  catch(error){authMessage(error.message,true);}
  finally{authBusy=false;$('registerSubmit').disabled=false;}
});
$('logoutButton').addEventListener('click',logout);

// Initial workspace preferences and availability.
try{applyTheme(localStorage.getItem('faktura.theme')||'light');}catch{applyTheme('light');}
try{const savedMode=localStorage.getItem('faktura.mode')||'local';$('mode').value=savedMode;$('defaultMode').value=savedMode;}catch{$('mode').value='local';}
try{$('defaultExport').value=localStorage.getItem('faktura.export')||'xlsx';setCollapsed(localStorage.getItem('faktura.sidebar')==='collapsed');}catch{}
modeNote();renderSteps({});
(()=>{const d=new Date();const days=['Bazar','Bazar ertəsi','Çərşənbə axşamı','Çərşənbə','Cümə axşamı','Cümə','Şənbə'];const months=['yanvar','fevral','mart','aprel','may','iyun','iyul','avqust','sentyabr','oktyabr','noyabr','dekabr'];$('todayLabel').textContent=`${days[d.getDay()]}, ${d.getDate()} ${months[d.getMonth()]} ${d.getFullYear()}`;})();
async function boot(){
  try{const response=await fetch('/auth/session',{cache:'no-store'});const session=await response.json();if(session.authenticated&&session.user)enterWorkspace(session.user);else showLanding();}
  catch{showLanding();authMessage('Lokal serverə qoşulmaq mümkün olmadı. BASLAT.bat faylını yenidən aç.',true);}
}
boot();
