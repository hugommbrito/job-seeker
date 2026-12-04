import { FileIcon, Trash2Icon } from "lucide-react";
import { type FormEvent, useRef, useState } from "react";

import {
  type ApplicationDetail,
  type DocumentKind,
  documentUrl,
  useDeleteDocument,
  useUploadDocument,
} from "@/api/applications";
import { useCanWrite } from "@/auth/user";
import { FormError } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { formatInstant } from "@/lib/dates";

const KIND_LABELS: Record<DocumentKind, string> = {
  cv: "CV",
  cover_letter: "Cover letter",
  email: "Email",
  other: "Other",
};

const ACCEPT = ".pdf,.doc,.docx,.odt,.rtf,.txt,.md,.html,.htm,.eml,.png,.jpg,.jpeg";

function size(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function DocumentsSection({ application }: { application: ApplicationDetail }) {
  const canWrite = useCanWrite();
  const upload = useUploadDocument(application.id);
  const remove = useDeleteDocument(application.id);
  const [kind, setKind] = useState<DocumentKind>("cv");
  const [chosen, setChosen] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  function submit(event: FormEvent) {
    event.preventDefault();
    const file = input.current?.files?.[0];
    if (!file) return;
    upload.mutate(
      { file, kind },
      {
        onSuccess: () => {
          if (input.current) input.current.value = "";
          setChosen(false);
        },
      },
    );
  }

  return (
    <div className="flex flex-col gap-4 text-sm">
      {application.documents.length === 0 && (
        <p className="text-muted-foreground">No documents yet.</p>
      )}
      {application.documents.length > 0 && (
        <ul className="flex flex-col divide-y">
          {application.documents.map((document) => (
            <li key={document.id} className="flex items-center gap-3 py-2.5 first:pt-0 last:pb-0">
              <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-muted text-muted-foreground">
                <FileIcon className="size-4" aria-hidden="true" />
              </span>
              <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                <a
                  href={documentUrl(application.id, document.id)}
                  download={document.filename}
                  className="truncate rounded-sm font-medium underline-offset-4 outline-none hover:text-primary hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
                >
                  {document.filename}
                </a>
                <span className="text-xs text-muted-foreground tabular-nums">
                  {KIND_LABELS[document.kind]} · {size(document.size)} ·{" "}
                  {formatInstant(document.created_at)}
                </span>
              </div>
              {canWrite && (
                <Button
                  variant="ghost"
                  size="icon-xs"
                  className="text-muted-foreground hover:text-destructive"
                  aria-label={`Delete ${document.filename}`}
                  onClick={() => remove.mutate(document.id)}
                >
                  <Trash2Icon />
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {canWrite && (
        <form
          onSubmit={submit}
          className="@container flex flex-col gap-3 rounded-lg border bg-muted/40 p-3 dark:bg-muted/20"
        >
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="document-file" className="text-xs">
              File (up to 10 MB)
            </Label>
            <Input
              id="document-file"
              ref={input}
              type="file"
              accept={ACCEPT}
              className="bg-card"
              onChange={(event) => setChosen(Boolean(event.target.files?.length))}
            />
          </div>
          <div className="flex items-end gap-2">
            <div className="flex min-w-0 flex-1 flex-col gap-1.5 @sm:flex-none">
              <Label htmlFor="document-kind" className="text-xs">
                Kind
              </Label>
              <NativeSelect
                id="document-kind"
                className="w-full bg-card @sm:w-40"
                value={kind}
                onChange={(event) => setKind(event.target.value as DocumentKind)}
              >
                {(Object.keys(KIND_LABELS) as DocumentKind[]).map((value) => (
                  <NativeSelectOption key={value} value={value}>
                    {KIND_LABELS[value]}
                  </NativeSelectOption>
                ))}
              </NativeSelect>
            </div>
            <Button type="submit" disabled={!chosen || upload.isPending}>
              {upload.isPending ? "Uploading…" : "Upload"}
            </Button>
          </div>
          {upload.isError && <FormError>{upload.error.message}</FormError>}
        </form>
      )}
    </div>
  );
}
