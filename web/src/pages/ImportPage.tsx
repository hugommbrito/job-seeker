import { FileTextIcon, LockIcon } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router";

import { type ImportKind, useCreateImport, useImports } from "@/api/experience";
import { useCanWrite } from "@/auth/user";
import { Page, PageHeader, Section } from "@/components/layout/Page";
import { EmptyState, FormError } from "@/components/layout/States";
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
    <Page width="narrow">
      <PageHeader
        title="Read a document"
        back={{ to: "/experience", label: "Back to experience" }}
        description="Give a CV or an export of your professional profile, and its roles and bullets are proposed for your experience. Nothing is saved until you have looked at each one."
      />
      {canWrite ? (
        <form
          onSubmit={submit}
          className="flex flex-col gap-4 rounded-xl border bg-card p-4 shadow-xs sm:p-6"
        >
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
              className="h-auto py-1.5 file:mr-3 file:rounded-md file:bg-muted file:px-2.5 file:py-0.5 file:text-foreground dark:file:bg-foreground/10"
              onChange={(event) => setFile(event.target.files?.[0] ?? null)}
            />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="import-text">Or paste its text</Label>
            <Textarea
              id="import-text"
              rows={8}
              className="min-h-40"
              disabled={file !== null}
              value={text}
              onChange={(event) => setText(event.target.value)}
            />
          </div>
          {create.isError && <FormError>{create.error.message}</FormError>}
          <div className="pt-1">
            <Button type="submit" disabled={create.isPending || (!file && !text.trim())}>
              {create.isPending ? "Sending…" : "Read it"}
            </Button>
          </div>
        </form>
      ) : (
        <EmptyState icon={LockIcon} title="Reading documents is not part of the demo." />
      )}
      {(imports.data?.length ?? 0) > 0 && (
        <Section title="Earlier documents">
          <ul className="-my-1 flex flex-col divide-y">
            {imports.data?.map((item) => (
              <li
                key={item.id}
                className="flex flex-col gap-1 py-2.5 sm:flex-row sm:items-center sm:justify-between sm:gap-4"
              >
                <span className="flex min-w-0 items-center gap-2">
                  <FileTextIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                  <Link
                    to={`/experience/import/${item.id}`}
                    title={item.filename || undefined}
                    className="link truncate"
                  >
                    {item.filename || "Pasted text"}
                  </Link>
                </span>
                <span className="pl-6 text-xs text-muted-foreground sm:pl-0 sm:text-right">
                  {IMPORT_KIND_LABELS[item.kind]} · {STATUS_LABELS[item.status]} ·{" "}
                  {formatInstant(item.created_at)}
                </span>
              </li>
            ))}
          </ul>
        </Section>
      )}
    </Page>
  );
}
