# Flight Board Google Photos review packet

December 15, 2026 — Flight Board is in Production with verified, published branding. Google Trust and Safety confirmed receipt of the Photos Picker submission in Verification Center. Data access is **under review**. The review includes the scope justification and a 75-second unlisted YouTube walkthrough. Keep the video available during review.

## Consent screen

- Application name — Flight Board
- Support — joemeyer76@gmail.com
- Homepage — https://flight.thedreamingtree.com/
- Privacy — https://flight.thedreamingtree.com/privacy.html
- Terms — https://flight.thedreamingtree.com/terms.html
- Authorized domain — thedreamingtree.com
- Phone JavaScript origin — https://flight.thedreamingtree.com
- Test origin — http://localhost:8443
- Only requested scope — https://www.googleapis.com/auth/photospicker.mediaitems.readonly

## Scope justification for Google

Flight Board is a home aircraft display with an optional photo frame. A paired user starts an import and selects pictures in Google Photos Picker. The read-only photospicker.mediaitems.readonly scope is necessary to create and poll the picker session, list selected media, and download the chosen still images. Flight Board skips videos, resizes the images, removes embedded metadata, and saves encrypted local copies for the slideshow and paired dashboard, including offline use. The user can remove these copies without changing originals. No Google refresh token is stored. Each import requires a new selection. No other Google scopes are requested. Sign-in or profile permissions alone cannot read selected image content, and broader library or write access is unnecessary.

## Recording checklist for any resubmission

1. Record an English-language walkthrough with a test account and nonpersonal sample pictures. Show the public homepage and privacy link. Show the paired dashboard URL and the application's identity. Keep the board pairing code, tokens, other accounts and personal location out of frame.
2. Show Cloud → Google Photos, the separate disclosure, affirmative action, Google account selection and complete consent flow. Include the unverified-app warning Google asks to see, the consent page and the OAuth client identifier when shown. Show each client assigned to the project. Do not record credentials.
3. Select two sample pictures and finish the picker. Show the successful import, the Photos tab and the offline slideshow on the physical board.
4. Remove Google copies. Show that the local album is cleared and original files remain in Google Photos. Explain how to revoke the application from Google Account connections.
5. Upload the finished video as unlisted on YouTube. Provide the video link and the scope justification in [Data Access](https://console.cloud.google.com/auth/scopes;verificationMode=true), save, and return to Verification Center. Do not supply personal credentials or public dashboard access.

## Deployment notes and checks for future releases

- DNS, public HTTPS, policy pages and Search Console ownership have been checked. Inspect provider data disclosures, retention and privacy wording before submission.
- One existing web client serves both the Mac and phone origins. Use a separate test project for future changes. For redeployment use the following steps. Replace GOOGLE_CLIENT_ID in the deployed connect.js with the public web client ID. Never distribute a client secret. Keep the phone flag disabled until the deployed client and domain match.
- Serve only the static site on the public web server. No tunnel to the tracker. The connection page exchanges messages with https://flighttracker.local only, checks the opening window and a one-use nonce, and handles the token in browser memory. Check certificate trust on the phone before pairing. Set FLIGHTBOARD_PHONE_PICKER=1 for the dashboard after validation. Direct LAN OAuth under a separately registered HTTPS hostname can alternatively use FLIGHTBOARD_GOOGLE_ORIGIN with the matching FLIGHTBOARD_SETUP_URL and certificate.
- Verify on a physical phone using mobile Safari and Chrome with the Mac offline. Confirm denial, expiry, blocked pop-ups, successful import, deletion, and no token in server logs or URLs.
- New Google JPEGs use AES-GCM. For older imports, stop both dashboard and display and run photos.protect_imports() with the new code and correct FLIGHTBOARD_STATE. Verify all images before resuming. Never downgrade to a version without encrypted file support while sealed files exist. The device-local key and album must stay together. The local key alone does not protect against someone taking the whole SD card. Review key management and device storage protection before release.
- Review Google Photos policy and OAuth verification requirements, approve public disclosures and supply the recording before requesting review. Switching audience status alone does not establish verification.

[Google production policy](https://developers.google.com/identity/protocols/oauth2/production-readiness/policy-compliance) · [Google Photos API policy](https://developers.google.com/photos/support/api-policy) · [Verification Center](https://console.cloud.google.com/auth/verification)
