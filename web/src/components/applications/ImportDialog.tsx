import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CircleCheckIcon, UploadIcon } from "lucide-react";
import { type FormEvent, useRef, useState } from "react";

import { api } from "@/api/client";
import type { components, paths } from "@/api/schema";
import { ErrorAlert } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

type ImportResult = components["schemas"]["ImportOut"];
type ImportBody =
  paths["/api/applications/import"]["post"]["requestBody"]["content"]["multipart/form-data"];

/** Applications that happened before the app, from a CSV or JSON file. */
export function ImportDialog() {
  const queryClient = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [chosen, setChosen] = useState(false);
  const upload = useMutation({
    mutationFn: async (file: File): Promise<ImportResult> => {
      const form = new FormData();
      form.append("file", file);
      const { data, error } = await api.POST("/api/applications/import", {
        body: form as unknown as ImportBody,
      });
      // A refused file still answers with the list of problems.
      const result = data ?? (error as ImportResult | undefined);
      if (!result || !("errors" in result)) throw new Error("The file could not be imported.");
      return result;
    },
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["applications"] }),
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    const file = input.current?.files?.[0];
    if (file) upload.mutate(file);
  }

  const result = upload.data;
  return (
    <Dialog onOpenChange={(open) => !open && upload.reset()}>
      <DialogTrigger asChild>
        <Button variant="outline" size="sm">
          <UploadIcon aria-hidden="true" /> Import
        </Button>
      </DialogTrigger>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Import past applications</DialogTitle>
          <DialogDescription>
            A CSV file with a header row, or a JSON list. Columns: company_name and role_title
            (required), stage, outcome, applied_at, last_interview_at, closed_on, posting_url,
            location, source, notes, next_action, next_action_due. Dates are YYYY-MM-DD. If any
            row has a problem, nothing is imported; a row already imported is skipped.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="flex flex-col gap-4">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="import-file">File</Label>
            <Input
              id="import-file"
              ref={input}
              type="file"
              accept=".csv,.json"
              onChange={(event) => setChosen(Boolean(event.target.files?.length))}
            />
          </div>
          <div className="flex justify-end">
            <Button type="submit" disabled={!chosen || upload.isPending}>
              {upload.isPending ? "Importing…" : "Import"}
            </Button>
          </div>
        </form>
        {upload.isError && <ErrorAlert>{upload.error.message}</ErrorAlert>}
        {result && result.errors.length === 0 && (
          <p
            role="status"
            className="flex items-start gap-2 rounded-lg border border-success/25 bg-success/5 px-3 py-2.5 text-sm text-success"
          >
            <CircleCheckIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
            Imported {result.created}; {result.skipped} already there.
          </p>
        )}
        {result && result.errors.length > 0 && (
          <div
            role="alert"
            className="flex flex-col gap-1.5 rounded-lg border border-destructive/25 bg-destructive/5 px-3 py-2.5 text-sm text-destructive"
          >
            <p className="font-medium">Nothing was imported:</p>
            <ul className="flex list-disc flex-col gap-0.5 pl-5 break-words">
              {result.errors.slice(0, 20).map((error) => (
                <li key={error}>{error}</li>
              ))}
            </ul>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
