/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Xplication service worker. It only handles Web Push.
// There is intentionally no fetch handler and no caching: assets must always come
// from the network so a new deploy is picked up immediately.

self.addEventListener("install", () => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      // remove caches left behind by the service worker of older Plane versions
      const keys = await self.caches.keys();
      await Promise.all(
        keys.filter((key) => /^(workbox-|start-url$|next-data$)/.test(key)).map((key) => self.caches.delete(key))
      );
      await self.clients.claim();
    })()
  );
});

self.addEventListener("push", (event) => {
  let payload = {};
  try {
    payload = event.data ? event.data.json() : {};
  } catch {
    payload = {};
  }

  // Safari revokes the subscription if a push does not result in a visible notification
  event.waitUntil(
    self.registration.showNotification(payload.title || "Xplication", {
      body: payload.body || "",
      icon: "/icons/icon-192x192.png",
      tag: payload.tag,
      renotify: Boolean(payload.tag),
      data: { url: payload.url || "/" },
    })
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();

  let target = new URL(event.notification.data?.url || "/", self.location.origin);
  if (target.origin !== self.location.origin) target = new URL("/", self.location.origin);

  event.waitUntil(
    (async () => {
      const windows = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
      // the god-mode and spaces apps share this origin, leave their windows alone
      const client = windows.find((w) => !/^\/(god-mode|spaces)(\/|$)/.test(new URL(w.url).pathname));
      if (client) {
        try {
          const focused = await client.focus();
          if (focused.url !== target.href) await focused.navigate(target.href);
          return;
        } catch {
          // fall through to opening a new window
        }
      }
      await self.clients.openWindow(target.href);
    })()
  );
});
