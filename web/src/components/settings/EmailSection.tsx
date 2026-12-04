import { useChannels, useSwitchEmail, useTestChannels } from "@/api/notifications";
import { useUser } from "@/auth/user";
import { FormError } from "@/components/layout/States";
import { Unavailable } from "@/components/settings/Sections";
import { Button } from "@/components/ui/button";

export function EmailSection() {
  const user = useUser();
  const channels = useChannels();
  const change = useSwitchEmail();
  const test = useTestChannels();
  const email = channels.data?.email;

  if (!email) return null;
  if (!email.available) {
    return <Unavailable>Email is not set up on this server.</Unavailable>;
  }
  const error = change.error ?? test.error;

  return (
    <div className="flex flex-col gap-3 text-sm">
      <p className="break-words">
        {email.enabled
          ? `On. Reminders and the daily summary are sent to ${user.email}, outside quiet hours.`
          : `Get reminders and the daily summary at ${user.email}.`}
      </p>
      <div className="flex flex-wrap gap-2">
        <Button
          variant={email.enabled ? "ghost" : "default"}
          disabled={change.isPending}
          onClick={() => change.mutate(!email.enabled)}
        >
          {email.enabled ? "Turn email off" : "Turn email on"}
        </Button>
        {email.enabled && (
          <Button variant="outline" disabled={test.isPending} onClick={() => test.mutate()}>
            Send a test
          </Button>
        )}
      </div>
      {test.isSuccess && (
        <p className="text-xs text-muted-foreground">
          Sent to every channel that is on, unless it is quiet time.
        </p>
      )}
      {error && <FormError>{error.message}</FormError>}
    </div>
  );
}
