import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  useChannels,
  useSubscribeBrowser,
  useTestChannels,
  useUnsubscribeBrowser,
} from "@/api/notifications";
import { Button } from "@/components/ui/button";
import {
  pushSupported,
  subscribedEndpoint,
  subscribeThisBrowser,
  unsubscribeThisBrowser,
} from "@/lib/push";

const HERE_KEY = ["push", "this-browser"] as const;

/** Notifications from the browser itself, on this device. Each browser is turned on by hand. */
export function PushSection() {
  const queryClient = useQueryClient();
  const channels = useChannels();
  const save = useSubscribeBrowser();
  const forget = useUnsubscribeBrowser();
  const test = useTestChannels();
  const push = channels.data?.webpush;
  const supported = pushSupported();
  const here = useQuery({ queryKey: HERE_KEY, queryFn: subscribedEndpoint, enabled: supported });
  const refresh = () => void queryClient.invalidateQueries({ queryKey: HERE_KEY });

  const turnOn = useMutation({
    mutationFn: async (publicKey: string) => save.mutateAsync(await subscribeThisBrowser(publicKey)),
    onSettled: refresh,
  });
  const turnOff = useMutation({
    mutationFn: async () => {
      const endpoint = await unsubscribeThisBrowser();
      if (endpoint) await forget.mutateAsync(endpoint);
    },
    onSettled: refresh,
  });

  if (!push) return null;
  if (!push.available) {
    return (
      <p className="text-sm text-muted-foreground">
        Browser notifications are not set up on this server.
      </p>
    );
  }
  if (!supported) {
    return (
      <p className="text-sm text-muted-foreground">
        This browser cannot be sent notifications by a website. On an iPhone or iPad, add the app
        to the Home Screen first and open it from there.
      </p>
    );
  }
  const on = Boolean(here.data);
  const error = turnOn.error ?? turnOff.error ?? test.error;

  return (
    <div className="flex flex-col gap-3 text-sm">
      <p>
        {on
          ? "On in this browser. Reminders appear as notifications, outside quiet hours."
          : "Get reminders as notifications from this browser, even when the app is closed."}{" "}
        <span className="text-muted-foreground">
          {push.devices} browser(s) turned on in all. Each one is turned on from itself.
        </span>
      </p>
      <div className="flex flex-wrap gap-2">
        {on ? (
          <>
            <Button variant="outline" size="sm" disabled={test.isPending} onClick={() => test.mutate()}>
              Send a test
            </Button>
            <Button variant="ghost" size="sm" disabled={turnOff.isPending} onClick={() => turnOff.mutate()}>
              Turn off in this browser
            </Button>
          </>
        ) : (
          <Button size="sm" disabled={turnOn.isPending} onClick={() => turnOn.mutate(push.public_key)}>
            Turn on in this browser
          </Button>
        )}
      </div>
      {test.isSuccess && (
        <p className="text-muted-foreground">
          Sent to every channel that is on, unless it is quiet time.
        </p>
      )}
      {error && (
        <p role="alert" className="text-destructive">
          {error.message}
        </p>
      )}
    </div>
  );
}
