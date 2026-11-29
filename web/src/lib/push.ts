import type { BrowserSubscription } from "@/api/notifications";

const WORKER = "/sw.js";

/** Whether this browser can be sent notifications by a website at all. */
export function pushSupported(): boolean {
  return (
    typeof navigator !== "undefined" &&
    "serviceWorker" in navigator &&
    typeof window !== "undefined" &&
    "PushManager" in window &&
    "Notification" in window
  );
}

/** The server's public key as the bytes `subscribe` wants. It arrives as base64url text. */
export function keyBytes(key: string): Uint8Array<ArrayBuffer> {
  const padded = key.replaceAll("-", "+").replaceAll("_", "/") + "=".repeat((4 - (key.length % 4)) % 4);
  const raw = atob(padded);
  const bytes = new Uint8Array(new ArrayBuffer(raw.length));
  for (let index = 0; index < raw.length; index += 1) bytes[index] = raw.charCodeAt(index);
  return bytes;
}

async function current(): Promise<PushSubscription | null> {
  const registration = await navigator.serviceWorker.getRegistration(WORKER);
  return registration ? registration.pushManager.getSubscription() : null;
}

/** The address this browser is subscribed at, or null when it is not. */
export async function subscribedEndpoint(): Promise<string | null> {
  if (!pushSupported()) return null;
  return (await current())?.endpoint ?? null;
}

/**
 * Ask the browser's permission and subscribe it. Rejects with a sentence for the person when
 * the browser says no.
 */
export async function subscribeThisBrowser(publicKey: string): Promise<BrowserSubscription> {
  const permission = await Notification.requestPermission();
  if (permission !== "granted") {
    throw new Error("The browser did not allow notifications for this site.");
  }
  const registration = await navigator.serviceWorker.register(WORKER);
  await navigator.serviceWorker.ready;
  // A subscription is tied to the key it was made with. One left over from another key would
  // be refused, so this browser always starts from none.
  await (await registration.pushManager.getSubscription())?.unsubscribe();
  const subscription = await registration.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey: keyBytes(publicKey),
  });
  const { endpoint, keys } = subscription.toJSON();
  if (!endpoint || !keys?.p256dh || !keys.auth) {
    throw new Error("The browser gave an incomplete subscription.");
  }
  return { endpoint, keys: { p256dh: keys.p256dh, auth: keys.auth } };
}

/** Unsubscribe this browser. Returns the address it had, for the server to forget. */
export async function unsubscribeThisBrowser(): Promise<string | null> {
  const subscription = await current();
  if (!subscription) return null;
  await subscription.unsubscribe();
  return subscription.endpoint;
}
