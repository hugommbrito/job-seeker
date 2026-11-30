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
      onClick={() =>
        void navigator.clipboard.writeText(answer.text).then(() => {
          setCopied(true);
          setTimeout(() => setCopied(false), 1500);
        })
      }
    >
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
    <div className="flex flex-col gap-2 text-sm">
      {sorted.length === 0 && (
        <p className="text-muted-foreground">
          None yet. Keep your replies to the usual questions under{" "}
          <Link to="/settings" className="underline">
            Settings → Screening answers
          </Link>
          .
        </p>
      )}
      <ul className="flex flex-col gap-2">
        {sorted.map((answer) => (
          <li key={answer.id} className="flex items-start justify-between gap-2">
            <div className="flex min-w-0 flex-col gap-0.5">
              <p className="text-xs text-muted-foreground">
                {answer.question || ANSWER_KINDS[answer.kind]}
              </p>
              <p className="whitespace-pre-wrap">{answer.text}</p>
            </div>
            <CopyButton answer={answer} />
          </li>
        ))}
      </ul>
    </div>
  );
}
