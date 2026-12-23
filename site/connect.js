'use strict';
const board = 'https://flighttracker.local';
const peer = window.opener;
const message = document.querySelector('#message');
const dialog = document.querySelector('#disclosure');
const signIn = document.querySelector('#signin');
let started = false;
function fail() {
  dialog.close();
  message.textContent = 'Sign-in did not finish. Close this window, allow pop-ups and retry from your board.';
}
document.querySelector('#cancel').onclick = () => window.close();
dialog.oncancel = () => window.close();
window.addEventListener('message', event => {
  if (started || !peer || event.source !== peer || event.origin !== board ||
      event.data?.type !== 'flight-board-start' || !/^[0-9a-f]{32}$/.test(event.data.nonce)) return;
  started = true;
  const nonce = event.data.nonce;
  message.textContent = 'Connected to your local tracker. Leave your settings tab open.';
  dialog.showModal();
  const script = document.createElement('script');
  script.src = 'https://accounts.google.com/gsi/client';
  script.onerror = fail;
  script.onload = () => {
    const client = google.accounts.oauth2.initTokenClient({
      client_id: 'GOOGLE_CLIENT_ID',
      scope: 'https://www.googleapis.com/auth/photospicker.mediaitems.readonly',
      include_granted_scopes: false,
      error_callback: fail,
      callback: result => {
        if (!result.access_token || peer.closed) return fail();
        peer.postMessage({type: 'flight-board-token', nonce, token: result.access_token}, board);
        dialog.close();
        message.textContent = 'Return to your tracker tab and open the Google Photos picker.';
        window.close();
      }
    });
    signIn.disabled = false;
    signIn.onclick = () => { signIn.disabled = true; client.requestAccessToken(); };
  };
  document.head.append(script);
});
if (peer) peer.postMessage({type:'flight-board-ready'}, board);
