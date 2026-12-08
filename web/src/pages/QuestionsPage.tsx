import {
  ArrowDownIcon,
  ArrowUpIcon,
  CheckIcon,
  CircleAlertIcon,
  CopyIcon,
  SparklesIcon,
  Trash2Icon,
} from "lucide-react";
import { type FormEvent, useState } from "react";
import { useParams } from "react-router";

import { useApplication } from "@/api/applications";
import {
  type ApplicationForm,
  type FieldType,
  type FormQuestion,
  type Topic,
  useAddQuestion,
  useApplicationForm,
  useChangeQuestion,
  useDeleteQuestion,
  useDraftAnswers,
  useKeepAnswer,
  usePasteForm,
} from "@/api/forms";
import { useCanWrite } from "@/auth/user";
import { Page, PageHeader, Section } from "@/components/layout/Page";
import { Callout, ErrorAlert, FormError, PageLoading } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { Textarea } from "@/components/ui/textarea";
import { LEVEL_LABELS, LINE_PROBLEMS } from "@/lib/cv";
import {
  ANSWER_FROM_LABELS,
  ANSWER_PROBLEMS,
  FIELD_TYPE_LABELS,
  FORM_OUTCOMES,
  TOPIC_ANSWERED_BY,
  TOPIC_LABELS,
  TOPIC_ORDER,
} from "@/lib/forms";
import { cn } from "@/lib/utils";

const FIELD_TYPES = Object.keys(FIELD_TYPE_LABELS) as FieldType[];

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <Button
      size="sm"
      variant="outline"
      disabled={!text}
      onClick={() =>
        void navigator.clipboard.writeText(text).then(() => {
          setCopied(true);
          setTimeout(() => setCopied(false), 1500);
        })
      }
    >
      {copied ? <CheckIcon aria-hidden="true" /> : <CopyIcon aria-hidden="true" />}
      {copied ? "Copied" : "Copy"}
    </Button>
  );
}

function PasteForm({ applicationId, busy }: { applicationId: number; busy: boolean }) {
  const paste = usePasteForm(applicationId);
  const [text, setText] = useState("");

  function submit(event: FormEvent) {
    event.preventDefault();
    paste.mutate(text, { onSuccess: () => setText("") });
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-2">
      <Label htmlFor="form-paste">Paste the form</Label>
      <p className="text-xs leading-relaxed text-muted-foreground">
        On the form&apos;s page, select everything (⌘A or Ctrl+A), copy it and paste it here. Nothing is fetched from
        the page: one call lists the questions, and only those your paste holds word for word are added. A form on
        two pages takes two pastes.
      </p>
      <Textarea
        id="form-paste"
        rows={6}
        maxLength={50000}
        value={text}
        onChange={(event) => setText(event.target.value)}
      />
      {paste.isError && <FormError>{paste.error.message}</FormError>}
      <div>
        <Button type="submit" variant="outline" disabled={!text.trim() || busy || paste.isPending}>
          Find the questions
        </Button>
      </div>
    </form>
  );
}

function AddByHand({ applicationId }: { applicationId: number }) {
  const add = useAddQuestion(applicationId);
  const [label, setLabel] = useState("");
  const [fieldType, setFieldType] = useState<FieldType>("paragraph");
  const [options, setOptions] = useState("");
  const [limit, setLimit] = useState("");
  const [required, setRequired] = useState(false);

  function submit(event: FormEvent) {
    event.preventDefault();
    add.mutate(
      {
        label,
        hint: "",
        field_type: fieldType,
        options: fieldType === "choice" ? options.split("\n").map((option) => option.trim()).filter(Boolean) : [],
        max_chars: limit ? Number(limit) : null,
        required,
      },
      {
        onSuccess: () => {
          setLabel("");
          setOptions("");
          setLimit("");
          setRequired(false);
        },
      },
    );
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-3">
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="question-label">Add a question by hand</Label>
        <Input
          id="question-label"
          maxLength={1000}
          placeholder="The question, as the form asks it"
          value={label}
          onChange={(event) => setLabel(event.target.value)}
        />
      </div>
      <div className="flex flex-wrap items-end gap-3">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="question-type" className="text-xs">
            Kind of field
          </Label>
          <NativeSelect
            id="question-type"
            value={fieldType}
            onChange={(event) => setFieldType(event.target.value as FieldType)}
          >
            {FIELD_TYPES.map((value) => (
              <NativeSelectOption key={value} value={value}>
                {FIELD_TYPE_LABELS[value]}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="question-limit" className="text-xs">
            Character limit
          </Label>
          <Input
            id="question-limit"
            type="number"
            min={1}
            className="w-32"
            value={limit}
            onChange={(event) => setLimit(event.target.value)}
          />
        </div>
        <div className="flex h-8 items-center gap-2">
          <Checkbox
            id="question-required"
            checked={required}
            onCheckedChange={(value) => setRequired(value === true)}
          />
          <Label htmlFor="question-required" className="font-normal">
            Required
          </Label>
        </div>
      </div>
      {fieldType === "choice" && (
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="question-options" className="text-xs">
            Options, one per line
          </Label>
          <Textarea
            id="question-options"
            rows={3}
            value={options}
            onChange={(event) => setOptions(event.target.value)}
          />
        </div>
      )}
      {add.isError && <FormError>{add.error.message}</FormError>}
      <div>
        <Button type="submit" variant="outline" disabled={!label.trim() || add.isPending}>
          Add the question
        </Button>
      </div>
    </form>
  );
}

function Dropped({ form, applicationId }: { form: ApplicationForm; applicationId: number }) {
  const add = useAddQuestion(applicationId);
  if (form.dropped.length === 0) return null;
  return (
    <Callout tone="warning" icon={CircleAlertIcon}>
      <p>The model read these from your paste, but your paste does not hold them word for word, so they were not added:</p>
      <ul className="flex flex-col gap-2">
        {form.dropped.map((label) => (
          <li key={label} className="flex flex-wrap items-center gap-2">
            {/* The model's reading of the employer's words: text, never markup. */}
            <span className="break-words">“{label}”</span>
            <Button size="xs" variant="outline" disabled={add.isPending} onClick={() => add.mutate({ label, hint: "", field_type: "paragraph", required: false })}>
              Add it anyway
            </Button>
          </li>
        ))}
      </ul>
    </Callout>
  );
}

function DraftBar({ form, applicationId }: { form: ApplicationForm; applicationId: number }) {
  const draft = useDraftAnswers(applicationId);
  const [language, setLanguage] = useState<"en" | "fr">(form.language === "fr" ? "fr" : "en");
  const [note, setNote] = useState("");
  return (
    <Section
      title="Answers"
      description="Code fills what your facts and saved answers say, at once. One call to the writer drafts the rest from your bullets. An answer you wrote or marked as entered is never replaced."
    >
      <div className="flex flex-col gap-3 text-sm">
        <div className="flex flex-wrap items-end gap-3">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="draft-language" className="text-xs">
              Language
            </Label>
            <NativeSelect
              id="draft-language"
              value={language}
              onChange={(event) => setLanguage(event.target.value === "fr" ? "fr" : "en")}
            >
              <NativeSelectOption value="en">English</NativeSelectOption>
              <NativeSelectOption value="fr">French</NativeSelectOption>
            </NativeSelect>
          </div>
          <div className="flex min-w-48 flex-1 flex-col gap-1.5">
            <Label htmlFor="draft-note" className="text-xs">
              A note for the writer (optional)
            </Label>
            <Input
              id="draft-note"
              maxLength={300}
              placeholder="Shorter; mention the migration project"
              value={note}
              onChange={(event) => setNote(event.target.value)}
            />
          </div>
          <Button disabled={Boolean(form.job) || draft.isPending} onClick={() => draft.mutate({ language, note })}>
            <SparklesIcon aria-hidden="true" />
            Draft the answers
          </Button>
        </div>
        {draft.isError && <FormError>{draft.error.message}</FormError>}
      </div>
    </Section>
  );
}

function Problems({ question }: { question: FormQuestion }) {
  if (question.flags.length === 0 && question.problems.length === 0) return null;
  return (
    <ul className="flex flex-col gap-2 rounded-lg border border-warning/30 bg-warning/5 p-3 text-xs dark:bg-warning/10">
      {question.problems.map((problem) => (
        <li key={problem} className="flex items-start gap-1.5 text-destructive">
          <CircleAlertIcon className="mt-px size-3.5 shrink-0" aria-hidden="true" />
          {ANSWER_PROBLEMS[problem] ?? problem}
        </li>
      ))}
      {question.flags.map((flag) => (
        <li key={flag.sentence} className="flex flex-col gap-1">
          {/* The draft's words: rendered as text. */}
          <span className="border-l-2 border-warning/60 pl-2 leading-relaxed break-words">“{flag.sentence}”</span>
          <span className="flex items-start gap-1.5 pl-2.5 text-destructive">
            <CircleAlertIcon className="mt-px size-3.5 shrink-0" aria-hidden="true" />
            {flag.problems.map((problem) => LINE_PROBLEMS[problem] ?? problem).join(" ")}
          </span>
        </li>
      ))}
    </ul>
  );
}

function AnswerEditor({
  question,
  applicationId,
  busy,
}: {
  question: FormQuestion;
  applicationId: number;
  busy: boolean;
}) {
  const change = useChangeQuestion(applicationId);
  const keep = useKeepAnswer(applicationId);
  const draft = useDraftAnswers(applicationId);
  const [text, setText] = useState(question.answer);
  const [acknowledged, setAcknowledged] = useState(false);
  const unsaved = text !== question.answer;
  const entered = question.used_at !== null;
  const flagged = question.flags.length > 0 || question.problems.length > 0;
  const id = `answer-${question.id}`;
  const error = change.error ?? keep.error ?? draft.error;

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={id} className="sr-only">
          Answer to question {question.position + 1}
        </Label>
        <Textarea
          id={id}
          rows={question.field_type === "paragraph" ? 5 : 2}
          maxLength={6000}
          disabled={entered}
          value={text}
          onChange={(event) => setText(event.target.value)}
        />
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
          <span>
            {question.answer_from && !unsaved ? (ANSWER_FROM_LABELS[question.answer_from] ?? "") : unsaved ? "Not saved" : ""}
          </span>
          <span
            className={cn(
              "tabular-nums",
              question.max_chars !== null && text.length > question.max_chars && "font-medium text-destructive",
            )}
          >
            {text.length}
            {question.max_chars !== null && ` / ${question.max_chars}`} characters
          </span>
        </div>
      </div>
      {question.note && <p className="text-xs leading-relaxed text-muted-foreground">{question.note}</p>}
      {!unsaved && <Problems question={question} />}
      {question.cited.length > 0 && (
        <details className="text-xs text-muted-foreground">
          <summary className="cursor-pointer">Rests on {question.cited.length} of your bullets</summary>
          <ul className="mt-2 flex flex-col gap-1.5 leading-relaxed">
            {question.cited.map((source) => (
              <li key={source.id} className="break-words">
                {LEVEL_LABELS[source.evidence_level] ?? source.evidence_level}: {source.text}
              </li>
            ))}
          </ul>
        </details>
      )}
      {!entered &&
        question.similar.map((answer) => (
          <div key={answer.id} className="flex flex-col gap-1.5 rounded-lg bg-muted/60 p-3 text-xs dark:bg-muted/40">
            <span className="text-muted-foreground">Your saved answer to “{answer.question}”</span>
            <p className="leading-relaxed break-words whitespace-pre-wrap">{answer.text}</p>
            <div>
              <Button
                size="xs"
                variant="outline"
                disabled={change.isPending}
                onClick={() =>
                  change.mutate({ id: question.id, body: { answer: answer.text } }, { onSuccess: () => setText(answer.text) })
                }
              >
                Use this
              </Button>
            </div>
          </div>
        ))}
      {flagged && !unsaved && !entered && (
        <div className="flex items-start gap-2.5">
          <Checkbox
            id={`${id}-acknowledged`}
            className="mt-0.5"
            checked={acknowledged}
            onCheckedChange={(value) => setAcknowledged(value === true)}
          />
          <Label htmlFor={`${id}-acknowledged`} className="leading-snug font-normal">
            I have read what is flagged and stand by this answer as written.
          </Label>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <CopyButton text={text} />
        {!entered && unsaved && (
          <Button
            size="sm"
            variant="outline"
            disabled={change.isPending}
            onClick={() => change.mutate({ id: question.id, body: { answer: text } })}
          >
            Save and check
          </Button>
        )}
        {!entered && question.drafted && (
          <Button
            size="sm"
            variant="ghost"
            disabled={busy || draft.isPending}
            onClick={() => draft.mutate({ question_ids: [question.id] })}
          >
            Draft this one again
          </Button>
        )}
        {!unsaved && question.answer && (
          <Button
            size="sm"
            variant="ghost"
            disabled={keep.isPending || (flagged && !acknowledged)}
            onClick={() => keep.mutate({ id: question.id, acknowledged })}
          >
            {keep.isSuccess ? "Kept in your answers" : "Keep in my answers"}
          </Button>
        )}
        <Button
          size="sm"
          variant={entered ? "secondary" : "ghost"}
          className="ml-auto"
          disabled={unsaved || change.isPending}
          onClick={() => change.mutate({ id: question.id, body: { used: !entered } })}
        >
          {entered ? (
            <>
              <CheckIcon aria-hidden="true" /> Entered on the form
            </>
          ) : (
            "Mark as entered"
          )}
        </Button>
      </div>
      {error && <FormError>{error.message}</FormError>}
    </div>
  );
}

function QuestionCard({
  question,
  applicationId,
  canWrite,
  busy,
  first,
  last,
}: {
  question: FormQuestion;
  applicationId: number;
  canWrite: boolean;
  busy: boolean;
  first: boolean;
  last: boolean;
}) {
  const change = useChangeQuestion(applicationId);
  const remove = useDeleteQuestion(applicationId);
  const facts = [
    FIELD_TYPE_LABELS[question.field_type],
    question.required ? "required" : "",
    question.max_chars !== null ? `at most ${question.max_chars} characters` : "",
  ].filter(Boolean);

  return (
    <Card>
      <CardContent className="flex flex-col gap-4 text-sm">
        <div className="flex items-start gap-3">
          <span className="mt-0.5 text-xs font-medium text-muted-foreground tabular-nums">
            {question.position + 1}.
          </span>
          <div className="flex min-w-0 flex-1 flex-col gap-1">
            {/* The employer's words: rendered as text. */}
            <h2 className="font-medium leading-snug break-words whitespace-pre-wrap">{question.label}</h2>
            {question.hint && (
              <p className="text-xs leading-relaxed break-words whitespace-pre-wrap text-muted-foreground">
                {question.hint}
              </p>
            )}
            <p className="text-xs text-muted-foreground">{facts.join(" · ")}</p>
            {question.options.length > 0 && (
              <p className="text-xs break-words text-muted-foreground">Options: {question.options.join(" | ")}</p>
            )}
          </div>
          {canWrite && (
            <div className="flex shrink-0 items-center">
              <Button
                variant="ghost"
                size="icon-xs"
                aria-label="Move up"
                disabled={first || change.isPending}
                onClick={() => change.mutate({ id: question.id, body: { move: "up" } })}
              >
                <ArrowUpIcon />
              </Button>
              <Button
                variant="ghost"
                size="icon-xs"
                aria-label="Move down"
                disabled={last || change.isPending}
                onClick={() => change.mutate({ id: question.id, body: { move: "down" } })}
              >
                <ArrowDownIcon />
              </Button>
              <Button
                variant="ghost"
                size="icon-xs"
                className="text-muted-foreground hover:text-destructive"
                aria-label="Remove the question"
                disabled={remove.isPending}
                onClick={() => remove.mutate(question.id)}
              >
                <Trash2Icon />
              </Button>
            </div>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <Label htmlFor={`topic-${question.id}`} className="text-xs text-muted-foreground">
            Topic
          </Label>
          {canWrite ? (
            <NativeSelect
              id={`topic-${question.id}`}
              size="sm"
              value={question.topic}
              disabled={change.isPending || question.used_at !== null}
              onChange={(event) =>
                change.mutate({ id: question.id, body: { topic: event.target.value as Topic } })
              }
            >
              {TOPIC_ORDER.map((topic) => (
                <NativeSelectOption key={topic} value={topic}>
                  {TOPIC_LABELS[topic]}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          ) : (
            <span id={`topic-${question.id}`}>{TOPIC_LABELS[question.topic]}</span>
          )}
          <span className="text-muted-foreground">{TOPIC_ANSWERED_BY[question.topic]}</span>
        </div>
        {question.topic === "demographic" ? (
          <p className="rounded-lg bg-muted/60 px-3 py-2.5 text-xs leading-relaxed dark:bg-muted/40">{question.note}</p>
        ) : canWrite ? (
          <AnswerEditor key={`${question.answer}|${question.used_at ?? ""}`} question={question} applicationId={applicationId} busy={busy} />
        ) : (
          <div className="flex flex-col gap-2">
            {question.answer && (
              <p className="leading-relaxed break-words whitespace-pre-wrap">{question.answer}</p>
            )}
            {question.note && <p className="text-xs text-muted-foreground">{question.note}</p>}
          </div>
        )}
        {change.isError && <FormError>{change.error.message}</FormError>}
      </CardContent>
    </Card>
  );
}

export function QuestionsPage() {
  const params = useParams();
  const applicationId = Number(params.id);
  const application = useApplication(applicationId);
  const query = useApplicationForm(applicationId);
  const canWrite = useCanWrite();

  if (query.isPending) return <PageLoading />;
  if (query.isError) {
    return (
      <Page width="narrow">
        <ErrorAlert>{query.error.message}</ErrorAlert>
      </Page>
    );
  }
  const form = query.data;
  const busy = Boolean(form.job);
  const count = form.questions.length;

  return (
    <Page width="narrow">
      <PageHeader
        back={{ to: `/applications/${applicationId}`, label: "The application" }}
        title="Application questions"
        description={
          <p>
            {application.data ? `${application.data.company_name}, ${application.data.role_title}. ` : ""}
            The questions the employer&apos;s form asks besides your CV. Code answers what your application facts
            say, the writer drafts the rest from your bullets, and you copy each answer into the form.
          </p>
        }
      />
      {form.job === "reading" && (
        <Callout role="status" tone="info" busy>
          Reading the questions out of your paste…
        </Callout>
      )}
      {form.job === "drafting" && (
        <Callout role="status" tone="info" busy>
          The writer is drafting the answers. This takes up to a minute or two.
        </Callout>
      )}
      {form.outcome && (
        <Callout role="status" tone="info">
          {FORM_OUTCOMES[form.outcome] ?? "Nothing came of the last request: carry on by hand."}
        </Callout>
      )}
      {canWrite && <Dropped form={form} applicationId={applicationId} />}
      {canWrite && (
        <Section title="The form's questions">
          <div className="flex flex-col gap-6 text-sm">
            <PasteForm applicationId={applicationId} busy={busy} />
            <div className="border-t pt-5">
              <AddByHand applicationId={applicationId} />
            </div>
          </div>
        </Section>
      )}
      {count === 0 && !canWrite && <p className="text-sm text-muted-foreground">No questions yet.</p>}
      {count > 0 && canWrite && <DraftBar key={form.language} form={form} applicationId={applicationId} />}
      {form.questions.map((question, index) => (
        <QuestionCard
          key={question.id}
          question={question}
          applicationId={applicationId}
          canWrite={canWrite}
          busy={busy}
          first={index === 0}
          last={index === count - 1}
        />
      ))}
    </Page>
  );
}
