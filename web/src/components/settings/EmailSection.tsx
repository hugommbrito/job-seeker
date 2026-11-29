import { useChannels, useSwitchEmail, useTestChannels } from "@/api/notifications";
import { useUser } from "@/auth/user";
import { Button } from "@/components/ui/button";

export function EmailSection() {
  const user = useUser();
  const channels = useChannels();
  const change = useSwitchEmail();
  const test = useTestChannels();
  const email = channels.data?.email;

  if (!email) return null;
  if (!email.available) {
    return <p className="text-sm text-muted-foreground">Email is not set up on this server.</p>;
  }
  const error = change.error ?? test.error;

  return (
    <div className="flex flex-col gap-3 text-sm">
      <p>
        {email.enabled
          ? `On. Reminders and the daily summary are sent to ${user.email}, outside quiet hours.`
          : `Get reminders and the daily summary at ${user.email}.`}
      </p>
      <div className="flex flex-wrap gap-2">
        <Button
          size="sm"
          variant={email.enabled ? "ghost" : "default"}
          disabled={change.isPending}
          onClick={() => change.mutate(!email.enabled)}
        >
          {email.enabled ? "Turn email off" : "Turn email on"}
        </Button>
        {email.enabled && (
          <Button variant="outline" size="sm" disabled={test.isPending} onClick={() => test.mutate()}>
            Send a test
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
