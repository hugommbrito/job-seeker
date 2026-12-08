import { ClipboardListIcon } from "lucide-react";
import { Link } from "react-router";

import type { ApplicationDetail } from "@/api/applications";
import { useApplicationForm } from "@/api/forms";
import { Section } from "@/components/layout/Page";
import { Button } from "@/components/ui/button";

/** How far the form's questions are answered, and the way to them. */
export function QuestionsSection({ application }: { application: ApplicationDetail }) {
  const form = useApplicationForm(application.id);
  const questions = form.data?.questions ?? [];
  const answered = questions.filter((question) => question.answer.trim()).length;
  const entered = questions.filter((question) => question.used_at !== null).length;

  return (
    <Section
      title="Application questions"
      description="The questions the employer's form asks besides your CV. Paste the form or add them by hand: code answers what your facts say, the writer drafts the rest, and you copy each answer in."
    >
      <div className="flex flex-col gap-3 text-sm">
        {questions.length > 0 && (
          <p className="flex items-center gap-2">
            <ClipboardListIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
            {questions.length} question{questions.length === 1 ? "" : "s"}, {answered} answered, {entered} entered on
            the form
          </p>
        )}
        <div>
          <Button asChild variant="outline">
            <Link to={`/applications/${application.id}/questions`}>
              {questions.length > 0 ? "Open the questions" : "Add the form's questions"}
            </Link>
          </Button>
        </div>
      </div>
    </Section>
  );
}
