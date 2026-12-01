import { type FormEvent, useState } from "react";

import {
  type MailAccount,
  type MailProvider,
  useChangeMailbox,
  useConnectMailbox,
  useDisconnectMailbox,
  useMailAccounts,
  useMailSetup,
} from "@/api/mail";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { SendersList } from "@/components/settings/SendersList";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { formatInstant } from "@/lib/dates";

const STATUS: Record<MailAccount["status"], string> = {
  connecting: "Connecting",
  connected: "Connected",
  failed: "Failed",
};

function folderList(text: string): string[] {
  return text
    .split(",")
    .map((name) => name.trim())
    .filter(Boolean);
}

/** What an app password gives away, said before anyone types one. */
function Statement() {
  return (
    <p className="text-muted-foreground">
      An app password gives whoever holds it full access to your mailbox: reading, sending and
      deleting. This app only reads. It opens each folder read-only, never marks a message as read,
      and looks only at mail from application systems and from the companies you apply to or
      follow. The password is sealed with a key that only the mail reader holds; the rest of this
      server cannot read it back. Revoke the app password with your provider whenever you like.
    </p>
  );
}

function ConnectForm({ providers }: { providers: MailProvider[] }) {
  const connect = useConnectMailbox();
  const [provider, setProvider] = useState(providers[0]?.key ?? "");
  const [address, setAddress] = useState("");
  const [password, setPassword] = useState("");
  const [folders, setFolders] = useState("INBOX");
  const chosen = providers.find((item) => item.key === provider);

  function submit(event: FormEvent) {
    event.preventDefault();
    connect.mutate(
      { provider, address, password, folders: folderList(folders) },
      {
        // The password is not kept in the page once it has been sent.
        onSettled: () => setPassword(""),
        onSuccess: () => setAddress(""),
      },
    );
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-3 rounded-lg border p-3">
      <div className="grid gap-2 sm:grid-cols-2">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="mailbox-provider">Provider</Label>
          <NativeSelect
            id="mailbox-provider"
            value={provider}
            onChange={(event) => setProvider(event.target.value)}
          >
            {providers.map((item) => (
              <NativeSelectOption key={item.key} value={item.key}>
                {item.label}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="mailbox-address">Address</Label>
          <Input
            id="mailbox-address"
            type="email"
            autoComplete="off"
            required
            value={address}
            onChange={(event) => setAddress(event.target.value)}
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="mailbox-password">App password</Label>
          <Input
            id="mailbox-password"
            type="password"
            autoComplete="new-password"
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="mailbox-folders">Folders to read</Label>
          <Input
            id="mailbox-folders"
            value={folders}
            onChange={(event) => setFolders(event.target.value)}
          />
        </div>
      </div>
      {chosen && (
        <p className="text-muted-foreground">
          {chosen.help} Server: {chosen.host}. Separate folders with commas.
        </p>
      )}
      <div>
        <Button type="submit" size="sm" disabled={connect.isPending}>
          Connect the mailbox
        </Button>
      </div>
      {connect.error && (
        <p role="alert" className="text-destructive">
          {connect.error.message}
        </p>
      )}
    </form>
  );
}

function Account({ account, providers }: { account: MailAccount; providers: MailProvider[] }) {
  const change = useChangeMailbox();
  const disconnect = useDisconnectMailbox();
  const [editing, setEditing] = useState(false);
  const [password, setPassword] = useState("");
  const label = providers.find((item) => item.key === account.provider)?.label ?? account.provider;
  const error = change.error ?? disconnect.error;

  function submit(event: FormEvent) {
    event.preventDefault();
    change.mutate(
      { id: account.id, body: { password } },
      {
        onSettled: () => setPassword(""),
        onSuccess: () => setEditing(false),
      },
    );
  }

  return (
    <li className="flex flex-col gap-2 rounded-lg border p-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{account.address}</span>
        <Badge variant={account.status === "failed" ? "destructive" : "secondary"}>
          {STATUS[account.status]}
        </Badge>
      </div>
      <p className="text-muted-foreground">
        {label}. Reads {account.folders.join(", ")}.
        {account.checked_at && ` Last checked ${formatInstant(account.checked_at)}.`}
      </p>
      {account.status === "connected" && (
        <p className="text-muted-foreground">
          {account.backfill_done_at
            ? `${account.message_count} messages read from the last 90 days and since.`
            : `Looking back over the last 90 days: ${account.message_count} messages so far.`}
        </p>
      )}
      {account.error_text && <p className="text-destructive">{account.error_text}</p>}
      <label className="flex items-start gap-2">
        <input
          type="checkbox"
          className="mt-1"
          checked={account.suggest_senders}
          disabled={change.isPending}
          onChange={(event) =>
            change.mutate({ id: account.id, body: { suggest_senders: event.target.checked } })
          }
        />
        <span>
          Suggest other senders that look like they are about jobs. The app then reads the sender
          and the subject of the rest of this mailbox, never the text, by fixed rules and without
          a model, and keeps only the senders that match, for you to approve.
        </span>
      </label>
      {editing ? (
        <form onSubmit={submit} className="flex flex-wrap items-end gap-2">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`mailbox-${account.id}-password`}>New app password</Label>
            <Input
              id={`mailbox-${account.id}-password`}
              type="password"
              autoComplete="new-password"
              required
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </div>
          <Button type="submit" size="sm" disabled={change.isPending}>
            Save the password
          </Button>
          <Button type="button" variant="ghost" size="sm" onClick={() => setEditing(false)}>
            Cancel
          </Button>
        </form>
      ) : (
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" size="sm" onClick={() => setEditing(true)}>
            Change password
          </Button>
          <Button
            variant="ghost"
            size="sm"
            disabled={disconnect.isPending}
            onClick={() => disconnect.mutate(account.id)}
          >
            Disconnect
          </Button>
        </div>
      )}
      {error && (
        <p role="alert" className="text-destructive">
          {error.message}
        </p>
      )}
    </li>
  );
}

export function MailboxSection() {
  const setup = useMailSetup();
  const accounts = useMailAccounts();

  const failure = setup.error ?? accounts.error;
  if (failure) {
    return (
      <p role="alert" className="text-sm">
        {failure.message}
      </p>
    );
  }
  if (!setup.data || !accounts.data) {
    return <p className="text-sm text-muted-foreground">Loading…</p>;
  }
  if (!setup.data.available) {
    return <p className="text-sm text-muted-foreground">Email reading is not set up on this server.</p>;
  }
  return (
    <div className="flex flex-col gap-3 text-sm">
      <p>
        Connect the mailbox your applications reach. The app reads replies from employers and
        proposes what to change on your board; nothing changes until you approve it.
      </p>
      <Statement />
      {accounts.data.length > 0 && (
        <ul className="flex flex-col gap-2">
          {accounts.data.map((account) => (
            <Account key={account.id} account={account} providers={setup.data.providers} />
          ))}
        </ul>
      )}
      {accounts.data.length > 0 && <SendersList />}
      <ConnectForm providers={setup.data.providers} />
    </div>
  );
}
