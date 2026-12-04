import { PencilIcon, PlusIcon } from "lucide-react";
import { type FormEvent, useState } from "react";

import {
  type Answer,
  type AnswerInput,
  type AnswerKind,
  useAddAnswer,
  useAnswers,
  useChangeAnswer,
  useDeleteAnswer,
} from "@/api/help";
import { ErrorAlert, FormError } from "@/components/layout/States";
import { INSET } from "@/components/settings/Sections";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { Textarea } from "@/components/ui/textarea";
import { ANSWER_KINDS } from "@/lib/cv";
import { cn } from "@/lib/utils";

const BLANK: AnswerInput = { kind: "salary", question: "", text: "", language: "en" };

function AnswerForm({
  formId,
  initial,
  pending,
  error,
  submitLabel,
  onSubmit,
  onCancel,
}: {
  formId: string;
  initial: AnswerInput;
  pending: boolean;
  error: Error | null;
  submitLabel: string;
  onSubmit: (input: AnswerInput) => void;
  onCancel?: () => void;
}) {
  const [draft, setDraft] = useState<AnswerInput>(initial);
  function submit(event: FormEvent) {
    event.preventDefault();
    onSubmit(draft);
  }
  return (
    <form id={formId} onSubmit={submit} className={cn("flex flex-col gap-4 p-4", INSET)}>
      <div className="grid gap-4 sm:grid-cols-3">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${formId}-kind`}>Question</Label>
          <NativeSelect
            id={`${formId}-kind`}
            className="w-full"
            value={draft.kind}
            onChange={(event) => setDraft({ ...draft, kind: event.target.value as AnswerKind })}
          >
            {Object.entries(ANSWER_KINDS).map(([kind, label]) => (
              <NativeSelectOption key={kind} value={kind}>
                {label}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${formId}-language`}>Language</Label>
          <NativeSelect
            id={`${formId}-language`}
            className="w-full"
            value={draft.language}
            onChange={(event) => setDraft({ ...draft, language: event.target.value as "en" | "fr" })}
          >
            <NativeSelectOption value="en">English</NativeSelectOption>
            <NativeSelectOption value="fr">French</NativeSelectOption>
          </NativeSelect>
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${formId}-question`}>As the form asks it</Label>
          <Input
            id={`${formId}-question`}
            value={draft.question ?? ""}
            onChange={(event) => setDraft({ ...draft, question: event.target.value })}
          />
        </div>
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${formId}-text`}>Your answer</Label>
        <Textarea
          id={`${formId}-text`}
          rows={3}
          value={draft.text}
          onChange={(event) => setDraft({ ...draft, text: event.target.value })}
        />
      </div>
      {error && <FormError>{error.message}</FormError>}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" disabled={pending || !draft.text.trim()}>
          {submitLabel}
        </Button>
        {onCancel && (
          <Button type="button" variant="ghost" onClick={onCancel}>
            Cancel
          </Button>
        )}
      </div>
    </form>
  );
}

function AnswerRow({ answer }: { answer: Answer }) {
  const change = useChangeAnswer();
  const remove = useDeleteAnswer();
  const [editing, setEditing] = useState(false);
  if (editing) {
    return (
      <li>
        <AnswerForm
          formId={`answer-${answer.id}`}
          initial={{ kind: answer.kind, question: answer.question, text: answer.text, language: answer.language as "en" | "fr" }}
          pending={change.isPending}
          error={change.error}
          submitLabel="Save"
          onSubmit={(body) => change.mutate({ id: answer.id, body }, { onSuccess: () => setEditing(false) })}
          onCancel={() => setEditing(false)}
        />
      </li>
    );
  }
  return (
    <li className={cn("flex flex-col gap-2 px-3 py-3 sm:flex-row sm:items-start sm:justify-between sm:gap-3", INSET)}>
      <div className="flex min-w-0 flex-col gap-1">
        <p className="font-medium break-words">
          {ANSWER_KINDS[answer.kind]}
          {answer.question && <span className="font-normal text-muted-foreground"> · {answer.question}</span>}
          <span className="font-normal text-muted-foreground"> · {answer.language === "fr" ? "French" : "English"}</span>
        </p>
        <p className="whitespace-pre-wrap break-words">{answer.text}</p>
      </div>
      <div className="-ml-2 flex shrink-0 gap-1 sm:ml-0">
        <Button size="sm" variant="ghost" className="text-muted-foreground" onClick={() => setEditing(true)}>
          <PencilIcon aria-hidden="true" />
          Edit
        </Button>
        <Button
          size="sm"
          variant="ghost"
          className="text-muted-foreground hover:text-destructive"
          disabled={remove.isPending}
          onClick={() => remove.mutate(answer.id)}
        >
          Remove
        </Button>
      </div>
    </li>
  );
}

export function AnswersSection() {
  const answers = useAnswers();
  const add = useAddAnswer();
  const [adding, setAdding] = useState(false);

  return (
    <div className="flex flex-col gap-4 text-sm">
      <p className="text-muted-foreground">
        Your replies to what application forms ask, in your words, ready to copy from each
        application: salary expectation, why the company, availability, work authorisation.
      </p>
      {answers.isError && <ErrorAlert>{answers.error.message}</ErrorAlert>}
      <ul className="flex flex-col gap-2 empty:hidden">
        {answers.data?.map((answer) => (
          <AnswerRow key={answer.id} answer={answer} />
        ))}
      </ul>
      {adding ? (
        <AnswerForm
          formId="answer-new"
          initial={BLANK}
          pending={add.isPending}
          error={add.error}
          submitLabel="Add the answer"
          onSubmit={(body) => add.mutate(body, { onSuccess: () => setAdding(false) })}
          onCancel={() => setAdding(false)}
        />
      ) : (
        <div>
          <Button variant="outline" onClick={() => setAdding(true)}>
            <PlusIcon aria-hidden="true" />
            Add an answer
          </Button>
        </div>
      )}
    </div>
  );
}
