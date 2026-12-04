import { MailIcon } from "lucide-react";
import { Link, useNavigate } from "react-router";

import type { ApplicationDetail } from "@/api/applications";
import { useAnalysis, useCoverLetters, useStartCoverLetter } from "@/api/help";
import { useCanWrite } from "@/auth/user";
import { Section } from "@/components/layout/Page";
import { FormError } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import { formatDay } from "@/lib/dates";
import { BUILD_STATUS, LANGUAGE_LABELS } from "@/lib/cv";

/** The application's cover letters, and drafting one in the posting's language. */
export function LetterSection({ application }: { application: ApplicationDetail }) {
  const letters = useCoverLetters(application.id);
  const analysis = useAnalysis(application.id);
  const start = useStartCoverLetter(application.id);
  const canWrite = useCanWrite();
  const navigate = useNavigate();
  const analysed = Boolean(analysis.data && analysis.data.requirements.length > 0);

  return (
    <Section
      title="Cover letter"
      description="A draft from your bullets and your own answers. Every sentence that says more than they do is flagged, before and after you edit it."
      // Before there is a letter or a way to draft one, the description is the whole card.
      contentClassName="has-[>div:empty]:hidden"
    >
      <div className="flex flex-col gap-4 text-sm">
        {letters.data && letters.data.length > 0 && (
          <ul className="flex flex-col divide-y rounded-lg border">
            {letters.data.map((letter) => (
              <li key={letter.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2.5">
                <MailIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                <Link to={`/applications/${application.id}/letters/${letter.id}`} className="link">
                  Letter of {formatDay(letter.created_at.slice(0, 10))}
                </Link>
                <span className="text-xs text-muted-foreground">
                  {LANGUAGE_LABELS[letter.language] ?? letter.language} · {BUILD_STATUS[letter.status]}
                  {letter.flagged > 0 && ` · ${letter.flagged} sentence(s) flagged`}
                </span>
              </li>
            ))}
          </ul>
        )}
        {canWrite && analysed && (
          <div>
            <Button
              variant="outline"
              disabled={start.isPending}
              onClick={() =>
                start.mutate(null, {
                  onSuccess: (letter) => void navigate(`/applications/${application.id}/letters/${letter.id}`),
                })
              }
            >
              Draft a cover letter
            </Button>
          </div>
        )}
        {start.isError && <FormError>{start.error.message}</FormError>}
      </div>
    </Section>
  );
}
