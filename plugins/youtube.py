import os, re, sys, time, shutil, tempfile, zipfile, subprocess, uuid, socket, ipaddress, threading
from pathlib import Path
from urllib.parse import urlparse
from flask import jsonify, request, send_file, abort
import importlib.util
import yt_dlp
from sites import site_of, label as site_label, SITES

META = {"title": "دانلودر", "icon": "▶️", "desc": "ویدیو یا صدا از یوتوب، اینستاگرام، تیک‌تاک و چند سایت دیگر با لینک"}

QUALITY_BUTTONS = [("best", "⭐ بهترین"), ("2160", "4K (2160p)"), ("1440", "1440p"), ("1080", "1080p"),
                   ("720", "720p"), ("480", "480p"), ("360", "360p"), ("240", "240p"), ("144", "144p"),
                   ("audio", "🎵 فقط صدا (MP3)")]

BODY = """
<div class="panel">
  <a class="cardlink" href="/player/">🎧 پلیر و پلی‌لیست (پخش آهنگ و ویدیوهای دانلودشده)</a>
  <label for="url">🔗 لینک‌ها (یکی یا چندتا؛ هر لینک در یک خط)</label>
  <div class="row">
    <textarea id="url" dir="ltr" rows="2" placeholder="لینک یوتوب، اینستاگرام، تیک‌تاک و ..."  aria-label="لینک ویدیو" autocomplete="off" spellcheck="false"></textarea>
    <div class="col">
      <button id="paste" class="ghost icon" type="button" title="چسباندن" aria-label="چسباندن" hidden>📋</button>
      <button id="clr" class="ghost icon" type="button" title="پاک کردن متن" aria-label="پاک کردن متن" hidden>✖</button>
    </div>
  </div>
  __SITES__
  <label class="chk"><input type="checkbox" id="pl"><span>📃 دانلود کل پلی‌لیست (حداکثر __CAP__ ویدیو)</span></label>
  <div id="plopt" hidden>
    <input id="plr" dir="ltr" inputmode="text" placeholder="محدوده (اختیاری): مثلاً 1-10 یا 3,5,8-12" aria-label="محدوده‌ی ویدیوها" maxlength="60" autocomplete="off">
  </div>
  <div class="note" id="plnote" hidden></div>
  <label>کیفیت</label>
  <div class="seg" id="seg" role="group" aria-label="کیفیت">%s</div>
  <button id="go" type="button">⬇ دانلود</button>
  <div class="box" id="st" role="status" aria-live="polite">آماده</div>
</div>
<div class="panel" id="jobspanel" hidden>
  <div class="row between"><h2>⏬ دانلودها</h2><button id="cancelall" class="ghost" type="button" hidden>⛔ لغو همه</button></div>
  <div id="jobs"></div>
</div>
<div class="panel">
  <h2>📁 فایل‌های قبلی</h2>__NOTE__<div id="files"></div>
</div>
""" % "".join('<button type="button" data-q="%s" aria-pressed="%s">%s</button>'
              % (k, "true" if k == "best" else "false", t) for k, t in QUALITY_BUTTONS)

ADMIN_UPDATE = """
<div class="panel">
  <h2>🛠 ابزار مدیر</h2>
  <button class="ghost" id="upd" type="button">🔄 آپدیت موتور دانلود (اگر دانلود خراب شد)</button>
  <div class="box small" id="info"></div>
</div>
"""
ADMIN_INFO_ONLY = """
<div class="panel">
  <h2>🛠 ابزار مدیر</h2>
  <div class="box small" id="info"></div>
</div>
"""

QUALITIES = {k for k, _ in QUALITY_BUTTONS}

SCRIPT = r"""
function $(i){return document.getElementById(i)}
const st=$('st'),gb=$('go'),jobsEl=$('jobs');let Q='best';
function esc(s){return String(s).replace(/[&<>"']/g,m=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));}
function setSt(t,c){st.className='box '+(c||'');st.textContent=t;}
function fmtSize(n){if(n>=1073741824)return (n/1073741824).toFixed(2)+' GB';if(n>=1048576)return (n/1048576).toFixed(1)+' MB';return Math.max(1,Math.round(n/1024))+' KB';}
function left(f){if(!f.expires)return '';const d=Math.ceil((f.expires*1000-Date.now())/864e5);return '  •  ⏳ '+(d>0?d+' روز مانده':'امروز پاک می‌شود');}
function ltr(s){return '⁦'+s+'⁩'}
function fmtEta(n){n=Math.max(0,Math.round(n));const h=Math.floor(n/3600),m=Math.floor(n%3600/60),x=n%60,p=v=>String(v).padStart(2,'0');return (h?h+':'+p(m):p(m))+':'+p(x)}
function stats(j){
  const p=[];
  if(j.total)p.push(ltr(fmtSize(j.got||0)+' / '+fmtSize(j.total)));else if(j.got)p.push(ltr(fmtSize(j.got)));
  if(j.speed)p.push('⚡ '+ltr(fmtSize(j.speed)+'/s'));
  if(j.eta!=null&&j.eta>=0&&j.speed)p.push('⏱ '+ltr(fmtEta(j.eta)));
  return p.length?'\n'+p.join('  •  '):'';
}
function fmtTime(t){try{return new Date(t*1000).toLocaleString('fa-IR',{dateStyle:'short',timeStyle:'short'})}catch(e){return ''}}
function shortUrl(u){try{const x=new URL(u);let t=x.hostname.replace(/^www\./,'')+x.pathname+(x.search.length>1?x.search:'');return t.length>60?t.slice(0,58)+'…':t}catch(e){return String(u).slice(0,60)}}
function isAudio(n){return /\.(mp3|m4a|opus|ogg|wav|flac|aac)$/i.test(n)}
function urlsIn(t){return Array.from(new Set((String(t).match(/https?:\/\/[^\s<>"'‌]+/gi)||[]).map(x=>x.replace(/[)\].,;،]+$/,''))))}
async function jpost(url,body){
  const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body||{})});
  try{return await r.json()}catch(e){return {error:'پاسخ نامعتبر از سرور'}}
}
document.querySelectorAll('#seg button').forEach(x=>x.addEventListener('click',()=>{
  Q=x.dataset.q;document.querySelectorAll('#seg button').forEach(y=>y.setAttribute('aria-pressed',y===x?'true':'false'));}));
const ta=$('url');
function autosize(){ta.style.height='auto';ta.style.height=Math.min(ta.scrollHeight+2,180)+'px'}
function syncClr(){$('clr').hidden=!ta.value;autosize();plHint()}
function plHint(){
  const us=urlsIn(ta.value),n=$('plnote');
  const isList=us.some(u=>/youtube\.com\/playlist/i.test(u)),hasList=us.some(u=>/youtube\.com\/.*[?&]list=/i.test(u));
  if(isList)$('pl').checked=true;
  plOpt();
  if(hasList&&!isList&&!$('pl').checked){n.hidden=false;n.textContent='این لینک به یک پلی‌لیست هم وصل است. بدون تیک «کل پلی‌لیست» فقط همان یک ویدیو دانلود می‌شود.';}
  else if(us.length>1){n.hidden=false;n.textContent=us.length+' لینک: یکی‌یکی و به ترتیب دانلود می‌شوند.';}
  else n.hidden=true;
}
function plOpt(){$('plopt').hidden=!$('pl').checked}
$('pl').addEventListener('change',()=>{plOpt();plHint()});
if(navigator.clipboard&&navigator.clipboard.readText){const pb=$('paste');pb.hidden=false;
  pb.addEventListener('click',async()=>{try{const t=(await navigator.clipboard.readText()).trim();ta.value=ta.value?ta.value.replace(/\s+$/,'')+'\n'+t:t}catch(e){}syncClr();});}
ta.addEventListener('input',syncClr);
$('clr').addEventListener('click',()=>{ta.value='';syncClr();ta.focus();});
ta.addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey&&urlsIn(ta.value).length<=1&&!/\n.*\S/.test(ta.value.trim())){e.preventDefault();go()}});
gb.addEventListener('click',go);

const cards={};
function refreshPanel(){
  const all=jobsEl.children.length;$('jobspanel').hidden=!all;
  $('cancelall').hidden=!Array.from(jobsEl.querySelectorAll('.jobcard')).some(c=>c.dataset.run==='1'&&c.querySelectorAll('.jx').length);
}
function mk(tag,cls,txt){const e=document.createElement(tag);if(cls)e.className=cls;if(txt!=null)e.textContent=txt;return e}
function addJob(id,url){
  if(cards[id])return cards[id];
  const c=mk('div','jobcard');c.dataset.id=id;c.dataset.run='1';
  const h=mk('div','jh');const t=mk('span','jt',shortUrl(url||''));t.dir='ltr';
  const x=mk('button','ghost icon jx','⛔');x.type='button';x.title='لغو این دانلود';x.setAttribute('aria-label','لغو این دانلود');
  x.onclick=async()=>{x.disabled=true;await jpost('cancel/'+id);};
  h.appendChild(t);h.appendChild(x);
  const bar=mk('div','bar');bar.appendChild(mk('div'));
  const m=mk('div','box small msg','در صف...');m.style.direction='rtl';m.style.textAlign='right';
  const r=mk('div','res');
  c.appendChild(h);c.appendChild(bar);c.appendChild(m);c.appendChild(r);
  jobsEl.insertBefore(c,jobsEl.firstChild);cards[id]=c;refreshPanel();
  pollJob(id,j=>update(c,id,j));
  return c;
}
function update(c,id,j){
  const bar=c.querySelector('.bar div'),m=c.querySelector('.msg'),x=c.querySelector('.jx');
  if(j.src&&!c.dataset.named){c.querySelector('.jt').textContent=shortUrl(j.src);c.dataset.named='1';}
  if(j.status=='running'){
    c.dataset.run='1';
    if(j.queued){bar.style.width='0';m.className='box small msg';m.textContent='⏳ '+(j.message||'در صف');}
    else{bar.style.width=(j.percent||0)+'%';m.className='box small msg run';m.textContent=(j.message||'')+' '+(j.percent||0)+'%'+stats(j);}
    refreshPanel();return;
  }
  c.dataset.run='0';if(x)x.remove();
  if(j.status=='done'){bar.style.width='100%';m.className='box small msg ok';m.textContent='✅ '+(j.message||'تمام شد')+((j.failed&&j.failed.length)?'\n⚠ ناموفق:\n'+j.failed.join('\n'):'');showResult(c,id,j);loadFiles();}
  else if(j.cancelled){bar.style.width='0';m.className='box small msg';m.textContent=j.error||'⛔ لغو شد';}
  else{bar.style.width='0';m.className='box small msg bad';m.textContent='❌ '+(j.error||'');}
  if(j.status!='done'){const cl=mk('button','ghost','بستن');cl.type='button';cl.onclick=()=>{c.remove();delete cards[id];refreshPanel();};c.querySelector('.res').appendChild(cl);}
  refreshPanel();
}
function showResult(c,id,j){
  const res=c.querySelector('.res');res.textContent='';
  const names=(j.result&&j.result.names)||(j.result&&j.result.name?[j.result.name]:[]);
  if(!names.length)return;
  if(names.length==1){
    const nm=names[0],au=isAudio(nm);
    const n=mk('div','',nm);n.style.cssText='font-size:14px;color:var(--mut);margin:4px 0;word-break:break-all';res.appendChild(n);
    const pl=mk(au?'audio':'video','inplayer');pl.controls=true;pl.preload='metadata';
    if(!au)pl.setAttribute('playsinline','');
    pl.src='/player/stream/'+encodeURIComponent(nm);res.appendChild(pl);
    const op=mk('a','dl','🎧 باز کردن در پلیر (پلی‌لیست)');op.href='/player/?f='+encodeURIComponent(nm);res.appendChild(op);
    const a=mk('a','dl','⬇ ذخیره روی همین دستگاه');a.href='file/'+id;res.appendChild(a);
  }else{
    names.forEach(nm=>{
      const r=mk('div','frow');r.appendChild(mk('span','fi',isAudio(nm)?'🎵':'🎞'));
      const a=mk('a','file',nm);a.href='/player/?f='+encodeURIComponent(nm);r.appendChild(a);res.appendChild(r);});
    const op=mk('a','dl','🎧 باز کردن در پلیر');op.href='/player/?f='+encodeURIComponent(names[0]);res.appendChild(op);
    const zp=mk('a','dl','📦 دانلود همه‌ی ویدیوها (ZIP)');zp.href='zip/'+id;res.appendChild(zp);
  }
  const ask=mk('div','ask');ask.appendChild(mk('b','','با '+(names.length>1?'این فایل‌ها':'این فایل')+' چه کنم؟'));
  const row=mk('div','row');
  const k=mk('button','','💾 ذخیره در تاریخچه');k.type='button';k.onclick=()=>decide(c,id,true);
  const d=mk('button','ghost','🗑 پاک کن');d.type='button';d.onclick=()=>decide(c,id,false);
  row.appendChild(k);row.appendChild(d);ask.appendChild(row);res.appendChild(ask);
}
async function go(){
  const us=urlsIn(ta.value);
  if(!us.length){setSt(ta.value.trim()?'لینک معتبر پیدا نشد (باید با http یا https شروع شود)':'لینک را وارد کنید','bad');return}
  setSt('شروع...','run');gb.disabled=true;
  const j=await jpost('start',{urls:us,q:Q,playlist:$('pl').checked,range:$('pl').checked?$('plr').value.trim():''});
  gb.disabled=false;
  if(!j.jobs){setSt('❌ '+(j.error||''),'bad');return}
  setSt(j.jobs.length>1?('✅ '+j.jobs.length+' لینک به صف اضافه شد'):'✅ به صف اضافه شد — پایین صفحه پیشرفت را ببین','ok');
  ta.value='';syncClr();
  j.jobs.forEach(x=>addJob(x.id,x.url));
}
$('cancelall').addEventListener('click',async()=>{await jpost('cancelall');});
async function decide(c,id,keep){
  if(!keep&&!confirm('فایل پاک شود؟ اگر روی دستگاه ذخیره نکرده‌ای از بین می‌رود.'))return;
  const j=await jpost('decide/'+id,{keep:keep});const a=c.querySelector('.ask');
  if(j.ok&&!keep){c.querySelectorAll('.inplayer').forEach(p=>{p.pause();p.removeAttribute('src');p.load();p.remove();});}
  if(a)a.textContent=j.ok?(keep?'💾 در تاریخچه ذخیره شد':'🗑 پاک شد'):'❌ '+(j.error||'');
  loadFiles();
}
async function loadFiles(){
  let j=[];try{j=await (await fetch('files')).json()}catch(e){}
  const d=$('files');d.textContent='';
  if(!Array.isArray(j)||!j.length){const e=document.createElement('div');e.className='empty';e.textContent='هنوز فایلی نیست';d.appendChild(e);return}
  j.forEach(f=>{
    const r=document.createElement('div');r.className='frow';
    const ic=document.createElement('span');ic.className='fi';ic.textContent=/\.(mp3|m4a|opus|ogg|wav|flac)$/i.test(f.name)?'🎵':'🎞';
    const a=document.createElement('a');a.className='file';a.href='get/'+encodeURIComponent(f.name);a.appendChild(document.createTextNode(f.name));
    const sm=document.createElement('small');sm.textContent=fmtSize(f.size)+'  •  '+fmtTime(f.time)+left(f);a.appendChild(sm);
    const pa=document.createElement('a');pa.className='chip';pa.href='/player/?f='+encodeURIComponent(f.name);pa.textContent='▶';pa.title='پخش';pa.setAttribute('aria-label','پخش '+f.name);
    const x=document.createElement('button');x.type='button';x.className='ghost icon';x.textContent='🗑';x.title='پاک کردن';x.setAttribute('aria-label','پاک کردن '+f.name);
    x.onclick=()=>delFile(f.name);
    r.appendChild(ic);r.appendChild(a);r.appendChild(pa);r.appendChild(x);d.appendChild(r);
  });
  const c=document.createElement('button');c.type='button';c.className='ghost';c.textContent='🗑 پاک کردن کل تاریخچه';c.onclick=clearAll;d.appendChild(c);
}
async function delFile(n){
  if(!confirm('این فایل پاک شود؟ '+n))return;
  await jpost('delete',{name:n});loadFiles();
}
async function clearAll(){
  if(!confirm('همه فایل‌ها و تاریخچه پاک شود؟'))return;
  await jpost('clear');loadFiles();
}
if($('upd'))$('upd').addEventListener('click',async()=>{
  setSt('در حال آپدیت...','run');const j=await jpost('update');
  if(!j.id){setSt('❌ '+(j.error||''),'bad');return}
  pollJob(j.id,x=>{if(x.status=='running')setSt((x.message||'')+' '+(x.percent||0)+'%','run');else if(x.status=='done')setSt('✅ '+(x.message||''),'ok');else setSt('❌ '+(x.error||''),'bad');});
});
if($('info'))fetch('info').then(r=>r.json()).then(j=>{$('info').textContent=
  'yt-dlp: '+j.ytdlp+'\nffmpeg: '+(j.ffmpeg?'هست':'نیست')+'\nجاوااسکریپت: '+(j.js?'هست':'نیست')+'\nتیک‌تاک (curl_cffi): '+(j.curl?'هست':'نیست — pip install "yt-dlp[default,curl-cffi]"')+'\nایزوله (Docker): '+(j.docker?'بله':'نه')+'\nپوشه: '+j.dir});
loadFiles();
// link shared from another app (PWA share target) or opened with ?url=
(function(){
  const q=new URLSearchParams(location.search);
  const t=[q.get('url'),q.get('text'),q.get('title')].filter(Boolean).join('\n');
  const us=urlsIn(t);
  if(us.length){ta.value=us.join('\n');syncClr();setSt('لینک دریافت شد — کیفیت را انتخاب کن و «دانلود» را بزن','ok');history.replaceState(null,'',location.pathname);}
})();
fetch('active').then(r=>r.json()).then(j=>{(j.ids||[]).forEach(id=>addJob(id,''));}).catch(()=>{});
"""

# private / loopback / link-local ranges that a user-supplied link must never reach
_BLOCKED = [ipaddress.ip_network(n) for n in (
    "0.0.0.0/8", "10.0.0.0/8", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16",
    "::1/128", "fc00::/7", "fe80::/10")]


def url_ok(url, allowed):
    """Only http(s) links to allowed sites; with an empty allow-list only public addresses."""
    try:
        u = urlparse(url)
        host = (u.hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    if u.scheme not in ("http", "https") or not host or u.username or u.password:
        return False
    if allowed:
        return any(host == d or host.endswith("." + d) for d in allowed)
    try:
        infos = socket.getaddrinfo(host, None)
        return all(not any(ipaddress.ip_address(i[4][0].split("%")[0]) in n for n in _BLOCKED) for i in infos)
    except (OSError, ValueError):
        return False


def ig_error(last, admin):
    """Instagram errors from yt-dlp -> a short Persian message that says what to do."""
    low = last.lower()
    if "unsupported url" in low or "not a valid url" in low:
        return "لینک باید یک پست، ریل، IGTV یا استوری اینستاگرام باشد (لینک پروفایل یا هایلایت پشتیبانی نمی‌شود)."
    if "no video formats" in low or "no video" in low or "there is no video" in low:
        return "این پست ویدیو ندارد؛ فقط ویدیو و ریل دانلود می‌شود (عکس نه)."
    if any(k in low for k in ("login", "rate-limit", "rate limit", "429", "too many requests", "not available",
                              "empty media", "locked behind", "private", "checkpoint", "challenge")):
        if admin:
            return ("اینستاگرام ورود می‌خواهد یا موقتاً محدودت کرده (یا پست خصوصی است).\n"
                    "۱) با یک حساب اینستاگرام فرعی (نه حساب اصلی) داخل Firefox (همان که برای یوتوب است) وارد شو\n"
                    "۲) یا با افزونه‌ی Get cookies.txt LOCALLY فایل کوکی بگیر و با نام instagram_cookies.txt (یا cookies.txt) داخل پوشه‌ی private بگذار\n"
                    "۳) هنوز نشد؟ چند دقیقه تا چند ساعت صبر کن (محدودیت IP)، VPN خاموش باشد، و موتور را آپدیت کن (ابزار مدیر)\n"
                    "۴) پست خصوصی فقط وقتی دانلود می‌شود که آن حساب فرعی صفحه را دنبال کرده باشد.")
        return "اینستاگرام فعلاً اجازه نمی‌دهد (ورود لازم است یا محدودیت موقت). چند دقیقه بعد امتحان کن یا به مدیر خبر بده."
    if "unable to extract" in low or "extraction failed" in low or "metadata" in low:
        return ("اینستاگرام ساختارش را عوض کرده؛ موتور را از «ابزار مدیر» آپدیت کن." if admin
                else "اینستاگرام ساختارش را عوض کرده؛ به مدیر خبر بده تا موتور را آپدیت کند.")
    return last[:200] or "دانلود از اینستاگرام ناموفق بود"


# TikTok (and some other sites) reject Python's TLS fingerprint; curl_cffi lets yt-dlp look like a real browser
HAS_CURL = importlib.util.find_spec("curl_cffi") is not None


class Cancelled(yt_dlp.utils.DownloadCancelled):
    """The user pressed the cancel button."""


class QuotaStop(yt_dlp.utils.DownloadCancelled):
    """The user's folder is full: keep what is finished and stop."""


def check_cancel(job):
    if job.get("_cancelled"):
        raise Cancelled()


class ErrLog:
    """yt-dlp logger that only remembers the last error (playlist mode runs with ignoreerrors)."""
    def __init__(self):
        self.last = ""

    def debug(self, m): pass
    def info(self, m): pass
    def warning(self, m): pass

    def error(self, m):
        self.last = re.sub(r"\x1b\[[0-9;]*m", "", str(m))


def progress(job, d):
    """yt-dlp progress hook -> fields the page shows: percent, downloaded/total bytes, speed, time left.
    Also the place where the cancel button takes effect (raising stops yt-dlp at once)."""
    check_cancel(job)
    info = d.get("info_dict") or {}
    idx, n = info.get("playlist_index"), info.get("n_entries")
    if idx and n:
        n = min(int(n), int(job.get("_cap") or n))
        if n > 1:
            job["item"], job["items"] = int(idx), n
    items = job.get("items") or 0
    if d["status"] == "downloading":
        tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
        got = d.get("downloaded_bytes") or 0
        if items:
            frac = (got / tot) if tot else 0
            job["percent"] = min(99, int(((job["item"] - 1 + min(frac, 1)) / items) * 100))
            job["message"] = "ویدیو %d از %d" % (job["item"], items)
        elif tot:
            job["percent"] = min(99, int(got * 100 / tot))
        job["got"], job["total"] = int(got), int(tot)
        job["speed"] = int(d.get("speed") or 0)
        job["eta"] = int(d["eta"]) if d.get("eta") is not None else None
    elif d["status"] == "finished":
        job["message"] = ("ویدیو %d از %d - در حال پردازش" % (job["item"], items)) if items else "در حال پردازش"
        job["speed"], job["eta"] = 0, None


def site_error(site, last, admin):
    """yt-dlp error -> short Persian message (Instagram has its own detailed one)."""
    if site == "instagram":
        return ig_error(last, admin)
    name, low = site_label(site), last.lower()
    if "unsupported url" in low or "not a valid url" in low:
        return "این لینک پشتیبانی نمی‌شود؛ لینک خود ویدیو را بده (نه صفحه‌ی پروفایل یا جستجو)."
    if "no video" in low or "there is no video" in low or "no video formats" in low:
        return "در این لینک ویدیویی پیدا نشد (شاید فقط عکس یا متن است)."
    if any(k in low for k in ("geo restrict", "geo-restrict", "geo block", "geo-block", "in your country")):
        return "این ویدیو در کشور شما قفل است."
    if any(k in low for k in ("login", "sign in", "private", "age-restrict", "age restrict", "confirm your age",
                              "cookies", "members", "authenticat")):
        return ("این ویدیو ورود می‌خواهد، خصوصی است یا محدودیت سنی دارد. "
                + ("فایل cookies.txt یک حساب %s را داخل پوشه‌ی private بگذار (راهنما را ببین)." % name if admin
                   else "به مدیر خبر بده."))
    if "429" in low or "too many requests" in low or "rate limit" in low or "rate-limit" in low:
        return "%s فعلاً درخواست‌ها را محدود کرده؛ چند دقیقه بعد دوباره امتحان کن." % name
    if any(k in low for k in ("unexpected response from webpage", "impersonat", "tls", "ssl", "403", "forbidden", "blocked")):
        if not HAS_CURL:
            return ("%s درخواست را رد کرد چون بسته‌ی curl_cffi نصب نیست. مدیر: داخل CMD بنویس "
                    "pip install -U \"yt-dlp[default,curl-cffi]\" و سرور را دوباره اجرا کن (یا start.bat update)." % name if admin
                    else "%s فعلاً جواب نمی‌دهد؛ به مدیر خبر بده." % name)
        return ("%s درخواست را رد کرد (IP یا VPN شناخته‌شده؛ آپدیت موتور و تغییر اینترنت را امتحان کن)." % name if admin
                else "%s فعلاً جواب نمی‌دهد؛ چند دقیقه بعد امتحان کن یا به مدیر خبر بده." % name)
    if "unable to extract" in low or "extraction failed" in low or "metadata" in low:
        return ("%s ساختارش را عوض کرده؛ موتور را از «ابزار مدیر» آپدیت کن." % name if admin
                else "%s ساختارش را عوض کرده؛ به مدیر خبر بده تا موتور را آپدیت کند." % name)
    return last[:200] or "دانلود ناموفق بود"


# player clients tried in order; None = yt-dlp default
CLIENTS = [None, ["tv", "mweb"], ["android_vr"]]


def register(ctx):
    bp = ctx.blueprint()
    exe = ".exe" if os.name == "nt" else ""
    cfg = ctx.config
    allowed = [str(x).lower().strip() for x in cfg.get("allowed_hosts", [])]
    slots = threading.BoundedSemaphore(max(1, int(cfg.get("max_parallel_downloads", 2))))
    tickets, tlock, seq = {}, threading.Lock(), [0]   # per-user FIFO queue: a user's links run one after another

    # these come from config.json and can be changed live from the admin "system" tab
    def max_file():
        return int(cfg.get("max_file_mb", 4096)) * 1024 * 1024

    def max_user():
        return int(cfg.get("max_user_gb", 10)) * 1024 ** 3

    def max_queue():
        return max(1, int(cfg.get("max_queue_per_user", 20)))

    def playlist_cap(unlimited):
        return max(1, int(cfg.get("max_playlist_items_unlimited" if unlimited else "max_playlist_items",
                                  300 if unlimited else 50)))
    ig_lock, ig_last = threading.Lock(), [0.0]     # Instagram: one download at a time, with a pause between them

    # ---- ffmpeg (auto, bundled via pip) ----
    ff_dir = ctx.base_dir / "ffmpeg_bin"
    has_ff = shutil.which("ffmpeg") is not None
    if not has_ff:
        try:
            import imageio_ffmpeg
            ff_dir.mkdir(exist_ok=True)
            dst = ff_dir / ("ffmpeg" + exe)
            if not dst.exists():
                shutil.copy(imageio_ffmpeg.get_ffmpeg_exe(), dst)
                dst.chmod(0o755)
            has_ff = True
        except Exception:
            has_ff = False
    ff_loc = str(ff_dir) if (ff_dir / ("ffmpeg" + exe)).exists() else None

    # ---- JavaScript runtime (deno via pip) : YouTube needs it to unlock formats ----
    has_js = any(shutil.which(x) for x in ("deno", "node", "bun"))
    if not has_js:
        try:
            import deno
            p = deno.find_deno_bin()
            os.environ["PATH"] = str(Path(p).parent) + os.pathsep + os.environ.get("PATH", "")
            has_js = True
        except Exception:
            has_js = False

    def fmt(q):
        if q == "audio":
            return "ba/b/best"
        if q == "best":
            return "bv*+ba/b/best"
        h = int(q)
        return f"bv*[height<={h}]+ba/b[height<={h}]/bv*+ba/b/best"

    def download(job, ticket, url, q, final, uname, admin, playlist=False, rng=""):
        unlimited = ctx.store.is_unlimited(uname)
        job["_kind"], job["queued"], job["src"] = "dl", True, url[:300]
        try:
            # 1) wait for this user's earlier links
            job["message"] = "در صف"
            while True:
                check_cancel(job)
                with tlock:
                    pos = tickets[uname].index(ticket)
                if pos == 0:
                    break
                job["message"] = "در صف (%d لینک قبل از این)" % pos
                time.sleep(0.5)
            # 2) wait for a free download slot (server-wide limit)
            waited = 0
            while not slots.acquire(timeout=1):
                check_cancel(job)
                job["message"] = "در صف انتظار (دانلود دیگری در حال انجام است)"
                waited += 1
                if waited > 3600:
                    raise RuntimeError("صف خیلی طولانی شد، بعداً دوباره امتحان کن")
            try:
                job["queued"] = False
                check_cancel(job)
                # work in a hidden temp folder; files only reach the user's list when complete
                tmp = final / (".dl_" + uuid.uuid4().hex[:8])
                try:
                    tmp.mkdir(parents=True, exist_ok=True)
                    _download(job, url, q, tmp, final, uname, admin, unlimited, playlist, rng)
                finally:
                    shutil.rmtree(tmp, ignore_errors=True)
            finally:
                slots.release()
        except Cancelled:
            job["cancelled"] = True
            n = job.get("saved") or 0
            raise RuntimeError("⛔ دانلود لغو شد" + (f" ({n} ویدیوی قبلی ذخیره شده است)" if n else ""))
        finally:
            job["queued"] = False
            job["_end"] = time.time()
            with tlock:
                try:
                    tickets.get(uname, []).remove(ticket)
                except ValueError:
                    pass
                if not tickets.get(uname):
                    tickets.pop(uname, None)

    def adopt_cover(out, media, dest, uname):
        """yt-dlp wrote <stem>.jpg next to the media file: keep it as the cover picture."""
        try:
            th = Path(out) / (Path(media).stem + ".jpg")
            if th.is_file():
                shutil.move(str(th), str(ctx.store.cover_path(uname, dest.name)))
        except OSError:
            pass

    def thumb_opts(o, q):
        if has_ff:
            o["writethumbnail"] = True
            o.setdefault("postprocessors", []).append({"key": "FFmpegThumbnailsConvertor", "format": "jpg", "when": "before_dl"})

    def is_playlist_url(url):
        try:
            u = urlparse(url)
        except ValueError:
            return False
        return site_of(url) == "youtube" and u.path.rstrip("/").endswith("/playlist")

    def setmsg(job, text):
        """Status line; inside a playlist it says which video we are on."""
        job["message"] = ("(%d/%d) " % (job["item"], job["items"]) + text) if job.get("items") else text

    def _download(job, url, q, out, final, uname, admin, unlimited=False, playlist=False, rng=""):
        job["message"] = "در حال دانلود"
        site = site_of(url)
        if site == "youtube" and (playlist or is_playlist_url(url)):
            return _yt_playlist(job, url, q, out, final, uname, admin, unlimited, rng)
        if site != "youtube":
            return _download_site(job, url, q, out, final, uname, admin, unlimited, site, playlist=playlist)
        _yt_one(job, url, q, out, final, uname, admin, unlimited, True)

    def _yt_one(job, url, q, out, final, uname, admin, unlimited, single):
        """One YouTube video: probe the player clients for the best quality, download, move into the user's folder.
        Returns (path, height). single=False: called for a playlist item (the caller fills the job result)."""

        def hook(d):
            progress(job, d)

        opts = {"format": fmt(q), "format_sort": ["res", "ext:mp4:m4a"],
                "outtmpl": str(out / "%(title).120B [%(id)s].%(ext)s"),
                "noplaylist": True, "progress_hooks": [hook], "quiet": True, "noprogress": True,
                "no_warnings": True, "windowsfilenames": True, "no_color": True,
                "socket_timeout": 30, "retries": 5, "fragment_retries": 5, "extractor_retries": 3,
                "concurrent_fragment_downloads": 4, "updatetime": False}
        if not unlimited:                  # unlimited accounts: no per-file size cap
            opts["max_filesize"] = max_file()
        if cfg.get("remote_components"):
            opts["remote_components"] = list(cfg["remote_components"])
        if ff_loc:
            opts["ffmpeg_location"] = ff_loc
        if has_ff:
            if q == "audio":
                opts["postprocessors"] = [{"key": "FFmpegExtractAudio",
                                           "preferredcodec": "mp3", "preferredquality": "192"}]
            else:
                opts["merge_output_format"] = "mp4"
            thumb_opts(opts, q)

        def run(o):
            with yt_dlp.YoutubeDL(o) as ydl:
                info = ydl.extract_info(url, download=True)
                rd = info.get("requested_downloads")
                path = rd[0].get("filepath") if rd else None
                if not path or not os.path.exists(path):
                    path = ydl.prepare_filename(info)
                    if q == "audio" and has_ff:
                        path = os.path.splitext(path)[0] + ".mp3"
                h = info.get("height")
                return path, h

        cookie_file = next((f for f in (ctx.private_dir / "cookies.txt", ctx.base_dir / "cookies.txt")
                            if f.exists()), None)
        browser = cfg.get("cookies_from_browser")     # off by default: it lets the app read your browser profile
        cookie_opts = []
        if cookie_file:
            cookie_opts.append({"cookiefile": str(cookie_file)})
        elif browser:
            cookie_opts.append({"cookiesfrombrowser": (browser,)})
        cookie_opts.append({})

        attempts = []
        for cl in CLIENTS:
            for co in cookie_opts:
                a = dict(co)
                if cl:
                    a["extractor_args"] = {"youtube": {"player_client": cl}}
                attempts.append(a)

        target = 0 if q == "audio" else (1080 if q == "best" else int(q))
        cap = 99999 if q == "best" else target
        probe_opts = {k: v for k, v in opts.items()
                      if k not in ("format", "progress_hooks", "postprocessors", "merge_output_format")}
        probe_opts["skip_download"] = True

        def max_height(extra):
            with yt_dlp.YoutubeDL({**probe_opts, **extra}) as ydl:
                info = ydl.extract_info(url, download=False)
            hs = [f["height"] for f in info.get("formats", [])
                  if f.get("height") and f.get("vcodec") not in (None, "none") and f["height"] <= cap]
            return max(hs) if hs else 0

        best_extra, best_h, last = None, -1, ""
        for n, extra in enumerate(attempts, 1):
            check_cancel(job)
            setmsg(job, f"بررسی کیفیت‌ها (تلاش {n} از {len(attempts)})")
            try:
                mh = 0 if q == "audio" else max_height(extra)
                if q == "audio":
                    mh = 1
            except Cancelled:
                raise
            except Exception as e:
                last = re.sub(r"\x1b\[[0-9;]*m", "", str(e))
                low = last.lower()
                if any(k in low for k in ("private video", "video unavailable", "members-only",
                                          "not a valid url", "unsupported url")):
                    raise RuntimeError(last[:250])
                continue
            if mh > best_h:
                best_extra, best_h = extra, mh
            if q == "audio" or mh >= target:
                break
        if best_extra is None:
            hint = ""
            if "sign in" in last.lower() or "bot" in last.lower():
                hint = ("یوتوب کوکی ورود می‌خواهد.\n"
                        "فایل cookies.txt را (با افزونه‌ی Get cookies.txt LOCALLY) از مرورگر بگیر\n"
                        "و داخل پوشه‌ی private کنار app.py بگذار، بعد دوباره دانلود بزن.\n")
            if hint and not admin:
                hint = "یوتوب کوکی ورود می‌خواهد. به مدیر خبر بده.\n"
            raise RuntimeError(hint + last[:200])
        if not job.get("items"):
            job["message"] = "در حال دانلود"
            job["percent"] = 0
        try:
            path, height = run({**opts, **best_extra})
        except yt_dlp.utils.DownloadCancelled:
            raise
        except Exception as e:
            raise RuntimeError(re.sub(r"\x1b\[[0-9;]*m", "", str(e))[:250])
        if not unlimited and os.path.getsize(path) > max_file():
            raise RuntimeError("حجم فایل از حد مجاز بیشتر است")
        dest = final / os.path.basename(path)
        n = 1
        while dest.exists():
            dest = final / (os.path.splitext(os.path.basename(path))[0] + f" ({n})" + os.path.splitext(path)[1])
            n += 1
        shutil.move(path, str(dest))
        adopt_cover(out, path, dest, uname)
        try:
            os.utime(dest, None)           # "downloaded now": the expiry clock starts here
        except OSError:
            pass
        path = str(dest)
        if not single:
            return path, height
        job["_file"] = path
        job["percent"] = 100
        if q == "audio":
            job["message"] = "تمام شد (MP3)"
        elif height and target and height < target and q != "best":
            job["message"] = f"تمام شد - کیفیت واقعی: {height}p (بالاتر از این در این ویدیو نبود)"
        else:
            job["message"] = f"تمام شد - کیفیت واقعی: {height}p" if height else "تمام شد"
        job["result"] = {"name": os.path.basename(path), "names": [os.path.basename(path)]}
        job["_log"] = ctx.store.log_download(uname, url, q, os.path.basename(path))

    def parse_range(text, limit):
        """'1-5,8,10-12' -> sorted 1-based positions (at most `limit` of them); '' -> []"""
        got = set()
        for part in re.split(r"[,\s]+", (text or "").strip()):
            if not part:
                continue
            m = re.fullmatch(r"(\d{1,5})(?:-(\d{1,5}))?", part)
            if not m:
                raise RuntimeError("محدوده‌ی پلی‌لیست نامعتبر است؛ مثل 1-10 یا 3,5,8 بنویس")
            a = int(m.group(1))
            b = int(m.group(2) or a)
            if a < 1 or b < a:
                raise RuntimeError("محدوده‌ی پلی‌لیست نامعتبر است؛ مثل 1-10 یا 3,5,8 بنویس")
            got.update(range(a, min(b, a + 5000) + 1))
        return sorted(got)[:limit]

    def _yt_playlist(job, url, q, out, final, uname, admin, unlimited, rng):
        """A whole YouTube playlist: list the videos first, then run every video through the normal single-video
        path (same quality probing as a single link). A broken video is skipped; the list ends as a player playlist."""
        cap = playlist_cap(unlimited)
        want = parse_range(rng, cap)
        fetch = max(want) if want else cap
        elog = ErrLog()
        flat = {"extract_flat": "in_playlist", "skip_download": True, "quiet": True, "no_warnings": True,
                "noplaylist": False, "playlistend": fetch, "ignoreerrors": True, "logger": elog, "no_color": True,
                "socket_timeout": 30, "extractor_retries": 3}
        if cfg.get("remote_components"):
            flat["remote_components"] = list(cfg["remote_components"])
        cookie_file = next((f for f in (ctx.private_dir / "cookies.txt", ctx.base_dir / "cookies.txt") if f.exists()), None)
        browser = cfg.get("cookies_from_browser")
        login = [{"cookiefile": str(cookie_file)}] if cookie_file else ([{"cookiesfrombrowser": (browser,)}] if browser else [])
        tries = [{}] + login                                              # public playlists need no login: try without first
        entries, title, last = [], "", ""
        for n, co in enumerate(tries, 1):
            check_cancel(job)
            job["message"] = "خواندن لیست ویدیوهای پلی‌لیست..." + (f" (تلاش {n})" if n > 1 else "")
            try:
                with yt_dlp.YoutubeDL({**flat, **co}) as ydl:
                    info = ydl.extract_info(url, download=False)
            except yt_dlp.utils.DownloadCancelled:
                raise
            except Exception as e:
                last = re.sub(r"\x1b\[[0-9;]*m", "", str(e))
                continue
            es = [x for x in ((info or {}).get("entries") or []) if x and x.get("id")]
            if es:
                entries, title = es, str((info or {}).get("title") or "")
                break
            last = elog.last or last
        if not entries:
            raise RuntimeError(("لیست پلی‌لیست خوانده نشد (خصوصی است یا لینک اشتباه): " + last[:150]).strip(": "))
        items = []
        for i, x in enumerate(entries, 1):
            if want and i not in want:
                continue
            t = str(x.get("title") or "")
            if t in ("[Private video]", "[Deleted video]") or x.get("availability") in ("private", "needs_auth"):
                continue
            items.append((i, x["id"], t))
        items = items[:cap]
        if not items:
            raise RuntimeError("ویدیوی قابل دانلودی در این محدوده نیست")
        job["items"], job["_cap"], job["title"] = len(items), cap, title[:100]
        usage0 = 0 if unlimited else ctx.store.usage_bytes(uname)
        saved, failed, quota = [], [], False
        try:
            for k, (pos, vid, t) in enumerate(items, 1):
                check_cancel(job)
                job["item"], job["percent"] = k, int((k - 1) * 100 / len(items))
                setmsg(job, "شروع: " + (t[:50] or vid))
                if not unlimited and usage0 + sum(os.path.getsize(x) for x in saved if os.path.exists(x)) > max_user():
                    quota = True
                    break
                try:
                    path, _ = _yt_one(job, "https://www.youtube.com/watch?v=" + vid, q, out, final, uname, admin, unlimited, False)
                    saved.append(path)
                except yt_dlp.utils.DownloadCancelled:
                    raise
                except Exception as e:
                    failed.append(f"{pos}. {(t or vid)[:40]} — {str(e).strip().splitlines()[0][:80] if str(e).strip() else 'ناموفق'}")
                    job["failed"] = failed[-8:]
                job["percent"] = int(k * 100 / len(items))
        except Cancelled:
            job["saved"] = len(saved)
            raise
        if not saved:
            raise RuntimeError("هیچ‌کدام از ویدیوها دانلود نشد.\n" + "\n".join(failed[:3]))
        names = [os.path.basename(x) for x in saved]
        job["_file"], job["_extra"] = saved[0], saved[1:]
        logs = [ctx.store.log_download(uname, url, q, n) for n in names]
        job["_log"], job["_extra_logs"] = logs[0], logs[1:]
        job["result"] = {"name": names[0], "names": names}
        job["_names"] = names
        job["percent"] = 100
        msg = f"تمام شد - {len(saved)} از {len(items)} ویدیو ذخیره شد"
        if failed:
            msg += f" ({len(failed)} ناموفق)"
        if quota:
            msg += " — فضای پوشه پر شد و بقیه ذخیره نشد"
        if len(saved) > 1:                                      # same order as the YouTube playlist, ready in the player
            pid = ctx.store.playlist_create(uname, title or "پلی‌لیست یوتوب")
            if pid:
                for n in names:
                    ctx.store.playlist_add(uname, pid, n)
                job["_plid"] = pid
                msg += " • در پلیر هم یک پلی‌لیست ساخته شد"
        job["message"] = msg

    PART_RE = re.compile(r"\.f[\w-]+\.\w+$")      # unmerged leftovers such as "title [id].f137.mp4"
    MEDIA_EXT = {".mp4", ".m4v", ".webm", ".mov", ".mkv", ".mp3", ".m4a", ".opus", ".ogg", ".wav", ".flac", ".aac"}

    def _download_site(job, url, q, out, final, uname, admin, unlimited, site, playlist=False):
        """Every site except YouTube (Instagram, TikTok, X, Facebook, Reddit, SoundCloud, ...).
        Instagram usually needs a logged-in cookies file (see README); the others mostly work without."""
        ig = site == "instagram"
        elog = ErrLog()
        usage0 = 0 if unlimited else ctx.store.usage_bytes(uname)
        cap = playlist_cap(unlimited)
        if playlist and not ig:
            job["_cap"] = cap

        def hook(d):
            progress(job, d)
            if d["status"] == "finished" and playlist and not unlimited:       # folder full: stop, keep finished videos
                tot = sum(p.stat().st_size for p in out.iterdir() if p.is_file())
                if usage0 + tot > max_user():
                    job["_quota"] = True
                    raise QuotaStop()

        opts = {"format": fmt(q), "format_sort": ["res", "ext:mp4:m4a"],
                "outtmpl": str(out / "%(title).100B [%(id)s].%(ext)s"),
                "noplaylist": not (ig or playlist),
                "progress_hooks": [hook], "quiet": True, "noprogress": True,
                "no_warnings": True, "windowsfilenames": True, "no_color": True,
                "socket_timeout": 30, "retries": 5, "fragment_retries": 5, "extractor_retries": 3,
                "updatetime": False}
        if ig:
            opts["sleep_interval_requests"] = 1
            if cfg.get("instagram_all_items"):
                opts["playlistend"] = 30                          # carousel post: every video in it
            else:
                opts["playlist_items"] = "1"                      # carousel post: first item only
        if playlist and not ig:
            opts["playlistend"] = cap
            opts["ignoreerrors"] = True               # one broken/private video must not stop the whole list
            opts["logger"] = elog
        if not unlimited:
            opts["max_filesize"] = max_file()
        if ff_loc:
            opts["ffmpeg_location"] = ff_loc
        if has_ff:
            if q == "audio":
                opts["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}]
            else:
                opts["merge_output_format"] = "mp4"
            thumb_opts(opts, q)

        names = (site + "_cookies.txt", "cookies.txt")           # e.g. instagram_cookies.txt, then the shared cookies.txt
        cookie_file = next((f for n in names for f in (ctx.private_dir / n, ctx.base_dir / n) if f.exists()), None)
        browser = cfg.get("cookies_from_browser")
        cookie_opts = []
        if cookie_file:
            cookie_opts.append({"cookiefile": str(cookie_file)})
        if browser:                                               # also read the login straight from the browser
            cookie_opts.append({"cookiesfrombrowser": (browser,)})
        cookie_opts.append({})                                    # without login
        if not ig:
            cookie_opts.reverse()                                 # other sites mostly need no login: try that first

        # Instagram bans fast repeated requests: one download at a time, at least 4 s apart
        waited = 0
        while ig and not ig_lock.acquire(timeout=1):
            check_cancel(job)
            job["message"] = "در صف انتظار (یک دانلود اینستاگرام در حال انجام است)"
            waited += 1
            if waited > 900:
                raise RuntimeError("صف اینستاگرام خیلی طولانی شد، بعداً دوباره امتحان کن")
        try:
            gap = 4 - (time.time() - ig_last[0]) if ig else 0
            while gap > 0:
                check_cancel(job)
                job["message"] = "کمی صبر (برای اینکه اینستاگرام محدود نکند)"
                time.sleep(min(gap, 0.5))
                gap -= 0.5
            last, ok = "", False
            for n, co in enumerate(cookie_opts, 1):
                check_cancel(job)
                job["message"] = f"اتصال به {site_label(site)} (تلاش {n} از {len(cookie_opts)})"
                job["percent"] = 0
                job["item"] = job["items"] = 0
                for x in out.iterdir():                          # leftovers of a failed try
                    shutil.rmtree(x, ignore_errors=True) if x.is_dir() else x.unlink(missing_ok=True)
                try:
                    with yt_dlp.YoutubeDL({**opts, **co}) as ydl:
                        ydl.extract_info(url, download=True)
                except QuotaStop:
                    pass
                except yt_dlp.utils.DownloadCancelled:
                    raise
                except Exception as e:
                    last = elog.last or re.sub(r"\x1b\[[0-9;]*m", "", str(e))
                    low = last.lower()
                    if "unsupported url" in low or "not a valid url" in low:
                        raise RuntimeError(site_error(site, last, admin))
                    continue
                if any(p.is_file() and p.suffix.lower() in MEDIA_EXT and not PART_RE.search(p.name) for p in out.iterdir()):
                    ok = True
                    break
                last = last or elog.last or "no video"
            if ig:
                ig_last[0] = time.time()
        finally:
            if ig:
                ig_lock.release()
        if not ok:
            raise RuntimeError(site_error(site, last, admin))

        got, full = [], False
        for p in sorted(out.iterdir()):
            if not (p.is_file() and p.suffix.lower() in MEDIA_EXT) or PART_RE.search(p.name):
                continue
            if not unlimited and p.stat().st_size > max_file():
                continue
            if not unlimited and usage0 + sum(x.stat().st_size for x in got) + p.stat().st_size > max_user():
                full = True
                break
            dest = final / p.name
            k = 1
            while dest.exists():
                dest = final / (p.stem + f" ({k})" + p.suffix)
                k += 1
            shutil.move(str(p), str(dest))
            adopt_cover(out, p, dest, uname)
            try:
                os.utime(dest, None)
            except OSError:
                pass
            got.append(dest)
        if not got:
            raise RuntimeError("فضای پوشه‌ی تو پر شد؛ چند فایل را پاک کن" if (full or job.get("_quota"))
                               else "حجم فایل از حد مجاز بیشتر است")
        job["_file"] = str(got[0])
        job["_extra"] = [str(x) for x in got[1:]]
        job["percent"] = 100
        job["message"] = "تمام شد" if len(got) == 1 else f"تمام شد - {len(got)} ویدیو ذخیره شد (همه در «فایل‌های قبلی»)"
        if full or job.get("_quota"):
            job["message"] += " — فضای پوشه پر شد و بقیه ذخیره نشد"
        job["result"] = {"name": got[0].name, "names": [x.name for x in got]}
        logs = [ctx.store.log_download(uname, url, q, x.name) for x in got]
        job["_log"] = logs[0]
        job["_extra_logs"] = logs[1:]

    def update_engine(job):
        if ctx.in_docker:
            raise RuntimeError("در حالت ایزوله، موتور با ساخت دوباره‌ی ایمیج آپدیت می‌شود (update_isolated.bat)")
        job["message"] = "در حال آپدیت yt-dlp"
        r = subprocess.run([sys.executable, "-m", "pip", "install", "-U", "yt-dlp[default,curl-cffi]"],
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(r.stderr[-250:])
        job["percent"] = 100
        job["message"] = "آپدیت شد. سرور را ببند و دوباره start.bat را بزن."

    @bp.route("/")
    def page():
        extra = (ADMIN_INFO_ONLY if ctx.in_docker else ADMIN_UPDATE) if ctx.is_admin() else ""
        if ctx.is_unlimited():
            note = '<div class="note">♾ حساب تو بدون محدودیت حجم و زمان است؛ فایل‌ها پاک نمی‌شوند.</div>'
        elif ctx.store.retention_days:
            note = f'<div class="note">⏳ فایل‌ها {ctx.store.retention_days} روز بعد از دانلود خودکار پاک می‌شوند؛ اگر لازمشان داری ذخیره‌شان کن.</div>'
        else:
            note = ""
        names = [f"{SITES[k][1]} {SITES[k][0]}" for k, (_, _, hs) in SITES.items() if not allowed or any(h in allowed for h in hs)]
        sites_line = ('<div class="note">سایت‌های پشتیبانی‌شده: ' + ("، ".join(names) if allowed else "هر سایت عمومی")
                      + ' • <a href="/help">❓ راهنما</a></div>')
        return ctx.render(META["title"], BODY.replace("__NOTE__", note).replace("__SITES__", sites_line)
                          .replace("__CAP__", str(playlist_cap(ctx.is_unlimited()))) + extra, SCRIPT,
                          sub="لینک را بگذار و کیفیت را انتخاب کن")

    @bp.route("/start", methods=["POST"])
    def start():
        d = request.get_json(force=True, silent=True) or {}
        urls = d.get("urls")
        if not isinstance(urls, list):
            urls = [d.get("url", "")]
        urls = [str(x).strip() for x in urls if str(x).strip()]
        urls = list(dict.fromkeys(urls))                          # same link twice = once
        q, playlist = str(d.get("q", "best")), bool(d.get("playlist"))
        rng = str(d.get("range", "")).strip()[:60]
        if rng and not re.fullmatch(r"[0-9,\-\s]+", rng):
            return jsonify(error="محدوده‌ی پلی‌لیست نامعتبر است؛ مثل 1-10 یا 3,5,8 بنویس"), 400
        if not urls:
            return jsonify(error="لینک را وارد کنید"), 400
        if q not in QUALITIES:
            return jsonify(error="کیفیت نامعتبر است"), 400
        names = [site_label(k) for k, (_, _, hs) in SITES.items() if any(h in allowed for h in hs)]
        for url in urls:
            if len(url) > 2000 or not url_ok(url, allowed):
                msg = ("فقط لینک این سایت‌ها پذیرفته می‌شود: " + "، ".join(names or allowed)) if allowed else "لینک یا کیفیت نامعتبر است"
                return jsonify(error=msg + "\n" + url[:80]), 400
        u = ctx.user()
        if not ctx.store.is_unlimited(u) and ctx.store.usage_bytes(u) > max_user():
            return jsonify(error="فضای پوشه‌ی تو پر شده؛ چند فایل را پاک کن"), 400
        admin, final = ctx.is_admin(), ctx.user_dir()
        with tlock:
            if len(tickets.get(u, [])) + len(urls) > max_queue():
                return jsonify(error="صف پر است (حداکثر %d لینک همزمان)؛ کمی صبر کن" % max_queue()), 429
            mine = tickets.setdefault(u, [])
            ids = []
            for url in urls:
                seq[0] += 1
                mine.append(seq[0])
                ids.append((seq[0], url))
        out = []
        try:
            for t, url in ids:
                out.append({"id": ctx.jobs.start(download, t, url, q, final, u, admin, playlist, rng), "url": url})
        except Exception:
            with tlock:                                            # give back the tickets that never started
                for t, url in ids[len(out):]:
                    try:
                        tickets.get(u, []).remove(t)
                    except ValueError:
                        pass
            raise
        return jsonify(id=out[0]["id"], jobs=out)

    def my_jobs():
        u = ctx.user()
        return [(j.get("_t", 0), jid, j) for jid, j in list(ctx.jobs._d.items())
                if j.get("_user") == u and j.get("_kind") == "dl"]

    @bp.route("/cancel/<jid>", methods=["POST"])
    def cancel(jid):
        j = ctx.jobs.get(jid)
        if not j or j.get("_user") != ctx.user() or j.get("_kind") != "dl":
            return jsonify(ok=False, error="نامعتبر"), 404
        if j.get("status") == "running":
            j["_cancelled"] = True
            j["message"] = "در حال لغو..."
        return jsonify(ok=True)

    @bp.route("/cancelall", methods=["POST"])
    def cancel_all():
        n = 0
        for _, _, j in my_jobs():
            if j.get("status") == "running":
                j["_cancelled"] = True
                n += 1
        return jsonify(ok=True, n=n)

    @bp.route("/update", methods=["POST"])
    def update():
        if not ctx.is_admin():
            abort(403)
        return jsonify(id=ctx.jobs.start(update_engine))

    @bp.route("/file/<jid>")
    def file(jid):
        j = ctx.jobs.get(jid)
        if not j or j.get("status") != "done" or "_file" not in j or j.get("_user") != ctx.user():
            abort(404)
        return send_file(j["_file"], as_attachment=True)

    @bp.route("/decide/<jid>", methods=["POST"])
    def decide(jid):
        j = ctx.jobs.get(jid)
        if not j or j.get("status") != "done" or "_file" not in j or j.get("_user") != ctx.user():
            return jsonify(ok=False, error="نامعتبر"), 404
        keep = bool((request.get_json(force=True, silent=True) or {}).get("keep"))
        j["_decided"] = True
        if not keep:
            p = ctx.store.safe_file(ctx.user(), os.path.basename(j["_file"]))
            if p:
                try:
                    p.unlink()
                except OSError as e:
                    return jsonify(ok=False, error=str(e)[:150]), 500
            j.pop("_file", None)
            ctx.store.delete_download(ctx.user(), j.get("_log"))
            for x in j.pop("_extra", []):
                q2 = ctx.store.safe_file(ctx.user(), os.path.basename(x))
                if q2:
                    try:
                        q2.unlink()
                    except OSError:
                        pass
            for did in j.pop("_extra_logs", []):
                ctx.store.delete_download(ctx.user(), did)
            if j.get("_plid"):
                ctx.store.playlist_delete(ctx.user(), j.pop("_plid"))
        return jsonify(ok=True, kept=keep)

    @bp.route("/zip/<jid>")
    def zip_all(jid):
        """All files of a finished multi-file job (playlist) as one zip, to save on the phone/PC in one go."""
        j = ctx.jobs.get(jid)
        names = (j or {}).get("result", {}).get("names") or []
        if not j or j.get("status") != "done" or j.get("_user") != ctx.user() or len(names) < 2 or "_file" not in j:
            abort(404)
        tmp = tempfile.TemporaryFile()
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
            for i, n in enumerate(names, 1):
                f = ctx.store.safe_file(ctx.user(), os.path.basename(n))
                if f:
                    z.write(f, "%02d - %s" % (i, f.name))
        tmp.seek(0)
        return send_file(tmp, mimetype="application/zip", as_attachment=True,
                         download_name=(re.sub(r'[\\/:*?"<>|]+', "_", j.get("title") or "playlist")[:60] or "playlist") + ".zip")

    @bp.route("/active")
    def active():
        """Jobs the page should show again after a reload: running ones and finished-but-undecided ones."""
        now = time.time()
        c = sorted((t, jid) for t, jid, j in my_jobs()
                   if not j.get("_decided")
                   and (j["status"] == "running" or (j["status"] == "done" and "_file" in j and now - j.get("_end", now) < 3600)))
        ids = [jid for _, jid in c]
        return jsonify(ids=ids, id=ids[-1] if ids else None)

    @bp.route("/delete", methods=["POST"])
    def delete_file():
        n = os.path.basename(str((request.get_json(force=True, silent=True) or {}).get("name", "")))
        p = ctx.store.safe_file(ctx.user(), n)
        if not p:
            return jsonify(ok=False), 404
        p.unlink()
        ctx.store.delete_downloads_for_file(ctx.user(), n)
        return jsonify(ok=True)

    @bp.route("/clear", methods=["POST"])
    def clear():
        d = ctx.store.user_dir(ctx.user())
        for p in d.iterdir():
            if p.is_file():
                try:
                    p.unlink()
                except OSError:
                    pass
        ctx.store.clear_downloads(ctx.user())
        return jsonify(ok=True)

    @bp.route("/files")
    def files():
        return jsonify(ctx.store.list_files_info(ctx.user(), 50))

    @bp.route("/get/<path:name>")
    def get(name):
        p = ctx.store.safe_file(ctx.user(), name)
        if not p:
            abort(404)
        return send_file(p, as_attachment=True)

    @bp.route("/info")
    def info():
        if not ctx.is_admin():
            abort(403)
        return jsonify(ytdlp=yt_dlp.version.__version__, ffmpeg=has_ff, js=has_js, curl=HAS_CURL, docker=ctx.in_docker,
                       dir=str(ctx.store.dir))
