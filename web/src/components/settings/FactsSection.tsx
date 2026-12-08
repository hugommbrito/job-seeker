import { PlusIcon, Trash2Icon } from "lucide-react";
import { type FormEvent, useState } from "react";

import { type Facts, useFacts, useSaveFacts } from "@/api/forms";
import { ErrorAlert, FormError, Loading } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";

type Salary = NonNullable<Facts["salaries"]>[number];
type WorkRight = NonNullable<Facts["work_rights"]>[number];

const PERIODS: Record<string, string> = { year: "per year", month: "per month", hour: "per hour" };
const STATUSES: Record<string, string> = {
  citizen: "Citizen",
  permanent_resident: "Permanent resident",
  work_permit: "Work permit",
  none: "Not authorised",
};
const RELOCATION: Record<string, string> = { "": "Not said", yes: "Yes", no: "No", depends: "It depends" };

/** A figure as the form edits it: amounts stay text until they are sent. */
interface SalaryRow {
  currency: string;
  period: Salary["period"];
  amount: string;
  up_to: string;
}

function rowOf(salary: Salary): SalaryRow {
  return {
    currency: salary.currency ?? "CAD",
    period: salary.period ?? "year",
    amount: String(salary.amount),
    up_to: salary.up_to ? String(salary.up_to) : "",
  };
}

function FactsForm({ facts }: { facts: Facts }) {
  const save = useSaveFacts();
  const [residence, setResidence] = useState(facts.residence ?? "");
  const [relocation, setRelocation] = useState<Facts["relocation"]>(facts.relocation ?? "");
  const [relocationNote, setRelocationNote] = useState(facts.relocation_note ?? "");
  const [start, setStart] = useState(facts.start ?? "");
  const [salaries, setSalaries] = useState<SalaryRow[]>((facts.salaries ?? []).map(rowOf));
  const [rights, setRights] = useState<WorkRight[]>(facts.work_rights ?? []);

  function submit(event: FormEvent) {
    event.preventDefault();
    save.mutate({
      residence,
      relocation,
      relocation_note: relocationNote,
      start,
      salaries: salaries
        .filter((row) => row.amount)
        .map((row) => ({
          currency: row.currency,
          period: row.period,
          amount: Number(row.amount),
          up_to: row.up_to ? Number(row.up_to) : null,
        })),
      work_rights: rights.filter((right) => right.country.trim()),
    });
  }

  function setSalary(index: number, change: Partial<SalaryRow>) {
    setSalaries(salaries.map((row, i) => (i === index ? { ...row, ...change } : row)));
  }

  function setRight(index: number, change: Partial<WorkRight>) {
    setRights(rights.map((right, i) => (i === index ? { ...right, ...change } : right)));
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-5 text-sm">
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="facts-residence">Where you live, or will live for this work</Label>
          <Input
            id="facts-residence"
            maxLength={120}
            placeholder="City, province, country"
            value={residence}
            onChange={(event) => setResidence(event.target.value)}
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="facts-start">When you can start</Label>
          <Input
            id="facts-start"
            maxLength={200}
            placeholder="Two weeks after an offer"
            value={start}
            onChange={(event) => setStart(event.target.value)}
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="facts-relocation">Would you relocate?</Label>
          <NativeSelect
            id="facts-relocation"
            className="w-full"
            value={relocation}
            onChange={(event) => setRelocation(event.target.value as Facts["relocation"])}
          >
            {Object.entries(RELOCATION).map(([value, label]) => (
              <NativeSelectOption key={value} value={value}>
                {label}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="facts-relocation-note">About relocating (optional)</Label>
          <Input
            id="facts-relocation-note"
            maxLength={300}
            value={relocationNote}
            onChange={(event) => setRelocationNote(event.target.value)}
          />
        </div>
      </div>

      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 font-medium">Salary you ask for</legend>
        <p className="text-xs text-muted-foreground">
          One figure per currency and period. A form that asks in another currency is left for you: amounts are never
          converted.
        </p>
        {salaries.map((row, index) => (
          <div key={index} className="flex flex-wrap items-end gap-2">
            <Input
              aria-label={`Currency of figure ${index + 1}`}
              className="w-20 uppercase"
              maxLength={3}
              value={row.currency}
              onChange={(event) => setSalary(index, { currency: event.target.value.toUpperCase() })}
            />
            <Input
              aria-label={`Amount of figure ${index + 1}`}
              type="number"
              min={1}
              className="w-32"
              value={row.amount}
              onChange={(event) => setSalary(index, { amount: event.target.value })}
            />
            <Input
              aria-label={`Up to (optional) for figure ${index + 1}`}
              type="number"
              min={1}
              className="w-32"
              placeholder="Up to"
              value={row.up_to}
              onChange={(event) => setSalary(index, { up_to: event.target.value })}
            />
            <NativeSelect
              aria-label={`Period of figure ${index + 1}`}
              value={row.period}
              onChange={(event) => setSalary(index, { period: event.target.value as SalaryRow["period"] })}
            >
              {Object.entries(PERIODS).map(([value, label]) => (
                <NativeSelectOption key={value} value={value}>
                  {label}
                </NativeSelectOption>
              ))}
            </NativeSelect>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              aria-label={`Remove figure ${index + 1}`}
              onClick={() => setSalaries(salaries.filter((_, i) => i !== index))}
            >
              <Trash2Icon />
            </Button>
          </div>
        ))}
        <div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={salaries.length >= 6}
            onClick={() => setSalaries([...salaries, { currency: "CAD", period: "year", amount: "", up_to: "" }])}
          >
            <PlusIcon aria-hidden="true" /> Add a figure
          </Button>
        </div>
      </fieldset>

      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 font-medium">Where you may work</legend>
        <p className="text-xs text-muted-foreground">
          A question about a country answers from its row; one that names none uses your only row, if you have one.
        </p>
        {rights.map((right, index) => (
          <div key={index} className="flex flex-wrap items-center gap-2">
            <Input
              aria-label={`Country ${index + 1}`}
              className="w-44"
              maxLength={60}
              placeholder="Canada"
              value={right.country}
              onChange={(event) => setRight(index, { country: event.target.value })}
            />
            <NativeSelect
              aria-label={`Status in country ${index + 1}`}
              value={right.status}
              onChange={(event) => setRight(index, { status: event.target.value as WorkRight["status"] })}
            >
              {Object.entries(STATUSES).map(([value, label]) => (
                <NativeSelectOption key={value} value={value}>
                  {label}
                </NativeSelectOption>
              ))}
            </NativeSelect>
            <div className="flex items-center gap-2">
              <Checkbox
                id={`facts-sponsorship-${index}`}
                checked={right.needs_sponsorship ?? false}
                onCheckedChange={(value) => setRight(index, { needs_sponsorship: value === true })}
              />
              <Label htmlFor={`facts-sponsorship-${index}`} className="font-normal">
                Needs sponsorship
              </Label>
            </div>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              aria-label={`Remove country ${index + 1}`}
              onClick={() => setRights(rights.filter((_, i) => i !== index))}
            >
              <Trash2Icon />
            </Button>
          </div>
        ))}
        <div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={rights.length >= 6}
            onClick={() => setRights([...rights, { country: "", status: "citizen", needs_sponsorship: false }])}
          >
            <PlusIcon aria-hidden="true" /> Add a country
          </Button>
        </div>
      </fieldset>

      {save.isError && <FormError>{save.error.message}</FormError>}
      <div>
        <Button type="submit" disabled={save.isPending}>
          {save.isSuccess ? "Saved" : "Save"}
        </Button>
      </div>
    </form>
  );
}

/** What every application form asks the same way, answered from here by code, never guessed. */
export function FactsSection() {
  const facts = useFacts();
  if (facts.isPending) return <Loading />;
  if (facts.isError) return <ErrorAlert>{facts.error.message}</ErrorAlert>;
  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm text-muted-foreground">
        What forms ask about your circumstances. Code answers those questions from here; what is missing is left for
        you, never guessed. Links come from your CV details.
      </p>
      <FactsForm facts={facts.data} />
    </div>
  );
}
