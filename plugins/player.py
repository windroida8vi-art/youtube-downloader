"""Player + playlists: plays the user's downloaded songs/videos inside the site.
- /player/                 the page (player, built-in lists: all / songs / videos, your own playlists)
- /player/stream/<file>    the media itself (supports seeking). Only the logged-in user's own files.
- /player/api/...          playlist management (per user, stored in private/app.db)
"""
import os, threading
import media
from flask import jsonify, request, send_file, abort
from sites import site_of, label as site_label, icon as site_icon

META = {"title": "پلیر", "icon": "🎧", "desc": "پلی‌لیست آهنگ و ویدیوهای دانلودشده؛ پخش داخل همین سایت"}

AUDIO = {"mp3", "m4a", "opus", "ogg", "oga", "wav", "flac", "aac"}
VIDEO = {"mp4", "m4v", "webm", "mov", "mkv"}
MIME = {"mp3": "audio/mpeg", "m4a": "audio/mp4", "opus": "audio/ogg", "ogg": "audio/ogg", "oga": "audio/ogg",
        "wav": "audio/wav", "flac": "audio/flac", "aac": "audio/aac",
        "mp4": "video/mp4", "m4v": "video/mp4", "webm": "video/webm", "mov": "video/quicktime",
        "mkv": "video/x-matroska"}

BODY = """
<div class="panel player" id="pp">
  <div class="stage audio" id="stage">
    <video id="m" playsinline preload="metadata"></video>
    <div class="art"><div class="disc" id="disc">🎧</div></div>
  </div>
  <div class="now"><b id="ttl">یک آهنگ یا ویدیو انتخاب کن</b><small id="meta"></small></div>
  <div class="pc" dir="ltr">
    <div class="seekrow">
      <span id="tc">0:00</span>
      <input type="range" id="seek" min="0" max="1000" step="1" value="0" aria-label="جلو و عقب">
      <span id="td">0:00</span>
    </div>
    <div class="ctl">
      <button id="bShuf" type="button" class="ghost icon tg" title="تصادفی" aria-label="تصادفی" aria-pressed="false">🔀</button>
      <button id="bPrev" type="button" class="ghost icon" title="قبلی" aria-label="قبلی">⏮</button>
      <button id="bPlay" type="button" class="big" title="پخش / توقف" aria-label="پخش یا توقف">▶</button>
      <button id="bNext" type="button" class="ghost icon" title="بعدی" aria-label="بعدی">⏭</button>
      <button id="bRep" type="button" class="ghost icon tg" title="تکرار" aria-label="تکرار" aria-pressed="false">🔁</button>
    </div>
    <div class="ctl2">
      <button id="bMute" type="button" class="ghost icon" title="بی‌صدا" aria-label="بی‌صدا">🔊</button>
      <input type="range" id="vol" min="0" max="1" step="0.01" value="1" aria-label="صدا">
      <button id="bSpd" type="button" class="ghost icon" title="سرعت پخش" aria-label="سرعت پخش">1×</button>
      <button id="bFs" type="button" class="ghost icon" title="تمام‌صفحه" aria-label="تمام‌صفحه" hidden>⛶</button>
    </div>
  </div>
</div>
<div class="panel player">
  <h2>📚 پلی‌لیست‌ها</h2>
  <div class="seg" id="chips" role="group" aria-label="پلی‌لیست"></div>
  <input id="q" type="search" placeholder="🔎 جستجو در این لیست..." aria-label="جستجو" autocomplete="off">
  <div class="row acts" id="acts"></div>
  <div id="list"></div>
</div>
<div id="toast" class="toast" role="status" aria-live="polite"></div>
"""

SCRIPT = r"""
function $(i){return document.getElementById(i)}
const store={get(k,d){try{const v=localStorage.getItem('pl_'+k);return v===null?d:JSON.parse(v)}catch(e){return d}},
             set(k,v){try{localStorage.setItem('pl_'+k,JSON.stringify(v))}catch(e){}}};
const M=$('m'),stage=$('stage');
let files=[],pls=[],sources=[],view=store.get('view','all'),q='',queue=[],qi=-1,cur=null,
    shuf=!!store.get('shuf',false),rep=store.get('rep',0),played=new Set(),hist=[],seeking=false;
if(typeof view!=='string')view='all';
const RATES=[1,1.25,1.5,2,0.75];let ri=Math.max(0,RATES.indexOf(store.get('rate',1)));

async function jpost(url,body){
  const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body||{})});
  try{return await r.json()}catch(e){return {ok:false,error:'پاسخ نامعتبر از سرور'}}
}
function title(n){let t=n.replace(/\.[^.]+$/,'');t=t.replace(/\s*\[[\w-]{6,}\]\s*(\(\d+\))?\s*$/,'');return t.trim()||n}
function fmtT(s){if(!isFinite(s)||s<0)s=0;s=Math.floor(s);const h=Math.floor(s/3600),m=Math.floor(s%3600/60),x=s%60;
  return (h?h+':'+String(m).padStart(2,'0'):m)+':'+String(x).padStart(2,'0')}
function fmtSize(n){const t=n>=1073741824?(n/1073741824).toFixed(2)+' GB':n>=1048576?(n/1048576).toFixed(1)+' MB':Math.max(1,Math.round(n/1024))+' KB';return '\u2066'+t+'\u2069'}
function toast(t){const e=$('toast');e.textContent=t;e.classList.add('on');clearTimeout(toast.t);toast.t=setTimeout(()=>e.classList.remove('on'),2800)}
function left(f){if(!f.expires)return '';const d=Math.ceil((f.expires*1000-Date.now())/864e5);return d>0?'  •  ⏳ '+d+' روز مانده':'  •  ⏳ امروز پاک می‌شود'}
function cov(f){return '/player/cover/'+encodeURIComponent(f.name)+'?v='+f.time}
function dur(f){return f.dur>0?fmtT(f.dur):''}
function plById(id){return pls.find(p=>p.id===id)}
function pct(el,v,max){el.style.setProperty('--p',(max?v/max*100:0)+'%')}

/* ---------- library ---------- */
function viewItems(){
  let a;
  if(view==='audio'||view==='video')a=files.filter(f=>f.kind===view);
  else if(view.indexOf('src:')===0)a=files.filter(f=>f.source===view.slice(4));
  else if(view.indexOf('pl:')===0){
    const p=plById(+view.slice(3)),m=new Map(files.map(f=>[f.name,f]));
    a=p?p.items.map(n=>m.get(n)).filter(Boolean):[];
  }else a=files.slice();
  const s=q.trim().toLowerCase();
  return s?a.filter(f=>title(f.name).toLowerCase().indexOf(s)>=0):a;
}
async function load(){
  let j={};
  try{
    const r=await fetch('api/library',{cache:'no-store'});
    if(r.status===401){location.href='/login';return}
    j=await r.json();
  }catch(e){toast('ارتباط با سرور قطع شد')}
  files=Array.isArray(j.files)?j.files:[];
  if(j.pending>0&&(load.n=(load.n||0)+1)<=30){clearTimeout(load.t);load.t=setTimeout(load,3500)}    // covers/durations are still being prepared
  pls=Array.isArray(j.playlists)?j.playlists:[];sources=Array.isArray(j.sources)?j.sources:[];
  if(view.indexOf('pl:')===0&&!plById(+view.slice(3)))view='all';
  if(view.indexOf('src:')===0&&!sources.some(x=>'src:'+x.key===view))view='all';
  renderChips();renderList();
}
function renderChips(){
  const c=$('chips');c.textContent='';
  const add=(key,label)=>{const b=document.createElement('button');b.type='button';b.textContent=label;
    b.setAttribute('aria-pressed',view===key?'true':'false');
    b.onclick=()=>{view=key;store.set('view',view);renderChips();renderList()};c.appendChild(b)};
  const na=files.filter(f=>f.kind==='audio').length;
  add('all','📚 همه ('+files.length+')');add('audio','🎵 آهنگ‌ها ('+na+')');add('video','🎞 ویدیوها ('+(files.length-na)+')');
  sources.forEach(x=>add('src:'+x.key,x.icon+' '+x.label+' ('+x.count+')'));
  pls.forEach(p=>add('pl:'+p.id,'📂 '+p.name+' ('+p.items.length+')'));
  const n=document.createElement('button');n.type='button';n.textContent='➕ پلی‌لیست جدید';n.onclick=()=>newPl();c.appendChild(n);
}
function btn(label,cls,fn){const b=document.createElement('button');b.type='button';b.className=cls||'ghost';b.textContent=label;b.onclick=fn;return b}
function renderActs(items){
  const a=$('acts');a.textContent='';
  if(items.length){
    a.appendChild(btn('▶ پخش همه','',()=>{shuf=false;syncModes();startQueue(items,0,true)}));
    a.appendChild(btn('🔀 تصادفی','ghost',()=>{shuf=true;syncModes();startQueue(items,Math.floor(Math.random()*items.length),true)}));
  }
  if(view.indexOf('pl:')===0){
    const id=+view.slice(3);
    a.appendChild(btn('✏ تغییر نام','ghost',()=>renamePl(id)));
    a.appendChild(btn('🗑 حذف پلی‌لیست','ghost',()=>delPl(id)));
  }
}
function renderList(){
  const items=viewItems(),L=$('list');L.textContent='';renderActs(items);
  if(!items.length){
    const e=document.createElement('div');e.className='empty';
    if(q.trim())e.textContent='چیزی پیدا نشد';
    else if(view.indexOf('src:')===0)e.textContent='هنوز چیزی از این سایت دانلود نکرده‌ای';
    else if(view.indexOf('pl:')===0)e.textContent='این پلی‌لیست خالی است؛ روی ➕ کنار هر آهنگ بزن';
    else{e.appendChild(document.createTextNode('هنوز چیزی نیست. '));const a=document.createElement('a');a.href='/youtube/';a.textContent='برو دانلود کن';e.appendChild(a)}
    L.appendChild(e);return;
  }
  const custom=view.indexOf('pl:')===0;
  items.forEach((f,i)=>{
    const r=document.createElement('div');r.className='trk'+(cur&&cur.name===f.name?' on':'');r.dataset.name=f.name;
    let ic;
    if(f.cover){ic=document.createElement('img');ic.className='th';ic.src=cov(f);ic.alt='';ic.loading='lazy';ic.onerror=()=>{ic.replaceWith(Object.assign(document.createElement('span'),{className:'fi',textContent:f.kind==='audio'?'🎵':'🎞'}))}}
    else{ic=document.createElement('span');ic.className='fi';ic.textContent=f.kind==='audio'?'🎵':'🎞'}
    const m=document.createElement('div');m.className='tmain';m.tabIndex=0;m.setAttribute('role','button');
    const t=document.createElement('b');t.textContent=title(f.name);
    const s=document.createElement('small');s.textContent=(dur(f)?'\u2066'+dur(f)+'\u2069  •  ':'')+fmtSize(f.size)+left(f);
    m.appendChild(t);m.appendChild(s);
    const go=()=>startQueue(items,i,true);
    m.onclick=go;m.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();go()}};
    r.appendChild(ic);r.appendChild(m);
    const add=btn('➕','ghost icon',()=>sheet(f));add.title='افزودن به پلی‌لیست';add.setAttribute('aria-label','افزودن به پلی‌لیست');r.appendChild(add);
    if(custom){const id=+view.slice(3);
      const rm=btn('✖','ghost icon',async()=>{await jpost('api/pl/'+id+'/remove',{name:f.name});await load()});
      rm.title='حذف از این پلی‌لیست';rm.setAttribute('aria-label','حذف از این پلی‌لیست');r.appendChild(rm)}
    L.appendChild(r);
  });
}
function markPlaying(){document.querySelectorAll('#list .trk').forEach(r=>r.classList.toggle('on',!!cur&&r.dataset.name===cur.name))}

/* ---------- playlists ---------- */
async function newPl(file){
  const n=prompt('نام پلی‌لیست جدید:');if(!n||!n.trim())return;
  const j=await jpost('api/pl/create',{name:n.trim()});
  if(!j.ok){toast(j.error||'خطا');return}
  if(file)await jpost('api/pl/'+j.id+'/add',{name:file.name});
  else{view='pl:'+j.id;store.set('view',view)}
  await load();
}
async function renamePl(id){
  const p=plById(id);if(!p)return;const n=prompt('نام جدید:',p.name);if(!n||!n.trim())return;
  const j=await jpost('api/pl/'+id+'/rename',{name:n.trim()});if(!j.ok)toast(j.error||'خطا');await load();
}
async function delPl(id){
  const p=plById(id);if(!p||!confirm('پلی‌لیست «'+p.name+'» پاک شود؟ (خود فایل‌ها پاک نمی‌شوند)'))return;
  await jpost('api/pl/'+id+'/delete');view='all';store.set('view',view);await load();
}
function sheet(f){
  const bg=document.createElement('div');bg.className='sheetbg';
  const box=document.createElement('div');box.className='panel sheet';
  const close=()=>{bg.remove();document.removeEventListener('keydown',esc)};
  const esc=e=>{if(e.key==='Escape')close()};
  document.addEventListener('keydown',esc);
  bg.onclick=e=>{if(e.target===bg)close()};
  function draw(){
    box.textContent='';
    const h=document.createElement('h2');h.textContent='➕ '+title(f.name);box.appendChild(h);
    pls.forEach(p=>{
      const has=p.items.indexOf(f.name)>=0;
      const b=btn((has?'✅ ':'⬜ ')+p.name,has?'':'ghost',async()=>{
        const j=await jpost('api/pl/'+p.id+(has?'/remove':'/add'),{name:f.name});
        if(!j.ok)toast(j.error||'خطا');await load();draw()});
      box.appendChild(b);
    });
    if(!pls.length){const e=document.createElement('div');e.className='empty';e.textContent='هنوز پلی‌لیستی نساختی';box.appendChild(e)}
    box.appendChild(btn('➕ پلی‌لیست جدید و افزودن','ghost',async()=>{await newPl(f);draw()}));
    box.appendChild(btn('بستن','ghost',close));
  }
  draw();bg.appendChild(box);document.body.appendChild(bg);
}

/* ---------- playback ---------- */
/* resume position: remembered per file in this browser */
let resumeAt=0,lastSave=0;
function resMap(){const m=store.get('pos',{});return m&&typeof m==='object'?m:{}}
function getRes(f){const v=+resMap()[f.name];return v>5&&(!f.dur||v<f.dur-10)?v:0}
function putRes(name,t){
  const m=resMap();if(t>5)m[name]=Math.floor(t);else delete m[name];
  const k=Object.keys(m);if(k.length>300)delete m[k[0]];store.set('pos',m);
}
function saveRes(){if(cur&&isFinite(M.duration)&&M.duration>40&&M.currentTime>5&&M.currentTime<M.duration-10)putRes(cur.name,M.currentTime)}
window.addEventListener('pagehide',saveRes);
function startQueue(items,i,auto){queue=items.slice();played=new Set();hist=[];qi=-1;play(i,auto)}
function play(i,auto){
  if(i<0||i>=queue.length)return;
  if(qi>=0&&qi!==i)hist.push(qi);
  qi=i;cur=queue[i];played.add(i);
  const au=cur.kind==='audio';
  stage.classList.toggle('audio',au);$('bFs').hidden=au;if(au&&$('pp').classList.contains('fs'))setFs(false);
  saveRes();
  M.src='/player/stream/'+encodeURIComponent(cur.name);
  M.poster=(!au&&cur.cover)?cov(cur):'';
  const dc=$('disc');if(au&&cur.cover){dc.style.backgroundImage='url("'+cov(cur)+'")';dc.classList.add('pic');dc.textContent=''}else{dc.style.backgroundImage='';dc.classList.remove('pic');dc.textContent='🎧'}
  $('ttl').textContent=title(cur.name);
  $('meta').textContent=(au?'🎵 آهنگ':'🎞 ویدیو')+'  •  '+(dur(cur)?'\u2066'+dur(cur)+'\u2069  •  ':'')+fmtSize(cur.size)+'  •  '+(i+1)+' از '+queue.length+' ';
  resumeAt=getRes(cur);
  setSeek(0);$('tc').textContent='0:00';$('td').textContent='0:00';
  if(auto)M.play().catch(()=>toast('برای شروع پخش روی ▶ بزن'));
  markPlaying();store.set('last',cur.name);mediaMeta();
  const row=document.querySelector('#list .trk.on');if(row&&auto&&row.scrollIntoView)row.scrollIntoView({block:'nearest',behavior:'smooth'});
}
function pickShuffle(manual){
  let c=[...queue.keys()].filter(i=>!played.has(i));
  if(!c.length){
    if(rep===1||manual){played=new Set([qi]);c=[...queue.keys()].filter(i=>i!==qi);if(!c.length)c=[qi]}
    else return -1;
  }
  return c[Math.floor(Math.random()*c.length)];
}
function nextIdx(manual){
  if(!queue.length)return -1;
  if(rep===2&&!manual)return qi;
  if(shuf)return pickShuffle(manual);
  let n=qi+1;
  if(n>=queue.length){if(rep===1||manual)n=0;else return -1}
  return n;
}
function next(manual){const n=nextIdx(manual);if(n>=0)play(n,true)}
function prev(){
  if(!queue.length)return;
  if(M.currentTime>3){M.currentTime=0;return}
  if(shuf&&hist.length){const n=hist.pop();qi=-1;play(n,true);return}
  play(qi>0?qi-1:queue.length-1,true);
}
function toggle(){
  if(!cur){const it=viewItems();if(it.length)startQueue(it,0,true);return}
  if(M.paused)M.play().catch(()=>{});else M.pause();
}
function sync(){
  $('bPlay').textContent=M.paused?'▶':'⏸';stage.classList.toggle('playing',!M.paused);
  if('mediaSession' in navigator){try{navigator.mediaSession.playbackState=M.paused?'paused':'playing'}catch(e){}}
}
function setSeek(v){const s=$('seek');s.value=v;pct(s,v,1000)}
function tick(){
  if(seeking)return;const d=M.duration,t=M.currentTime;
  $('tc').textContent=fmtT(t);$('td').textContent=isFinite(d)?fmtT(d):'0:00';
  setSeek(isFinite(d)&&d>0?t/d*1000:0);
}
function syncModes(){
  $('bShuf').setAttribute('aria-pressed',shuf?'true':'false');
  $('bRep').setAttribute('aria-pressed',rep?'true':'false');$('bRep').textContent=rep===2?'🔂':'🔁';
  store.set('shuf',shuf);store.set('rep',rep);
}
function mediaMeta(){
  if(!('mediaSession' in navigator)||!cur)return;
  try{navigator.mediaSession.metadata=new MediaMetadata({title:title(cur.name),artist:'پلیر خانه',
    artwork:cur.cover?[{src:cov(cur),sizes:'480x270',type:'image/jpeg'}]:[]})}catch(e){}
}
M.addEventListener('play',sync);M.addEventListener('pause',sync);
M.addEventListener('timeupdate',()=>{tick();const n=Date.now();if(n-lastSave>5000){lastSave=n;saveRes()}});
M.addEventListener('loadedmetadata',()=>{if(resumeAt>0&&isFinite(M.duration)&&resumeAt<M.duration-10){M.currentTime=resumeAt;toast('ادامه از '+fmtT(resumeAt));}resumeAt=0});
M.addEventListener('ended',()=>{if(cur)putRes(cur.name,0)});
M.addEventListener('loadedmetadata',tick);M.addEventListener('durationchange',tick);
M.addEventListener('ended',()=>{const n=nextIdx(false);if(n>=0)play(n,true);else sync()});
M.addEventListener('error',()=>{
  if(!M.getAttribute('src')||!cur)return;
  toast('این فایل در مرورگر پخش نمی‌شود: '+title(cur.name));
  if(queue.length>1)setTimeout(()=>{if(M.error)next(false)},1500);
});
$('bPlay').onclick=toggle;$('bNext').onclick=()=>next(true);$('bPrev').onclick=prev;
$('bShuf').onclick=()=>{shuf=!shuf;played=new Set(qi>=0?[qi]:[]);syncModes()};
$('bRep').onclick=()=>{rep=(rep+1)%3;syncModes()};
$('seek').addEventListener('input',e=>{seeking=true;const v=+e.target.value;pct(e.target,v,1000);if(isFinite(M.duration))$('tc').textContent=fmtT(v/1000*M.duration)});
$('seek').addEventListener('change',e=>{if(isFinite(M.duration))M.currentTime=+e.target.value/1000*M.duration;seeking=false});
const vol=$('vol');
function volUi(){$('bMute').textContent=(M.muted||M.volume===0)?'🔇':'🔊';pct(vol,M.muted?0:M.volume,1)}
try{M.volume=+store.get('vol',1)}catch(e){}
vol.value=M.volume;volUi();
vol.addEventListener('input',()=>{M.muted=false;M.volume=+vol.value;store.set('vol',M.volume);volUi()});
$('bMute').onclick=()=>{M.muted=!M.muted;volUi()};
function rate(){const r=RATES[ri];M.defaultPlaybackRate=r;M.playbackRate=r;$('bSpd').textContent=r+'×';store.set('rate',r)}
$('bSpd').onclick=()=>{ri=(ri+1)%RATES.length;rate()};rate();
function setFs(on){$('pp').classList.toggle('fs',on);document.body.classList.toggle('lockfs',on);$('bFs').textContent=on?'✕':'⛶'}
$('bFs').onclick=()=>{
  const el=$('pp');
  if(document.fullscreenElement||document.webkitFullscreenElement){(document.exitFullscreen||document.webkitExitFullscreen).call(document);return}
  if(el.classList.contains('fs')){setFs(false);return}
  const f=el.requestFullscreen||el.webkitRequestFullscreen;
  /* real fullscreen when the browser allows it (not on iPhone); otherwise a full-window mode that works everywhere */
  if(f){try{const r=f.call(el);if(r&&r.catch)r.catch(()=>setFs(true))}catch(e){setFs(true)}}
  else setFs(true);
};
M.addEventListener('dblclick',()=>{if(!$('bFs').hidden)$('bFs').click()});
M.addEventListener('click',toggle);
$('q').addEventListener('input',e=>{q=e.target.value;renderList()});
if('mediaSession' in navigator){
  const h=(a,f)=>{try{navigator.mediaSession.setActionHandler(a,f)}catch(e){}};
  h('play',()=>M.play().catch(()=>{}));h('pause',()=>M.pause());h('previoustrack',prev);h('nexttrack',()=>next(true));
  h('seekto',d=>{if(d.seekTime!=null)M.currentTime=d.seekTime});
}
document.addEventListener('keydown',e=>{
  if(e.key==='Escape'&&$('pp').classList.contains('fs')){setFs(false);return}
  const t=e.target,tg=t&&t.tagName;
  if(e.ctrlKey||e.metaKey||e.altKey||tg==='TEXTAREA'||tg==='SELECT'||(tg==='INPUT'&&t.type!=='range'))return;
  const onBtn=tg==='BUTTON'||(t.classList&&t.classList.contains('tmain'));
  if(e.key===' '&&!onBtn){e.preventDefault();toggle()}
  else if(e.key==='ArrowRight'&&tg!=='INPUT'){M.currentTime=Math.min(M.duration||1e9,M.currentTime+5)}
  else if(e.key==='ArrowLeft'&&tg!=='INPUT'){M.currentTime=Math.max(0,M.currentTime-5)}
  else if(e.key==='n'||e.key==='N')next(true);
  else if(e.key==='p'||e.key==='P')prev();
  else if(e.key==='m'||e.key==='M'){M.muted=!M.muted;volUi()}
  else if((e.key==='f'||e.key==='F')&&!$('bFs').hidden)$('bFs').click();
});
syncModes();sync();

(async function(){
  await load();
  const f0=new URLSearchParams(location.search).get('f');
  if(f0){
    const i=files.findIndex(x=>x.name===f0);
    if(i>=0){view='all';renderChips();renderList();const items=viewItems();startQueue(items,items.findIndex(x=>x.name===f0),true);return}
    toast('این فایل دیگر وجود ندارد');
  }
  const last=store.get('last',null);
  if(last){const items=viewItems(),i=items.findIndex(x=>x.name===last);if(i>=0)startQueue(items,i,false)}
})();
"""


def register(ctx):
    bp = ctx.blueprint()
    store = ctx.store

    def ext(n):
        return os.path.splitext(n)[1].lower().lstrip(".")

    def body():
        return request.get_json(force=True, silent=True) or {}

    @bp.route("/")
    def page():
        return ctx.render(META["title"], BODY, SCRIPT, sub="آهنگ و ویدیوهای دانلودشده‌ات؛ پلی‌لیست بساز و همین‌جا پخش کن")

    busy, busy_lock = set(), threading.Lock()

    def backfill(u):
        """Prepare durations and cover pictures of files that have none yet (one worker per user, in the background)."""
        with busy_lock:
            if u in busy:
                return
            busy.add(u)

        def work():
            try:
                d = store.user_dir(u)
                done = store.meta_of(u)
                for p in sorted(d.iterdir(), key=lambda x: -x.stat().st_mtime):
                    if not p.is_file() or p.name.startswith(".") or ext(p.name) not in AUDIO | VIDEO:
                        continue
                    stt = p.stat()
                    row = done.get(p.name)
                    if row and row[0] == stt.st_size and row[1] == int(stt.st_mtime):
                        continue
                    dur = media.duration(p)
                    cp = store.cover_path(u, p.name)
                    no = cp.with_name(cp.name + ".none")
                    if not cp.exists() and not no.exists():
                        if not media.make_cover(p, cp, dur):
                            no.touch()
                    store.set_duration(u, p.name, stt.st_size, stt.st_mtime, dur)
            except Exception:
                pass
            finally:
                with busy_lock:
                    busy.discard(u)
        threading.Thread(target=work, daemon=True).start()

    @bp.route("/cover/<name>")
    def cover(name):
        name = os.path.basename(name)
        if not store.safe_file(ctx.user(), name):
            abort(404)
        cp = store.cover_path(ctx.user(), name)
        if not cp.is_file():
            abort(404)
        return send_file(cp, mimetype="image/jpeg", conditional=True, max_age=0)

    @bp.route("/api/library")
    def library():
        u = ctx.user()
        store.prune_meta(u)
        meta = store.meta_of(u)
        pending = 0
        rows = store._run("SELECT filename, quality, url FROM downloads WHERE username=?", (u,))
        quality = {r["filename"]: r["quality"] for r in rows}
        source = {r["filename"]: site_of(r["url"]) for r in rows}
        files = []
        for f in store.list_files_info(u, 5000):
            e = ext(f["name"])
            if e in AUDIO or (e in VIDEO and quality.get(f["name"]) == "audio"):
                f["kind"] = "audio"
            elif e in VIDEO:
                f["kind"] = "video"
            else:
                continue
            f["source"] = source.get(f["name"], "other")
            m = meta.get(f["name"])
            if m and m[0] == f["size"] and m[1] == f["time"]:
                f["dur"] = m[2] if m[2] and m[2] > 0 else None
            else:
                f["dur"], pending = None, pending + 1
            f["cover"] = store.cover_path(u, f["name"]).is_file()
            files.append(f)
        if pending:
            backfill(u)
        counts = {}
        for f in files:
            counts[f["source"]] = counts.get(f["source"], 0) + 1
        counts.setdefault("instagram", 0)                    # the Instagram category is always there
        sources = [{"key": k, "label": site_label(k), "icon": site_icon(k), "count": c}
                   for k, c in sorted(counts.items(), key=lambda kv: (kv[0] != "instagram", -kv[1]))]
        names = {f["name"] for f in files}
        pls = [{**p, "items": [i for i in p["items"] if i in names]} for p in store.playlists_of(u)]
        return jsonify(files=files, playlists=pls, sources=sources, pending=pending)

    @bp.route("/stream/<name>")
    def stream(name):
        name = os.path.basename(name)
        mt = MIME.get(ext(name))
        p = store.safe_file(ctx.user(), name)
        if not mt or not p:
            abort(404)
        # conditional=True -> HTTP Range support, so seeking works
        return send_file(p, mimetype=mt, conditional=True, max_age=0)

    @bp.route("/api/pl/create", methods=["POST"])
    def pl_create():
        pid = store.playlist_create(ctx.user(), body().get("name"))
        if not pid:
            return jsonify(ok=False, error="نام نامعتبر است یا تعداد پلی‌لیست‌ها زیاد است"), 400
        return jsonify(ok=True, id=pid)

    @bp.route("/api/pl/<int:pid>/rename", methods=["POST"])
    def pl_rename(pid):
        ok = store.playlist_rename(ctx.user(), pid, body().get("name"))
        return jsonify(ok=ok, **({} if ok else {"error": "نام نامعتبر است"})), (200 if ok else 400)

    @bp.route("/api/pl/<int:pid>/delete", methods=["POST"])
    def pl_delete(pid):
        ok = store.playlist_delete(ctx.user(), pid)
        return jsonify(ok=ok), (200 if ok else 404)

    @bp.route("/api/pl/<int:pid>/add", methods=["POST"])
    def pl_add(pid):
        fn = os.path.basename(str(body().get("name", "")))
        ok = store.playlist_add(ctx.user(), pid, fn)
        return jsonify(ok=ok, **({} if ok else {"error": "فایل یا پلی‌لیست پیدا نشد"})), (200 if ok else 404)

    @bp.route("/api/pl/<int:pid>/remove", methods=["POST"])
    def pl_remove(pid):
        fn = os.path.basename(str(body().get("name", "")))
        ok = store.playlist_remove(ctx.user(), pid, fn)
        return jsonify(ok=ok), (200 if ok else 404)
