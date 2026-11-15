// Trade Alert service worker: receives push alerts and opens the app when one is tapped.
self.addEventListener('install', function () { self.skipWaiting(); });
self.addEventListener('activate', function (e) { e.waitUntil(self.clients.claim()); });

self.addEventListener('push', function (e) {
  var d = {};
  try { d = e.data ? e.data.json() : {}; } catch (_) { d = { body: e.data ? e.data.text() : '' }; }
  var opts = {
    body: d.body || '',
    icon: '/icons/icon-192.png',
    badge: '/icons/badge-96.png',
    data: { url: d.url || '/' }
  };
  if (d.tag) { opts.tag = d.tag; opts.renotify = true; }
  if (d.silent === true) { opts.silent = true; opts.renotify = false; }
  // every push must show a notification (iPhone requires it)
  e.waitUntil(self.registration.showNotification(d.title || 'Trade Alert', opts));
});

self.addEventListener('notificationclick', function (e) {
  e.notification.close();
  var url = (e.notification.data && e.notification.data.url) || '/';
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (list) {
    for (var i = 0; i < list.length; i++) {
      if (new URL(list[i].url).origin === self.location.origin && 'focus' in list[i]) {
        list[i].postMessage({ url: url });          // the open app shows the page this alert points to
        return list[i].focus();
      }
    }
    return self.clients.openWindow(url);
  }));
});
