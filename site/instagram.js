'use strict';
const site = location.origin;
const msg = document.querySelector('#message');
const peer = window.opener;
const query = new URLSearchParams(location.search);
history.replaceState(null, '', location.pathname);
const boards = ['https://flighttracker.local', 'http://localhost:8443'];
const key = 'ig-flight-board';
async function api(action, data) {
  const res = await fetch('/ig/' + action, {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(data)});
  const result = await res.json();
  if (!res.ok || result.error) throw new Error(result.error || 'Unable to connect to Instagram.');
  return result;
}
async function finish() {
  const session = JSON.parse(sessionStorage.getItem(key) || 'null');
  sessionStorage.removeItem(key);
  if (!session || !peer || !boards.includes(session.origin) || session.state !== query.get('state') || !query.has('code')) {
    msg.textContent='Instagram sign-in did not finish. Close this window and retry from your board.';
    return;
  }
  msg.textContent='Checking for still photos…';
  const result = await api('exchange', {state:session.state, code:query.get('code')});
  peer.postMessage({type:'ig-photos', nonce:session.nonce, urls:result.urls}, session.origin);
  msg.textContent='Return to your board to check the import.';
  window.close();
}
function fail(e) { msg.textContent=e.message; }
if (query.size) finish().catch(fail);
else if (peer) {
  const begin = async event => {
    if (event.source!==peer || !boards.includes(event.origin) || event.data?.type!=='ig-start' ||
        !/^[a-f0-9]{32}$/.test(event.data.nonce)) return;
    window.removeEventListener('message',begin);
    try {
      const {state}=await api('start',{});
      sessionStorage.setItem(key, JSON.stringify({origin:event.origin,nonce:event.data.nonce,state}));
      const params=new URLSearchParams({client_id:'2074257189955312',config_id:'1943884876772158',
        display:'popup',override_default_response_type:'true',redirect_uri:site+'/instagram.html',
        response_type:'code',state,prompt:'login'});
      location.replace('https://www.facebook.com/dialog/oauth?'+params);
    } catch(e) { fail(e); }
  };
  window.addEventListener('message',begin);
  for(const origin of boards) peer.postMessage({type:'ig-ready'},origin);
}
