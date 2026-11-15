# Store apps (Google Play, Apple App Store) - starting point, NOT built or tested

This folder is a Capacitor shell that opens the Trade Alert site inside a phone app. It was written without being able to
build or run anything here (no Android / Apple tools in the workspace). Treat it as a starting point for a developer.

## Steps
1. Put the real https address in `capacitor.config.json` (`server.url`), and your own `appId`.
2. `npm install`, then `npx cap add android` and `npx cap add ios` (iOS needs a Mac with Xcode).
3. Store accounts: Google Play developer account, Apple Developer Program. Both review the app before it is listed.
4. Privacy answers for the stores (data collected: email, alert settings, ad data) and a privacy page. `/terms` is a plain draft.

## What the website already expects from the phone app
- **Ads.** In the phone app the site calls `window.TradeAlertNative.showRewardedAd({user_id, custom_data})` if it exists, and sends `native: true` when it starts the ad. The function must show an AdMob rewarded ad, pass `user_id` and `custom_data` as the ad's server-side-verification options (AdMob: `ServerSideVerificationOptions`), and resolve `true` when the ad was watched to the end. Google then calls `/api/ad/ssv` on the server; the result opens after that call (the site retries for about 8 seconds). On the server set `AD_PROVIDER=admob` and `AD_UNIT_ID`. In AdMob switch on server-side verification and give it `https://<your site>/api/ad/ssv`. Not tested against Google.
- **Alerts.** Inside the phone app use Firebase Cloud Messaging (Android) / Apple push through Firebase (iPhone). The app gets a device code and sends it to `POST /api/push/device` (`{"token": "...", "platform": "android"}`; `/api/push/device/remove` removes it); the server sends alerts to it when `FCM_PROJECT_ID` and `FCM_SERVICE_ACCOUNT` are set. The server side is written and tested with fakes; the phone side is not built. Telegram alerts work everywhere.
- **Apple.** Apple can refuse an app that is only a website in a frame. Ask the developer what is needed (native alerts and
  a real ad plugin help). Not verified here.
- **China.** Not covered. Needs a local company or partner, ICP filing, local app stores, local ad and push services.
