import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { UserContext } from "@/auth/user";
import { EmailSection } from "@/components/settings/EmailSection";
import { PushSection } from "@/components/settings/PushSection";
import { keyBytes } from "@/lib/push";
import { MEMBER } from "@/test/render";
import { empty, json, serve } from "@/test/server";

function show(section: ReactNode) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <UserContext.Provider value={MEMBER}>{section}</UserContext.Provider>
    </QueryClientProvider>,
  );
}

function channels(overrides: { email?: object; webpush?: object } = {}) {
  return {
    telegram: { available: false, linked: false, enabled: false, linking: false },
    email: { available: true, enabled: false, ...overrides.email },
    webpush: { available: true, public_key: "BPub", enabled: false, devices: 0, ...overrides.webpush },
  };
}

describe("EmailSection", () => {
  it("says so when the server has no mail server", async () => {
    serve({ "GET /api/channels": () => json(200, channels({ email: { available: false } })) });
    show(<EmailSection />);
    expect(await screen.findByText("Email is not set up on this server.")).toBeInTheDocument();
  });

  it("turns email on for the address the person signs in with, and sends a test", async () => {
    document.cookie = "csrftoken=token";
    let enabled = false;
    const requests = serve({
      "GET /api/channels": () => json(200, channels({ email: { enabled } })),
      "PUT /api/channels/email": () => {
        enabled = true;
        return empty();
      },
      "POST /api/channels/test": () => json(201, { id: 1 }),
    });
    const user = userEvent.setup();
    show(<EmailSection />);

    expect(await screen.findByText(/Get reminders and the daily summary at person@example.test/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Turn email on" }));
    const sent = requests.find((request) => request.method === "PUT");
    expect(await sent?.json()).toEqual({ enabled: true });

    await user.click(await screen.findByRole("button", { name: "Send a test" }));
    expect(await screen.findByText(/Sent to every channel that is on/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Turn email off" })).toBeInTheDocument();
  });
});

/** A browser that supports push, as far as the page can tell. */
function browser({ permission = "granted", subscribed = false } = {}) {
  let subscription: object | null = subscribed ? made() : null;
  function made() {
    return {
      endpoint: "https://fcm.googleapis.com/fcm/send/abc",
      toJSON: () => ({
        endpoint: "https://fcm.googleapis.com/fcm/send/abc",
        keys: { p256dh: "BKey", auth: "secret" },
      }),
      unsubscribe: vi.fn(async () => {
        subscription = null;
        return true;
      }),
    };
  }
  const subscribe = vi.fn(async () => {
    subscription = made();
    return subscription;
  });
  const registration = { pushManager: { getSubscription: async () => subscription, subscribe } };
  vi.stubGlobal("PushManager", class {});
  vi.stubGlobal("Notification", { requestPermission: vi.fn(async () => permission) });
  Object.defineProperty(navigator, "serviceWorker", {
    configurable: true,
    value: {
      register: vi.fn(async () => registration),
      getRegistration: async () => registration,
      ready: Promise.resolve(registration),
    },
  });
  return { subscribe };
}

describe("PushSection", () => {
  afterEach(() => {
    Reflect.deleteProperty(navigator, "serviceWorker");
  });

  it("says so when the server or the browser cannot do it", async () => {
    serve({ "GET /api/channels": () => json(200, channels()) });
    // jsdom is a browser with no push service at all.
    show(<PushSection />);
    expect(await screen.findByText(/cannot be sent notifications by a website/)).toBeInTheDocument();
  });

  it("subscribes this browser with the server's key and tells the server", async () => {
    document.cookie = "csrftoken=token";
    const { subscribe } = browser();
    const requests = serve({
      "GET /api/channels": () => json(200, channels()),
      "POST /api/channels/webpush/subscriptions": () => empty(),
    });
    const user = userEvent.setup();
    show(<PushSection />);

    await user.click(await screen.findByRole("button", { name: "Turn on in this browser" }));
    expect(await screen.findByText(/On in this browser/)).toBeInTheDocument();
    expect(subscribe).toHaveBeenCalledWith({
      userVisibleOnly: true,
      applicationServerKey: keyBytes("BPub"),
    });
    const sent = requests.find((request) => request.method === "POST");
    expect(await sent?.json()).toEqual({
      endpoint: "https://fcm.googleapis.com/fcm/send/abc",
      keys: { p256dh: "BKey", auth: "secret" },
    });
  });

  it("turns this browser off and has the server forget it", async () => {
    document.cookie = "csrftoken=token";
    browser({ subscribed: true });
    const requests = serve({
      "GET /api/channels": () => json(200, channels({ webpush: { enabled: true, devices: 2 } })),
      "POST /api/channels/webpush/unsubscribe": () => empty(),
    });
    const user = userEvent.setup();
    show(<PushSection />);

    expect(await screen.findByText(/2 browser\(s\) turned on in all/)).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: "Turn off in this browser" }));
    expect(await screen.findByRole("button", { name: "Turn on in this browser" })).toBeInTheDocument();
    const sent = requests.find((request) => request.url.endsWith("/unsubscribe"));
    expect(await sent?.json()).toEqual({ endpoint: "https://fcm.googleapis.com/fcm/send/abc" });
  });

  it("says so when the browser refuses, and tells the server nothing", async () => {
    browser({ permission: "denied" });
    const requests = serve({ "GET /api/channels": () => json(200, channels()) });
    show(<PushSection />);
    await userEvent.setup().click(await screen.findByRole("button", { name: "Turn on in this browser" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The browser did not allow notifications for this site.",
    );
    expect(requests.filter((request) => request.method === "POST")).toEqual([]);
  });

  it("reads the server's key as the bytes a browser wants", () => {
    // base64url, unpadded: "-_8" is the three bytes 0xfb 0xff, and one more from the padding.
    expect(Array.from(keyBytes("-_8"))).toEqual([0xfb, 0xff]);
    expect(Array.from(keyBytes("AQID"))).toEqual([1, 2, 3]);
  });
});
