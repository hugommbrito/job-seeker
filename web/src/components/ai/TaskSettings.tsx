import { type FormEvent, useState } from "react";

import { type AiSettings, type TaskSetting, useChangeTask } from "@/api/ai";
import { EffortWarning } from "@/components/ai/EffortWarning";
import { FormError } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { evaluationText } from "@/lib/ai";
import { cn } from "@/lib/utils";

function modelOf(settings: AiSettings, alias: string): string {
  return settings.aliases.find((entry) => entry.alias === alias)?.model ?? alias;
}

/** The owner's settings for one task: model, effort, and pause. A new model asks first. */
export function TaskSettings({ settings, task }: { settings: AiSettings; task: TaskSetting }) {
  const change = useChangeTask();
  const [alias, setAlias] = useState(task.alias);
  const [effort, setEffort] = useState(task.effort);
  const [confirming, setConfirming] = useState<"model" | "pause" | null>(null);
  const chosen = settings.aliases.find((entry) => entry.alias === alias);

  function save(event: FormEvent) {
    event.preventDefault();
    if (alias !== task.alias) {
      setConfirming("model");
      return;
    }
    change.mutate({ task: task.name, effort: effort === task.default_effort ? "" : effort });
  }

  function confirmModel() {
    change.mutate(
      {
        task: task.name,
        alias: alias === task.default_alias ? "" : alias,
        effort: effort === task.default_effort ? "" : effort,
      },
      { onSuccess: () => setConfirming(null) },
    );
  }

  return (
    <div className="flex flex-col gap-4 text-sm">
      <form onSubmit={save} className="grid gap-4 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`alias-${task.name}`}>Model</Label>
          <NativeSelect id={`alias-${task.name}`} className="w-full" value={alias} onChange={(event) => setAlias(event.target.value)}>
            {settings.aliases.map((entry) => (
              <NativeSelectOption key={entry.alias} value={entry.alias}>
                {entry.model} ({entry.alias}){entry.alias === task.default_alias ? ", the default" : ""}
                {entry.allowed === false ? ", not allowed by the key" : ""}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`effort-${task.name}`}>Effort</Label>
          <NativeSelect id={`effort-${task.name}`} className="w-full" value={effort} onChange={(event) => setEffort(event.target.value)}>
            {settings.efforts.map((value) => (
              <NativeSelectOption key={value} value={value}>
                {value}
                {value === task.default_effort ? ", the default" : ""}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </div>
        <Button type="submit" disabled={change.isPending || (alias === task.alias && effort === task.effort)}>
          Save
        </Button>
      </form>
      <EffortWarning effort={effort} maxTokens={task.max_tokens} />
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-t pt-4">
        <Button variant="outline" size="sm" onClick={() => setConfirming("pause")}>
          {task.paused ? "Resume this task" : "Pause this task"}
        </Button>
        <span className="min-w-0 flex-1 basis-56 text-xs leading-relaxed text-muted-foreground">
          {task.paused
            ? "Paused: nothing is sent, and what it is for waits."
            : "A paused task sends nothing; what it is for waits until it is resumed."}
        </span>
      </div>
      {change.isError && <FormError>{change.error.message}</FormError>}

      <Dialog open={confirming !== null} onOpenChange={(open) => !open && setConfirming(null)}>
        <DialogContent>
          {confirming === "model" ? (
            <>
              <DialogHeader>
                <DialogTitle>Change the model?</DialogTitle>
                <DialogDescription>
                  From {modelOf(settings, task.alias)} to {chosen?.model ?? alias}, for every call of this task
                  from now on.
                </DialogDescription>
              </DialogHeader>
              <div className="flex flex-col gap-3 text-sm leading-relaxed">
                <p
                  className={cn(
                    "rounded-lg border px-3 py-2.5",
                    task.evaluations[alias]?.decision === "may_replace"
                      ? "bg-muted/40"
                      : "border-destructive/25 bg-destructive/5 text-destructive",
                  )}
                >
                  {evaluationText(task, alias)}
                </p>
                {chosen?.allowed === false && (
                  <p className="rounded-lg border border-destructive/25 bg-destructive/5 px-3 py-2.5 text-destructive">
                    The worker's key may not call {alias} yet: its calls will fail until it is allowed (runbook
                    12.2).
                  </p>
                )}
                <p className="text-muted-foreground">
                  What was already judged keeps its verdicts. The change is recorded and marked on the history.
                </p>
              </div>
              <DialogFooter>
                <Button variant="outline" onClick={() => setConfirming(null)}>
                  Cancel
                </Button>
                <Button disabled={change.isPending} onClick={confirmModel}>
                  Change the model
                </Button>
              </DialogFooter>
            </>
          ) : (
            <>
              <DialogHeader>
                <DialogTitle>{task.paused ? "Resume this task?" : "Pause this task?"}</DialogTitle>
                <DialogDescription>
                  {task.paused
                    ? "Its calls are sent again from the next run, and what waited is taken up."
                    : "Nothing is sent for it, for anyone, until it is resumed. What it is for waits; nothing is lost."}
                </DialogDescription>
              </DialogHeader>
              <DialogFooter>
                <Button variant="outline" onClick={() => setConfirming(null)}>
                  Cancel
                </Button>
                <Button
                  disabled={change.isPending}
                  onClick={() =>
                    change.mutate({ task: task.name, paused: !task.paused }, { onSuccess: () => setConfirming(null) })
                  }
                >
                  {task.paused ? "Resume" : "Pause"}
                </Button>
              </DialogFooter>
            </>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
