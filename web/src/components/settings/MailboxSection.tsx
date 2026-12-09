import { ShieldCheckIcon } from "lucide-react";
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
import { Tag } from "@/components/common/Tag";
import { ErrorAlert, FormError, Loading } from "@/components/layout/States";
import { INSET, Unavailable } from "@/components/settings/Sections";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { SendersList } from "@/components/settings/SendersList";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { formatInstant } from "@/lib/dates";
import type { Tone } from "@/lib/tones";
import { cn } from "@/lib/utils";

const STATUS: Record<MailAccount["status"], string> = {
  connecting: "Connecting",
  connected: "Connected",
  failed: "Failed",
};

const STATUS_TONES: Record<MailAccount["status"], Tone> = {
  connecting: "info",
  connected: "success",
  failed: "danger",
};

// IMAP names the inbox INBOX on every server; a mail app may show it translated, and that name
// is not a folder the server knows.
const FOLDER_HELP = "Separate folders with commas. The inbox is INBOX, whatever your mail app calls it.";

function folderList(text: string): string[] {
  return text
    .split(",")
    .map((name) => name.trim())
    .filter(Boolean);
}

/** What an app password gives away, said before anyone types one. */
function Statement() {
  return (
    <div className={cn("flex items-start gap-3 p-3", INSET)}>
      <ShieldCheckIcon className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
      <p className="text-muted-foreground">
        An app password gives whoever holds it full access to your mailbox: reading, sending and
        deleting. This app only reads. It opens each folder read-only, never marks a message as
        read, and looks only at mail from application systems and from the companies you apply to
        or follow. The password is sealed with a key that only the mail reader holds; the rest of
        this server cannot read it back. Revoke the app password with your provider whenever you
        like.
      </p>
    </div>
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
    <form onSubmit={submit} className="flex flex-col gap-4 rounded-lg border border-dashed p-4">
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="mailbox-provider">Provider</Label>
          <NativeSelect
            id="mailbox-provider"
            className="w-full"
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
        <p className="-mt-1 text-xs break-words text-muted-foreground">
          {chosen.help} Server: {chosen.host}. {FOLDER_HELP}
        </p>
      )}
      <div>
        <Button type="submit" disabled={connect.isPending}>
          Connect the mailbox
        </Button>
      </div>
      {connect.error && <FormError>{connect.error.message}</FormError>}
    </form>
  );
}

function Account({ account, providers }: { account: MailAccount; providers: MailProvider[] }) {
  const change = useChangeMailbox();
  const disconnect = useDisconnectMailbox();
  const [editing, setEditing] = useState<"password" | "folders" | null>(null);
  const [password, setPassword] = useState("");
  const [folders, setFolders] = useState("");
  const label = providers.find((item) => item.key === account.provider)?.label ?? account.provider;
  const error = change.error ?? disconnect.error;

  function editFolders() {
    setFolders(account.folders.join(", "));
    setEditing("folders");
  }

  function savePassword(event: FormEvent) {
    event.preventDefault();
    change.mutate(
      { id: account.id, body: { password } },
      {
        onSettled: () => setPassword(""),
        onSuccess: () => setEditing(null),
      },
    );
  }

  function saveFolders(event: FormEvent) {
    event.preventDefault();
    change.mutate(
      { id: account.id, body: { folders: folderList(folders) } },
      { onSuccess: () => setEditing(null) },
    );
  }

  return (
    <li className={cn("flex flex-col gap-3 p-4", INSET)}>
      <div className="flex flex-col gap-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-medium break-all">{account.address}</span>
          <Tag tone={STATUS_TONES[account.status]}>{STATUS[account.status]}</Tag>
        </div>
        <p className="text-xs text-muted-foreground">
          {label}. Reads {account.folders.join(", ")}.
          {account.checked_at && ` Last checked ${formatInstant(account.checked_at)}.`}
        </p>
        {account.status === "connected" && (
          <p className="text-xs text-muted-foreground">
            {account.backfill_done_at
              ? `${account.message_count} messages read from the last 90 days and since.`
              : `Looking back over the last 90 days: ${account.message_count} messages so far.`}
          </p>
        )}
      </div>
      {account.error_text && <p className="text-destructive">{account.error_text}</p>}
      <label className="flex items-start gap-2.5">
        <input
          type="checkbox"
          className="mt-0.5 size-4 shrink-0 accent-primary"
          checked={account.suggest_senders}
          disabled={change.isPending}
          onChange={(event) =>
            change.mutate({ id: account.id, body: { suggest_senders: event.target.checked } })
          }
        />
        <span className="text-sm leading-snug">
          Suggest other senders that look like they are about jobs. The app then reads the sender
          and the subject of the rest of this mailbox, never the text, by fixed rules and without
          a model, and keeps only the senders that match, for you to approve.
        </span>
      </label>
      {editing === "password" && (
        <form onSubmit={savePassword} className="flex flex-wrap items-end gap-2">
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
          <Button type="submit" disabled={change.isPending}>
            Save the password
          </Button>
          <Button type="button" variant="ghost" onClick={() => setEditing(null)}>
            Cancel
          </Button>
        </form>
      )}
      {editing === "folders" && (
        <form onSubmit={saveFolders} className="flex flex-col gap-1.5">
          <Label htmlFor={`mailbox-${account.id}-folders`}>Folders to read</Label>
          <div className="flex flex-wrap gap-2">
            <Input
              id={`mailbox-${account.id}-folders`}
              className="min-w-0 flex-1 basis-64"
              required
              value={folders}
              onChange={(event) => setFolders(event.target.value)}
            />
            <Button type="submit" disabled={change.isPending}>
              Save the folders
            </Button>
            <Button type="button" variant="ghost" onClick={() => setEditing(null)}>
              Cancel
            </Button>
          </div>
          <p className="text-xs text-muted-foreground">{FOLDER_HELP}</p>
        </form>
      )}
      {editing === null && (
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" onClick={() => setEditing("password")}>
            Change password
          </Button>
          <Button variant="outline" onClick={editFolders}>
            Change folders
          </Button>
          <Button
            variant="ghost"
            className="text-muted-foreground hover:text-destructive"
            disabled={disconnect.isPending}
            onClick={() => disconnect.mutate(account.id)}
          >
            Disconnect
          </Button>
        </div>
      )}
      {error && <FormError>{error.message}</FormError>}
    </li>
  );
}

export function MailboxSection() {
  const setup = useMailSetup();
  const accounts = useMailAccounts();

  const failure = setup.error ?? accounts.error;
  if (failure) return <ErrorAlert>{failure.message}</ErrorAlert>;
  if (!setup.data || !accounts.data) return <Loading />;
  if (!setup.data.available) {
    return <Unavailable>Email reading is not set up on this server.</Unavailable>;
  }
  return (
    <div className="flex flex-col gap-4 text-sm">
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
