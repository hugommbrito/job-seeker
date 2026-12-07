import { TriangleAlertIcon } from "lucide-react";

// The efforts at which thinking has used a task's whole output limit on a real call. Thinking
// counts toward that limit, and the gateway is asked once, without streaming, so a longer limit
// would also mean a longer wait than the worker allows.
const LONG_THINKING = new Set(["xhigh", "max"]);

/** Beside an effort chosen for a task: that, at this effort, the answer may be cut off. */
export function EffortWarning({ effort, maxTokens }: { effort: string; maxTokens: number | undefined }) {
  if (!LONG_THINKING.has(effort)) return null;
  const limit = maxTokens ? `${maxTokens.toLocaleString("en-US")} tokens` : "its token limit";
  return (
    <p className="flex items-start gap-2 text-xs leading-relaxed">
      <TriangleAlertIcon className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden="true" />
      <span className="min-w-0">
        At effort {effort}, thinking can use this task&apos;s whole output limit of {limit} before the answer starts.
        A call cut off that way is paid for, and its answer is not used.
      </span>
    </p>
  );
}
