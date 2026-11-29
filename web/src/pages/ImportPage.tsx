import { type FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router";

import { type ImportKind, useCreateImport, useImports } from "@/api/experience";
import { useCanWrite } from "@/auth/user";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { Textarea } from "@/components/ui/textarea";
import { formatInstant } from "@/lib/dates";
import { IMPORT_KIND_LABELS, IMPORT_KINDS } from "@/lib/experience";

const STATUS_LABELS = {
  pending: "Being read",
  proposed: "Ready for review",
  not_evaluated: "Not read",
  saved: "Saved",
} as const;

export function ImportPage() {
  const canWrite = useCanWrite();
  const navigate = useNavigate();
  const create = useCreateImport();
  const imports = useImports();
  const [kind, setKind] = useState<ImportKind>("cv");
  const [file, setFile] = useState<File | null>(null);
  const [text, setText] = useState("");

  function submit(event: FormEvent) {
    event.preventDefault();
    create.mutate(
      { kind, file, text },
      { onSuccess: (created) => void navigate(`/experience/import/${created.id}`) },
    );
  }

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4 p-4">
      <div className="flex items-center justify-between gap-2">
        <h1 className="font-heading text-lg font-semibold">Read a document</h1>
        <Link to="/experience" className="text-sm underline underline-offset-4">
          Back to experience
        </Link>
      </div>
      <p className="text-sm text-muted-foreground">
        Give a CV or an export of your professional profile, and its roles and bullets are
        proposed for your experience. Nothing is saved until you have looked at each one.
      </p>
      {canWrite ? (
        <form onSubmit={submit} className="flex flex-col gap-4 rounded-lg border p-4">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="import-kind">What it is</Label>
            <NativeSelect
              id="import-kind"
              className="w-full sm:w-64"
              value={kind}
              onChange={(event) => setKind(event.target.value as ImportKind)}
            >
              {IMPORT_KINDS.map((option) => (
                <NativeSelectOption key={option} value={option}>
                  {IMPORT_KIND_LABELS[option]}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="import-file">A PDF or a text file</Label>
            <Input
              id="import-file"
              type="file"
              accept=".pdf,.txt,.md"
              onChange={(event) => setFile(event.target.files?.[0] ?? null)}
            />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="import-text">Or paste its text</Label>
            <Textarea
              id="import-text"
              rows={8}
              disabled={file !== null}
              value={text}
              onChange={(event) => setText(event.target.value)}
            />
          </div>
          {create.isError && (
            <p role="alert" className="text-sm text-destructive">
              {create.error.message}
            </p>
          )}
          <div>
            <Button type="submit" disabled={create.isPending || (!file && !text.trim())}>
              {create.isPending ? "Sending…" : "Read it"}
            </Button>
          </div>
        </form>
      ) : (
        <p className="text-sm text-muted-foreground">Reading documents is not part of the demo.</p>
      )}
      {(imports.data?.length ?? 0) > 0 && (
        <div className="flex flex-col gap-2">
          <h2 className="text-sm font-medium">Earlier documents</h2>
          <ul className="flex flex-col gap-2 text-sm">
            {imports.data?.map((item) => (
              <li key={item.id} className="flex items-center justify-between gap-2 rounded-lg border p-2">
                <Link to={`/experience/import/${item.id}`} className="underline underline-offset-4">
                  {item.filename || "Pasted text"}
                </Link>
                <span className="text-muted-foreground">
                  {IMPORT_KIND_LABELS[item.kind]} · {STATUS_LABELS[item.status]} ·{" "}
                  {formatInstant(item.created_at)}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
