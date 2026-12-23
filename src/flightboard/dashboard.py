"""Phone controls and paired album management."""

import html
import os

from . import cloud, photos

STYLE = """
dialog{width:min(88vw,420px);box-sizing:border-box;border:0;border-radius:16px;padding:24px;color:#102642}
dialog::backdrop{background:#102642aa}
:root{--ink:#102642;--blue:#154fa4;--paper:#eff3f8;--gold:#ffcf36;--muted:#50647c}
body{color:var(--ink);background:var(--paper);font:16px/1.45 system-ui,sans-serif}
header{background:var(--ink);border-bottom:4px solid var(--gold);font:700 24px/1.3 'Avenir Next',system-ui;padding:18px 20px}
header span{color:var(--gold);margin-right:8px}
header small{float:right;font:600 11px/32px ui-monospace,monospace;letter-spacing:1px}
nav{max-width:560px;display:flex;gap:6px;margin:auto;padding:12px 14px;overflow:auto}
nav button{font-size:15px;background:transparent;color:var(--ink);width:auto;flex:none;margin:0}
nav button.on{background:var(--ink);color:white}
main{padding-top:0}section{margin:0 0 15px;padding:20px;box-shadow:0 1px 4px #10264218}
h2{font-size:22px;letter-spacing:-.5px}button{background:var(--blue);font-size:16px;cursor:pointer}
button:disabled{opacity:.6}button:focus-visible,a:focus-visible{outline:3px solid var(--gold)}
select,input{min-width:0;color:var(--ink);background:white;border-color:#bdccdb}
.row>div{min-width:0}input[type=checkbox]{width:20px!important;height:20px;accent-color:var(--blue)}
.note{color:var(--muted);line-height:1.5}.save{background:var(--gold);color:var(--ink)}
#hero{position:relative;overflow:hidden;border-radius:10px;background:var(--ink);margin:10px 0}
#hero img{display:block;width:100%;aspect-ratio:1024/600;object-fit:cover}
#hero b{position:absolute;bottom:14px;left:16px;color:white;font-size:24px;text-shadow:0 1px 5px #000}
#hero small{position:absolute;right:12px;top:12px;background:var(--ink);color:white;font:12px monospace;padding:6px 9px;border-radius:6px}
#gallery{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}
#gallery img{width:100%;height:80px;object-fit:cover}#gallery button{font-size:13px;padding:0 0 5px;background:var(--paper);color:var(--ink)}
output{display:block;font-size:15px;font-weight:600;margin-top:8px;overflow-wrap:anywhere}
.danger{background:#f9e7e7;color:#842133}a{color:var(--blue)}[hidden]{display:none!important}
.sort{display:flex;align-items:center;justify-content:space-between;border-bottom:1px solid var(--paper)}
.sort button{margin:4px;width:44px;padding:7px;background:var(--paper);color:var(--blue);font-size:20px}
@media(max-width:540px){nav{display:grid;grid-template-columns:repeat(3,1fr);gap:2px;padding:8px 14px}nav button{padding:10px 4px;font-size:14px}header small{font-size:10px}header{font-size:21px}}
#providers details{border-top:1px solid #dce4ed;padding:14px 0}
#providers details:first-of-type{margin-top:20px}
#providers summary{display:flex;align-items:center;font-weight:700;gap:10px;cursor:pointer;list-style:none}
#providers summary::-webkit-details-marker{display:none}
#providers summary::after{content:'+';color:#154fa4;font-size:20px}
#providers details[open] summary::after{content:'−'}
#providers small{font-size:12px;font-weight:500;color:#526479;margin-left:auto;text-align:right}
#providers i{display:grid;place-items:center;width:34px;height:34px;flex:none;color:white;font:700 14px monospace;border-radius:9px}
.ms{background:#1265ba}.gp{background:#187558}.ig{background:#993272}.ic{background:#26688d}.fl{background:#ad2067}.fs{background:#4d6077}
#providers p{font-size:14px;margin-bottom:0}
@media(max-width:540px){nav{grid-template-columns:repeat(4,1fr)}nav button{padding:11px 0}}
@media(min-width:541px){nav button{padding:10px 7px;font-size:14px}}
#pair{margin:36px auto;max-width:360px}#pair input{letter-spacing:8px;font:32px monospace;text-align:center}
"""


def system(c):
    import shutil
    import time
    from pathlib import Path

    src=c.get("source",{})
    status="Community feed"
    if src.get("kind")=="readsb":
        try:
            age=max(0,int(time.time()-Path(src.get("readsb_path","/run/readsb/aircraft.json")).stat().st_mtime))
            status=f"Local receiver · updated {age}s ago" if age<=30 else "Local receiver · stale data"
        except OSError:
            status="Local receiver · no data file"
    space=shutil.disk_usage(Path.home()).free/1024**3
    return f"""<section data-name="System"><h2>Board status</h2>
    <p>{status}</p><p>{space:.1f} GB free on the board</p>
    <p class="note">Tap the aircraft for details. Hold a screen for five minutes of uninterrupted viewing. Tap Home to return.</p>
    <button id="logout">Unpair this phone</button></section>"""


def album(opts):
    def select(key, label, choices):
        values = "".join(
            f'<option value="{k}"{" selected" if opts.get(key) == k else ""}>{v}</option>'
            for k, v in choices
        )
        return f'<label>{label}</label><select name="{key}">{values}</select>'

    def check(key, label, default=False):
        return f'<label class="check"><input type="checkbox" name="{key}"{" checked" if opts.get(key, default) else ""}>{label}</label>'

    items = photos.files()
    count = len(items)
    hero = (
        f'<div id="hero"><img alt="Current album sample" src="/album/{items[0].name}"><small>{count} PHOTO{"S" if count != 1 else ""}</small></div>'
        if count
        else '<div id="hero" hidden><img alt="Album sample"><small></small></div><p id="empty" class="note">Add a few favorite pictures from your phone to get started.</p>'
    )
    return f"""<section><h2>Photo frame</h2>{hero}
<form action="/photos" method="post">
{select("mode", "Display mode", [("board", "Flight board"), ("flights", "Photos + flights"), ("only", "Photos only")])}
<p class="note" id="explain"></p>
<div class="row"><div>{select("fit", "Picture size", [("fill", "Fill"), ("fit", "Fit + blur")])}</div>
<div><label>Seconds per photo</label><input name="seconds" type="number" min="5" max="3600" value="{int(opts.get("seconds", 30))}"></div></div>
{select("overlay", "Show on photos", [("clock", "Clock and date"), ("none", "Photo only"), ("weather", "Clock and weather")])}
<div class="row"><div>{check("shuffle", "Shuffle")}</div><div>{check("fade", "Fade", True)}</div></div>
<button class="save">Save photo settings</button></form></section>
<section><h2>On this board</h2><div id="gallery"></div>
<p class="note">Select pictures from Photos or Files. Copies stay on this board. Removing one leaves the original untouched.</p>
<label>Add photos</label><input type="file" accept="image/*" multiple id="files"><output id="progress"></output>
<button type="button" id="clear" class="danger">Erase local album</button></section>
<section data-name="Cloud" id="providers"><h2>Cloud connections</h2>
<p class="note">Choose what goes on the board. Photos are saved locally for offline viewing.</p>
<details open><summary><i class="ms">OD</i>OneDrive <small id="msBadge"></small></summary>
<p class="note">Sync one folder inside Apps / Flight Board. Switching replaces only OneDrive copies. Originals stay in OneDrive.</p>
<p id="drive"></p><button id="connect" {"disabled" if not cloud.CLIENT else ""}>Connect OneDrive</button>
<form action="/drive-settings" method="post" id="driveForm" hidden>
<label>Folder</label><select name="folder" id="folder"><option value="">Flight Board</option></select>
<label>Check for changes</label><select name="minutes" id="minutes"><option value="5">Every 5 minutes</option><option value="15">Every 15 minutes</option><option value="30">Every 30 minutes</option><option value="60">Hourly</option></select>
<button>Save and sync now</button></form>
<button id="disconnect" class="danger" hidden>Disconnect OneDrive</button></details>
<details><summary><i class="gp">GP</i>Google Photos <small id="gBadge">Select photos</small></summary>
<p class="note">Select individual photos to add to your frame.</p>
<dialog id="consent" aria-labelledby="disclose"><h2 id="disclose">Import from Google Photos</h2>
<p>Choose pictures in Google Photos, then tap Done. Flight Board downloads the pictures you select over an encrypted connection and saves resized copies on this tracker for the slideshow. Anyone paired with the tracker can view them. Copies stay until removed. Removing copies leaves your originals in Google Photos.</p>
<button type="button" class="save" id="allowGoogle">Continue to Google</button>
<button type="button" id="skipGoogle">Cancel</button></dialog>
<button id="google" data-bridge="{cloud.google_bridge()}" data-origin="{html.escape(cloud.google_origin())}" data-id="{html.escape(cloud.GOOGLE_ID)}" {"disabled" if not cloud.GOOGLE_ID else ""}>Choose from Google Photos</button>
<p id="googleInfo" role="status"></p><a id="googleAddress" hidden>Open the registered dashboard</a><a id="picker" target="_blank" rel="noopener" hidden>Open Google Photos picker</a>
<button class="danger" data-clear="google">Remove Google copies</button></details>
<details><summary><i class="ig">IG</i>Instagram <small>Photo import</small></summary>
<div {"" if os.getenv("FLIGHTBOARD_INSTAGRAM") == "1" else "hidden"}>
<p class="note">For Creator and Business accounts. Select one account to import up to 20 still photos from recent posts. Flight Board processes temporary access and photo links on its server. The board downloads and saves the photos locally.</p>
<button id="igConnect">Import recent Instagram photos</button></div>
<p class="note">Choose your own saved pictures, or unzip an Instagram export and select pictures from its posts folder. Only the photos you choose go to this board. No Instagram sign-in or automatic sync.</p>
<label for="igFiles">Choose Instagram photos</label><input type="file" accept="image/*" multiple id="igFiles">
<output id="igResult" role="status"></output>
<button class="danger" data-clear="instagram">Remove Instagram copies</button></details>
<details><summary><i class="ic">iC</i>iCloud Photos <small>Phone import</small></summary>
<p class="note">On your iPhone, choose Photo Library. Your phone uploads only the pictures you select. No Apple sign-in or automatic sync.</p>
<button id="apple">Choose from this device</button></details>
<details><summary><i class="fl">FL</i>Flickr <small>Public feed</small></summary>
<p class="note">Import up to 20 recent public photos you own. Private albums are excluded.</p>
<form action="/flickr" method="post"><label>Flickr user ID</label><input id="fUser" name="user" placeholder="12345678@N01" required>
<label>Tag filter (optional)</label><input id="fTag" name="tag" maxlength="80" placeholder="aviation">
<button>Import public photos</button></form>
<p id="fStatus"></p><button class="danger" data-clear="flickr">Remove Flickr copies</button></details>
<details><summary><i class="fs">FS</i>USB or NAS <small id="mounted"></small></summary>
<p class="note">The board checks the configured folder every minute and copies new pictures. Remove unwanted copies in Photos.</p></details>
<output id="cloudMsg"></output></section>"""


SCRIPT = """
const q=s=>document.querySelector(s), all=s=>Array.from(document.querySelectorAll(s));
const sections=all('main section'),nav=q('nav');
const tabs={location:'Home',options:'Home',screens:'Screens',markets:'Markets',appearance:'Display',wifi:'System',photos:'Photos'};
for(const section of sections){
 const form=section.querySelector('form');
 const name=section.dataset.name || (form?tabs[form.getAttribute('action').slice(1)]:'Photos');
 section.dataset.tab=name;
 if(!all('nav button').some(b=>b.textContent===name)){
   let b=document.createElement('button');b.textContent=name;b.onclick=()=>show(name);nav.append(b);
 }
}
function show(name){
 sections.forEach(s=>s.hidden=s.dataset.tab!==name);
 all('nav button').forEach(b=>{b.classList.toggle('on',b.textContent===name);b.setAttribute('aria-pressed',b.textContent===name)});
 if(name==='Photos') refresh();
 if(name==='Cloud')status();
}
q('#logout').onclick=async()=>{await send('/logout',new URLSearchParams());location.reload()};
all('.sort button').forEach(b=>b.onclick=()=>{let row=b.parentNode,prev=row.previousElementSibling;if(prev.classList.contains('sort'))prev.before(row)});
all('label').forEach((l,i)=>{let a=l.nextElementSibling;if(a&&a.matches('input,select')){a.id=a.id||'field'+i;l.htmlFor=a.id}});
async function send(url,data){
 const res=await fetch(url,{method:'POST',headers:{'X-Board':'1'},body:data});
 if(res.status===401){location.reload();throw Error('Pair your phone again.')}
 const text=await res.text();if(!res.ok)throw Error(text);return text;
}
all('form').forEach(f=>{
 let out=document.createElement('output');f.append(out);
 f.onsubmit=async e=>{e.preventDefault();let b=f.querySelector('button:not([type=button])');b.disabled=true;out.textContent='Saving…';
 try{out.textContent=await send(f.getAttribute('action'),new URLSearchParams(new FormData(f)));if(f.closest('#providers'))await status()}
 catch(err){out.textContent=err.message}finally{b.disabled=false}};
});
async function refresh(){
 let res=await fetch('/library');if(!res.ok)return;
 let data=await res.json(),list=q('#gallery');list.replaceChildren();
 for(let name of data.items){
  let b=document.createElement('button'),img=new Image();img.loading='lazy';img.src='/album/'+name;b.append(img,'Remove');
  b.onclick=async()=>{if(confirm('Remove this local copy?'))await remove(name)};list.append(b);
 }
 let hero=q('#hero');if(hero&&data.items.length){hero.querySelector('img').src='/album/'+data.items[0];hero.querySelector('small').textContent=data.items.length+' PHOTO'+(data.items.length===1?'':'S')}
 if(hero)hero.hidden=!data.items.length;
 if(q('#empty'))q('#empty').hidden=!!data.items.length;
 q('#clear').hidden=!data.items.length;
}
async function remove(name){try{await send('/erase',new URLSearchParams({name}));await refresh()}catch(e){q('#progress').textContent=e.message}}
async function status(){
 let res=await fetch('/connections');if(res.status===401){location.reload();return}if(!res.ok)return;
 let c=await res.json();
 let p=c.prefs;
 q('#msBadge').textContent=c.connected?'Connected':c.code?'Awaiting code':c.enabled?'Ready':'Setup needed';
 q('#driveForm').hidden=!c.connected;
 q('#mounted').textContent=c.mounted?'Available':c.configured?'Offline':'Not configured';
 q('#gBadge').textContent=c.picker?'Choose pictures':p.googleAt?'Imported':q('#google').dataset.id?'Select photos':'Setup needed';
 q('#fStatus').textContent=[c.flickr,p.flickrAt&&'Last import '+p.flickrAt].filter(Boolean).join(' · ');
 if(!initialized){
  q('#minutes').value=p.minutes||5;q('#fUser').value=p.user||'';q('#fTag').value=p.tag||'';initialized=true;
 }
 const choices=JSON.stringify([c.folders,p.folder]);
 if(choices!==lastChoices){
  let folder=q('#folder');folder.replaceChildren(new Option('Flight Board',''));
  for(let f of c.folders||[])folder.add(new Option(f,f));
  if(p.folder&&!(c.folders||[]).includes(p.folder))folder.add(new Option(p.folder+' (unavailable)',p.folder));
  folder.value=p.folder||'';lastChoices=choices;
 }
 q('#drive').textContent=c.enabled?[c.connected&&c.drive==='Disconnected'?'Waiting for sync':c.drive,p.driveAt&&'Last sync '+p.driveAt].filter(Boolean).join(' · '):'Microsoft app registration required.';
 if(c.code){let link=document.createElement('a');link.href=c.verification;link.target='_blank';link.rel='noopener';link.textContent=' Open Microsoft and enter '+c.code;q('#drive').append(link);let code=new Image();code.src='/device.png';code.alt='Microsoft sign-in';code.width=180;code.style.display='block';q('#drive').append(code)}
 q('#disconnect').textContent=c.connected?'Disconnect OneDrive':'Cancel sign-in';q('#disconnect').hidden=!c.connected&&!c.code;q('#connect').hidden=!q('#disconnect').hidden;
 const btn=q('#google'), target=btn.dataset.origin;
 const allowed=googleAvailable();
 const address=q('#googleAddress');
 address.hidden=allowed||!target;
 if(!address.hidden)address.href=target+'/#cloud';
 if(!allowed)btn.disabled=true;
 const hint=target?'Pair at the registered dashboard to sign in.':'Google sign-in is available on the configured Mac at http://localhost:8443. On this phone, use Photos → Add photos.';
 q('#googleInfo').textContent=[c.google,p.googleAt&&'Last import '+p.googleAt,!btn.dataset.id?'Google app registration required.':!allowed?hint:''].filter(Boolean).join(' · ');
 q('#picker').hidden=!c.picker;if(c.picker)q('#picker').href=c.picker;
 for(let b of all('[data-clear]')) b.hidden=b.dataset.clear==="instagram"?!c.instagramCount:!p[b.dataset.clear+'At']&&!c[b.dataset.clear];
}
function useBridge(){
 return location.origin==='https://flighttracker.local' && !!q('#google').dataset.bridge;
}
function googleAvailable(){
 return useBridge()||['http://localhost:8443',q('#google').dataset.origin].includes(location.origin);
}
function phonePicker(origin){
 const nonce=Array.from(crypto.getRandomValues(new Uint8Array(16)),n=>n.toString(16).padStart(2,'0')).join('');
 const popup=window.open(origin+'/connect.html','_blank');
 const output=q('#cloudMsg');
 if(!popup){output.textContent='Allow pop-ups to continue.';return}
 output.textContent='Finish Google sign-in in the new window.';
 const timeout=setTimeout(()=>{window.removeEventListener('message',receive);output.textContent='Sign-in expired. Try again.'},300000);
 function receive(event){
  if(event.source!==popup||event.origin!==origin)return;
  const data=event.data;
  if(data?.type==='flight-board-ready')popup.postMessage({type:'flight-board-start',nonce},origin);
  if(data?.type!=='flight-board-token'||data.nonce!==nonce||typeof data.token!=='string'||!data.token)return;
  clearTimeout(timeout);window.removeEventListener('message',receive);
  output.textContent='Open the picker below when it is ready.';
  cloudAction('google',{token:data.token});
 }
 window.addEventListener('message',receive);
}
let initialized=false,lastChoices='';
async function cloudAction(action,data={}){try{await send('/'+action,new URLSearchParams(data));await status()}catch(e){q('#cloudMsg').textContent=e.message}}
if(q('#files')){
 const mode=q('[name=mode]');mode.onchange=()=>q('#explain').textContent=({board:'Use your regular idle screens.',flights:'A plane interrupts the slideshow. Photos return when the sky is clear.',only:'Show photos all day, except during quiet hours.'})[mode.value];mode.onchange();
 const igButton=q('#igConnect');
 if(igButton&&['https://flighttracker.local','http://localhost:8443'].includes(location.origin)){
  igButton.onclick=()=>{
   const origin='https://flight.thedreamingtree.com',out=q('#igResult');
   const nonce=Array.from(crypto.getRandomValues(new Uint8Array(16)),n=>n.toString(16).padStart(2,'0')).join('');
   const popup=window.open(origin+'/instagram.html','_blank','popup,width=540,height=760');
   if(!popup){out.textContent='Allow pop-ups to sign in.';return}
   igButton.disabled=true;out.textContent='Sign in and choose one professional profile.';
   function stop(){clearInterval(timer);window.removeEventListener('message',receive);igButton.disabled=false}
   const end=Date.now()+600000;
   const timer=setInterval(()=>{if(popup.closed||Date.now()>end){stop();out.textContent='Sign-in ended. Try again.'}},1500);
   async function receive(e){
    if(e.source!==popup||e.origin!==origin)return;
    if(e.data?.type==='ig-ready')popup.postMessage({type:'ig-start',nonce},origin);
    if(e.data?.type!=='ig-photos'||e.data.nonce!==nonce||!Array.isArray(e.data.urls))return;
    stop();
    if(!e.data.urls.length){out.textContent='No still photos found in recent posts.';return}
    igButton.disabled=true;out.textContent='Importing photos…';
    try{out.textContent=await send('/instagram/import',JSON.stringify(e.data.urls));await status();await refresh()}
    catch(err){out.textContent=err.message}finally{igButton.disabled=false}
   }
   window.addEventListener('message',receive);
  };
 }else if(igButton)igButton.hidden=true;
 q('#apple').onclick=()=>{show('Photos');q('#files').click()};
 all('[data-clear]').forEach(b=>b.onclick=()=>{if(confirm('Remove these local copies?'))cloudAction('clear-import',{provider:b.dataset.clear})});
 for(const [input,url,result] of [['#files','/upload','#progress'],['#igFiles','/instagram/upload','#igResult']]){
 q(input).onchange=async e=>{
 const output=q(result),picker=e.target,clear=q('[data-clear="instagram"]');
 picker.disabled=true;
 if(input==='#igFiles')clear.disabled=true;
 try{
 let count=0,errors=[];
 for(let file of e.target.files){try{output.textContent='Adding '+file.name;await send(url,file);count++}catch(err){errors.push(err.message)}}
 output.textContent=count+' processed. '+[...new Set(errors)].join(' ');
 }finally{picker.disabled=false;picker.value='';if(input==='#igFiles')clear.disabled=false;refresh();status()}
 }}
 q('#clear').onclick=()=>{if(confirm('Erase all local photos and disconnect OneDrive?'))remove('all')};
 q('#connect').onclick=()=>cloudAction('connect');q('#disconnect').onclick=()=>{if(q('#disconnect').textContent==='Cancel sign-in'||confirm('Remove OneDrive copies?'))cloudAction('disconnect')};
 const googleButton=q('#google');
 googleButton.disabled=!googleButton.dataset.id||!googleAvailable();
 const consent=q('#consent');
 googleButton.onclick=()=>useBridge()?phonePicker(googleButton.dataset.bridge):consent.showModal();
 q('#skipGoogle').onclick=()=>consent.close();
 q('#allowGoogle').onclick=()=>{
 q('#allowGoogle').disabled=true;
 const s=document.createElement('script');s.src='https://accounts.google.com/gsi/client';
 s.onerror=()=>{consent.close();q('#allowGoogle').disabled=false;q('#cloudMsg').textContent='Unable to load Google sign-in.'};
 s.onload=()=>{q('#allowGoogle').disabled=false;const client=google.accounts.oauth2.initTokenClient({client_id:q('#google').dataset.id,scope:'https://www.googleapis.com/auth/photospicker.mediaitems.readonly',
 include_granted_scopes:false,
 error_callback:()=>{q('#cloudMsg').textContent='Sign-in did not finish. Allow pop-ups and try again.'},
 callback:r=>{
   if(r.access_token){q('#cloudMsg').textContent='';cloudAction('google',{token:r.access_token})}
   else q('#cloudMsg').textContent='Google access was not granted. You can still upload from your device.';
 }});
 q('#allowGoogle').onclick=()=>{consent.close();client.requestAccessToken()};
 q('#allowGoogle').textContent='Sign in to Google Photos';
 q('#allowGoogle').click()};
 document.head.append(s)};
 status();setInterval(()=>{if(!q('#providers').hidden)status()},4000);
}
show(all('nav button').some(b=>b.textContent.toLowerCase()===location.hash.slice(1))?all('nav button').find(b=>b.textContent.toLowerCase()===location.hash.slice(1)).textContent:q('nav button').textContent);
"""
