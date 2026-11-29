// The service worker: shows a notification the server pushed, and opens the app when it is
// pressed. It does nothing else: it caches nothing and intercepts no request.
//
// A push arrives encrypted for this browser alone and is decrypted by the browser before this
// code sees it. What it carries is data from the app's own server: a title, a line of text and
// a path inside the app. The path is opened on this origin only, whatever it says.

self.addEventListener("push", (event) => {
  let message = {};
  try {
    message = event.data ? event.data.json() : {};
  } catch {
    // Not ours, or not readable: still shown as something, because a browser may withdraw
    // the permission of a site whose pushes show nothing.
  }
  const title = typeof message.title === "string" && message.title ? message.title : "job-seeker";
  const body = typeof message.body === "string" ? message.body : "";
  const link = typeof message.link === "string" ? message.link : "/notifications";
  event.waitUntil(self.registration.showNotification(title, { body, icon: "/icon.svg", data: { link } }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const link = event.notification.data && event.notification.data.link;
  // Resolved against this origin and kept only if it stays on it.
  let target = new URL("/notifications", self.location.origin);
  try {
    const wanted = new URL(typeof link === "string" ? link : "", self.location.origin);
    if (wanted.origin === self.location.origin) target = wanted;
  } catch {
    // Keep the default.
  }
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((windows) => {
      for (const client of windows) {
        if ("focus" in client && "navigate" in client) {
          return client.navigate(target.href).then((opened) => (opened || client).focus());
        }
      }
      return self.clients.openWindow(target.href);
    }),
  );
});
