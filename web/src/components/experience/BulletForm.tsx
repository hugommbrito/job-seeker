import { type FormEvent, useState } from "react";

import type { Bullet, BulletInput, EvidenceLevel } from "@/api/experience";
import type { Track } from "@/api/profile";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { Textarea } from "@/components/ui/textarea";
import { EVIDENCE_LABELS, EVIDENCE_LEVELS, EVIDENCE_MEANING } from "@/lib/experience";
import { splitList, toggle } from "@/lib/lists";

interface Props {
  /** Makes the field ids unique: several forms can be open on the page. */
  formId: string;
  bullet?: Bullet;
  tracks: Track[];
  pending: boolean;
  error: Error | null;
  onSubmit: (input: BulletInput) => void;
  onCancel: () => void;
}

export function BulletForm({ formId, bullet, tracks, pending, error, onSubmit, onCancel }: Props) {
  const [text, setText] = useState(bullet?.text ?? "");
  // No level is preselected: how you were involved is yours to state.
  const [level, setLevel] = useState<EvidenceLevel | "">(bullet?.evidence_level ?? "");
  const [skills, setSkills] = useState(bullet?.skills.join(", ") ?? "");
  const [metrics, setMetrics] = useState(bullet?.metrics.join(", ") ?? "");
  const [trackIds, setTrackIds] = useState<number[]>(bullet?.track_ids ?? []);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!level) return;
    onSubmit({
      text,
      evidence_level: level,
      skills: splitList(skills),
      metrics: splitList(metrics),
      track_ids: trackIds,
    });
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-3 rounded-lg border p-3 text-sm">
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${formId}-text`}>What you did</Label>
        <Textarea
          id={`${formId}-text`}
          required
          rows={2}
          maxLength={1000}
          value={text}
          onChange={(event) => setText(event.target.value)}
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${formId}-level`}>How you were involved</Label>
        <NativeSelect
          id={`${formId}-level`}
          required
          className="w-full sm:w-96"
          value={level}
          onChange={(event) => setLevel(event.target.value as EvidenceLevel | "")}
        >
          <NativeSelectOption value="">Choose…</NativeSelectOption>
          {EVIDENCE_LEVELS.map((option) => (
            <NativeSelectOption key={option} value={option}>
              {EVIDENCE_LABELS[option]}: {EVIDENCE_MEANING[option]}
            </NativeSelectOption>
          ))}
        </NativeSelect>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${formId}-skills`}>Skills</Label>
          <Input
            id={`${formId}-skills`}
            placeholder="SQL, Power BI"
            value={skills}
            onChange={(event) => setSkills(event.target.value)}
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${formId}-metrics`}>Numbers it states</Label>
          <Input
            id={`${formId}-metrics`}
            placeholder="40% faster, 12 stores"
            value={metrics}
            onChange={(event) => setMetrics(event.target.value)}
          />
        </div>
      </div>
      {tracks.length > 0 && (
        <div className="flex flex-col gap-1.5">
          <span className="font-medium">Tracks</span>
          <div className="flex flex-wrap gap-x-4 gap-y-2">
            {tracks.map((track) => (
              <div key={track.id} className="flex items-center gap-2">
                <Checkbox
                  id={`${formId}-track-${track.id}`}
                  checked={trackIds.includes(track.id)}
                  onCheckedChange={(on) => setTrackIds(toggle(trackIds, track.id, on === true))}
                />
                <Label htmlFor={`${formId}-track-${track.id}`} className="font-normal">
                  {track.name}
                </Label>
              </div>
            ))}
          </div>
          <p className="text-xs text-muted-foreground">With none ticked, it counts toward every track.</p>
        </div>
      )}
      {error && (
        <p role="alert" className="text-destructive">
          {error.message}
        </p>
      )}
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={pending}>
          {pending ? "Saving…" : bullet ? "Save" : "Add bullet"}
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
