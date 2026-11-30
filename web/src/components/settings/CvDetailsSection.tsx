import { useCvDetails, useSaveCvDetails } from "@/api/help";
import { DetailsForm } from "@/components/cv/DetailsForm";

export function CvDetailsSection() {
  const details = useCvDetails();
  const save = useSaveCvDetails();

  if (details.isPending) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (details.isError) {
    return (
      <p role="alert" className="text-sm text-destructive">
        {details.error.message}
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm text-muted-foreground">
        The top of every tailored CV, in your words. A Canadian CV leaves out a photo, a date of
        birth, an age and a marital status; a PDF that mentions one is not made. Each CV takes a
        copy you can adjust for it.
      </p>
      <DetailsForm
        formId="cv-details"
        details={details.data}
        pending={save.isPending}
        error={save.error}
        submitLabel={save.isSuccess ? "Saved" : "Save"}
        onSubmit={(value) => save.mutate(value)}
      />
    </div>
  );
}
