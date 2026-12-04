import { Tag } from "@/components/common/Tag";
import { OUTCOME_LABELS, STAGE_LABELS, type Outcome, type Stage } from "@/lib/stages";
import { OUTCOME_TONES, STAGE_TONES } from "@/lib/tones";

/** The stage an application reached, and how it ended if it has. */
export function StatusBadge({ stage, outcome }: { stage: Stage; outcome: Outcome | null }) {
  return (
    <span className="inline-flex flex-wrap gap-1">
      <Tag tone={outcome ? "neutral" : STAGE_TONES[stage]}>{STAGE_LABELS[stage]}</Tag>
      {outcome && <Tag tone={OUTCOME_TONES[outcome]}>{OUTCOME_LABELS[outcome]}</Tag>}
    </span>
  );
}
