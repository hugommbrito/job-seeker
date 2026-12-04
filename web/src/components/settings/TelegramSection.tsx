import {
  useChannels,
  useLinkTelegram,
  useTestTelegram,
  useUnlinkTelegram,
} from "@/api/notifications";
import { FormError } from "@/components/layout/States";
import { Unavailable } from "@/components/settings/Sections";
import { Button } from "@/components/ui/button";

export function TelegramSection() {
  const channels = useChannels();
  const link = useLinkTelegram();
  const unlink = useUnlinkTelegram();
  const test = useTestTelegram();
  const telegram = channels.data?.telegram;

  if (!telegram) return null;
  if (!telegram.available) {
    return <Unavailable>Telegram is not set up on this server.</Unavailable>;
  }
  const error = link.error ?? unlink.error ?? test.error;

  return (
    <div className="flex flex-col gap-3 text-sm">
      {telegram.linked ? (
        <>
          <p>
            {telegram.enabled
              ? "Linked. Reminders are pushed to your Telegram chat, outside quiet hours."
              : "Linked, but switched off: the bot could not reach the chat. Link it again."}
          </p>
          <div className="flex flex-wrap gap-2">
            {!telegram.enabled && <Button onClick={() => link.mutate()}>Link again</Button>}
            <Button variant="outline" disabled={test.isPending} onClick={() => test.mutate()}>
              Send a test
            </Button>
            <Button variant="ghost" onClick={() => unlink.mutate()}>
              Unlink
            </Button>
          </div>
          {test.isSuccess && <p className="text-xs text-muted-foreground">Sent, unless it is quiet time.</p>}
        </>
      ) : (
        <>
          <p>Get reminders on your phone through the app's Telegram bot.</p>
          {link.data && telegram.linking ? (
            <p>
              <a href={link.data.url} target="_blank" rel="noopener noreferrer" className="link">
                Open the bot in Telegram
              </a>{" "}
              and press Start. This page updates once the bot has your chat (within a minute). The
              link works for fifteen minutes.
            </p>
          ) : (
            <div>
              <Button disabled={link.isPending} onClick={() => link.mutate()}>
                Link Telegram
              </Button>
            </div>
          )}
        </>
      )}
      {error && <FormError>{error.message}</FormError>}
    </div>
  );
}
