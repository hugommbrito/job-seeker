import { CircleCheckIcon } from "lucide-react";
import { useState } from "react";

import { useRejudge, useRejudgePreview } from "@/api/ai";
import { FormError, Loading } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { usd } from "@/lib/ai";

/** Judging again, with the model set now and the present instructions, the postings another model
 * or earlier instructions judged (ADR 0067). Never by accident: the count and the cost are shown
 * and must be agreed to, and a count that moved is refused. */
export function RejudgeCard() {
  const preview = useRejudgePreview(true);
  const rejudge = useRejudge();
  const [open, setOpen] = useState(false);
  const [agreed, setAgreed] = useState(false);
  const data = preview.data;

  if (!data) {
    return preview.isError ? <FormError>{preview.error.message}</FormError> : <Loading>Counting…</Loading>;
  }
  if (rejudge.isSuccess) {
    return (
      <p className="flex items-start gap-2 text-sm">
        <CircleCheckIcon className="mt-0.5 size-4 shrink-0 text-success" aria-hidden="true" />
        {rejudge.data.queued} posting(s) put back in line. They keep their score until judged again, a few a day.
      </p>
    );
  }
  if (data.postings === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        Every judged posting was judged by {data.model} with the present instructions.
      </p>
    );
  }
  const cost = data.estimated_cost_usd === null ? "an amount not yet known" : `about ${usd(data.estimated_cost_usd)}`;

  return (
    <div className="flex flex-col gap-3 text-sm">
      <p className="leading-relaxed">
        {data.postings} judged posting(s) got their verdicts from another model than {data.model}
        {data.older_instructions > 0 && `, or from earlier instructions to the judge (${data.older_instructions} of them)`}.
        Judging them again would cost {cost}
        {data.days !== null && `, over about ${data.days} day(s) at your daily number`}.
      </p>
      <Button variant="outline" className="w-fit" onClick={() => setOpen(true)}>
        Judge them again…
      </Button>
      <Dialog
        open={open}
        onOpenChange={(next) => {
          setOpen(next);
          setAgreed(false);
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Judge {data.postings} posting(s) again?</DialogTitle>
            <DialogDescription>
              With {data.model} and the present instructions. Each keeps its present score until its turn comes,
              in the usual line and within your daily number.
            </DialogDescription>
          </DialogHeader>
          <div className="flex items-start gap-2.5 rounded-lg border bg-muted/40 p-3 text-sm">
            <Checkbox id="rejudge-agree" className="mt-0.5" checked={agreed} onCheckedChange={(value) => setAgreed(value === true)} />
            <Label htmlFor="rejudge-agree" className="leading-relaxed font-normal">
              I understand this spends {cost} of the model budget.
            </Label>
          </div>
          {rejudge.isError && <FormError>{rejudge.error.message}</FormError>}
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button
              disabled={!agreed || rejudge.isPending}
              onClick={() => rejudge.mutate(data.postings, { onSuccess: () => setOpen(false) })}
            >
              Judge {data.postings} again
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
