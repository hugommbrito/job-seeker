import { CheckIcon, CopyIcon } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { type Answer, useAnswers } from "@/api/help";
import { Button } from "@/components/ui/button";
import { ANSWER_KINDS } from "@/lib/cv";

function CopyButton({ answer }: { answer: Answer }) {
  const [copied, setCopied] = useState(false);
  return (
    <Button
      size="sm"
      variant="ghost"
      className="shrink-0 text-muted-foreground"
      onClick={() =>
        void navigator.clipboard.writeText(answer.text).then(() => {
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

/** The person's screening answers, the posting's language first, to copy into a form. */
export function AnswersCard({ language }: { language: string }) {
  const answers = useAnswers();
  if (!answers.isSuccess) return null;
  const sorted = [...answers.data].sort(
    (a, b) => Number(b.language === language) - Number(a.language === language),
  );
  return (
    <div className="flex flex-col gap-3 text-sm">
      {sorted.length === 0 && (
        <p className="text-muted-foreground">
          None yet. Keep your replies to the usual questions under{" "}
          <Link to="/settings" className="link">
            Settings → Screening answers
          </Link>
          .
        </p>
      )}
      {sorted.length > 0 && (
        <ul className="flex flex-col divide-y">
          {sorted.map((answer) => (
            <li key={answer.id} className="flex items-start justify-between gap-3 py-3 first:pt-0 last:pb-0">
              <div className="flex min-w-0 flex-col gap-1">
                <p className="text-xs font-medium text-muted-foreground">
                  {answer.question || ANSWER_KINDS[answer.kind]}
                </p>
                <p className="leading-relaxed break-words whitespace-pre-wrap">{answer.text}</p>
              </div>
              <CopyButton answer={answer} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
