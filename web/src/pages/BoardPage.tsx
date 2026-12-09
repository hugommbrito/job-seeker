import {
  DndContext,
  type DragEndEvent,
  KeyboardSensor,
  PointerSensor,
  useDraggable,
  useDroppable,
  useSensor,
  useSensors,
} from "@dnd-kit/core";
import { CalendarClockIcon, SquareKanbanIcon } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";

import { type Application, useApplications, useTransition } from "@/api/applications";
import { MoveMenu } from "@/components/applications/MoveMenu";
import { NewApplicationDialog } from "@/components/applications/NewApplicationDialog";
import { useCanWrite } from "@/auth/user";
import { Tag } from "@/components/common/Tag";
import { Page, PageHeader } from "@/components/layout/Page";
import { EmptyState, ErrorAlert, Loading } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { daysUntil, formatDay } from "@/lib/dates";
import {
  isStage,
  OUTCOME_LABELS,
  OUTCOMES,
  type Outcome,
  STAGE_LABELS,
  STAGES,
  WAITING_ON_EMPLOYER,
} from "@/lib/stages";
import { OUTCOME_TONES, STAGE_TONES, type Tone, TONE_DOTS } from "@/lib/tones";
import { cn } from "@/lib/utils";

const CLOSED = "closed";

/**
 * A dragged card follows the pointer, so the button comes up over the link it went down on and
 * the browser clicks it. dnd-kit stops that click's propagation for a moment after the drop,
 * which keeps the router out, but not its default: the browser itself would follow the link and
 * open the card. This cancels the default for the same moment, and only after a drag.
 */
function useNoClickAfterDrag() {
  const release = useRef<(() => void) | null>(null);
  useEffect(() => () => release.current?.(), []);

  function onDragStart() {
    release.current?.();
    const cancel = (event: MouseEvent) => event.preventDefault();
    document.addEventListener("click", cancel, { capture: true });
    release.current = () => document.removeEventListener("click", cancel, { capture: true });
  }
  function onDragDone() {
    const done = release.current;
    release.current = null;
    // The click follows the drop in the same task; dnd-kit waits 50 ms before letting clicks
    // through again, and so does this.
    setTimeout(() => done?.(), 50);
  }
  return { onDragStart, onDragDone };
}

function DueBadge({ application }: { application: Application }) {
  if (application.outcome !== null) return null;
  if (application.next_action_due) {
    const days = daysUntil(application.next_action_due);
    return (
      <Tag tone={days < 0 ? "danger" : days === 0 ? "warning" : "neutral"}>
        {days < 0 ? "Overdue" : days === 0 ? "Due today" : `Due ${formatDay(application.next_action_due)}`}
      </Tag>
    );
  }
  if (application.decision_due_at && WAITING_ON_EMPLOYER.has(application.stage)) {
    const days = daysUntil(application.decision_due_at);
    return (
      <Tag tone={days < 0 ? "danger" : "neutral"}>
        {days < 0 ? "Decision overdue" : `Decision by ${formatDay(application.decision_due_at)}`}
      </Tag>
    );
  }
  return null;
}

function Card({ application, draggable }: { application: Application; draggable: boolean }) {
  const { attributes, listeners, setNodeRef, transform, isDragging } = useDraggable({
    id: application.id,
    disabled: !draggable,
  });
  const style = transform
    ? { transform: `translate3d(${transform.x}px, ${transform.y}px, 0)` }
    : undefined;

  return (
    <li
      ref={setNodeRef}
      style={style}
      {...attributes}
      {...listeners}
      aria-roledescription={draggable ? "draggable application" : undefined}
      className={cn(
        "group/card flex items-start gap-1 rounded-lg border bg-card p-3 text-sm shadow-xs transition-[box-shadow,border-color] hover:border-primary/30 hover:shadow-md",
        isDragging && "relative z-10 rotate-1 border-primary/40 shadow-lg",
        draggable && "cursor-grab touch-manipulation active:cursor-grabbing",
      )}
    >
      <Link
        to={`/applications/${application.id}`}
        className="flex min-w-0 flex-1 flex-col gap-1 rounded-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
      >
        <span className="truncate font-medium">{application.company_name}</span>
        <span className="line-clamp-2 text-muted-foreground">{application.role_title}</span>
        {application.next_action && application.outcome === null && (
          <span className="mt-1 flex items-center gap-1.5 text-xs text-foreground/80">
            <CalendarClockIcon className="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
            <span className="line-clamp-1">{application.next_action}</span>
          </span>
        )}
        <span className="mt-1 flex flex-wrap gap-1 empty:hidden">
          {application.outcome && (
            <Tag tone={OUTCOME_TONES[application.outcome]}>{OUTCOME_LABELS[application.outcome]}</Tag>
          )}
          <DueBadge application={application} />
        </span>
      </Link>
      {draggable && <MoveMenu application={application} />}
    </li>
  );
}

function Column({
  id,
  title,
  tone,
  applications,
  draggable,
}: {
  id: string;
  title: string;
  tone: Tone;
  applications: Application[];
  draggable: boolean;
}) {
  const { setNodeRef, isOver } = useDroppable({ id });
  return (
    <section
      ref={setNodeRef}
      aria-label={title}
      className={cn(
        "flex w-72 shrink-0 flex-col gap-3 rounded-xl border border-transparent bg-muted/70 p-2.5 transition-colors dark:bg-muted/40",
        isOver && "border-primary/40 bg-accent/60",
      )}
    >
      <h2 className="flex items-center gap-2 px-1 pt-0.5 text-sm font-semibold">
        <span className={cn("size-2 rounded-full", TONE_DOTS[tone])} aria-hidden="true" />
        {title}
        <span className="ml-auto rounded-full bg-background px-2 py-0.5 text-xs font-medium text-muted-foreground tabular-nums dark:bg-card">
          {applications.length}
        </span>
      </h2>
      <ul className="flex min-h-20 flex-col gap-2">
        {applications.map((application) => (
          <Card key={application.id} application={application} draggable={draggable} />
        ))}
      </ul>
    </section>
  );
}

function OutcomeDialog({
  application,
  onPick,
  onCancel,
}: {
  application: Application | null;
  onPick: (outcome: Outcome) => void;
  onCancel: () => void;
}) {
  return (
    <Dialog open={application !== null} onOpenChange={(open) => !open && onCancel()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>How did it end?</DialogTitle>
          <DialogDescription>
            {application?.company_name}, {application?.role_title}. The stage it reached is kept.
          </DialogDescription>
        </DialogHeader>
        <div className="flex flex-wrap gap-2">
          {OUTCOMES.map((outcome) => (
            <Button key={outcome} variant="outline" onClick={() => onPick(outcome)}>
              {OUTCOME_LABELS[outcome]}
            </Button>
          ))}
        </div>
      </DialogContent>
    </Dialog>
  );
}

export function BoardPage() {
  const applications = useApplications();
  const move = useTransition();
  const canWrite = useCanWrite();
  const [closing, setClosing] = useState<Application | null>(null);
  const noClick = useNoClickAfterDrag();
  const sensors = useSensors(
    // A short travel before a drag starts, so a tap on a card still opens it.
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
    useSensor(KeyboardSensor),
  );

  const rows = applications.data ?? [];
  const open = rows.filter((row) => row.outcome === null);
  const closed = rows.filter((row) => row.outcome !== null);

  async function onDragEnd(event: DragEndEvent) {
    noClick.onDragDone();
    const target = event.over ? String(event.over.id) : null;
    const application = rows.find((row) => row.id === event.active.id);
    if (!target || !application) return;
    if (target === CLOSED) {
      if (application.outcome === null) setClosing(application);
      return;
    }
    if (!isStage(target)) return;
    if (application.outcome !== null) {
      await move.mutateAsync({ id: application.id, reopen: true });
    } else if (application.stage === target) {
      return;
    }
    move.mutate({ id: application.id, stage: target });
  }

  return (
    <Page width="wide">
      <PageHeader
        title="Board"
        description={
          canWrite
            ? "Your applications by stage. Drag a card to move it, or use its menu."
            : "Your applications by stage."
        }
        actions={canWrite && <NewApplicationDialog />}
      />
      {applications.isPending && <Loading />}
      {applications.isError && <ErrorAlert>{applications.error.message}</ErrorAlert>}
      {move.isError && <ErrorAlert>{move.error.message}</ErrorAlert>}
      {applications.isSuccess && rows.length === 0 && (
        <EmptyState icon={SquareKanbanIcon} title="No applications yet">
          Add the ones you are working on, and the ones that already ended, to start tracking
          them here.
        </EmptyState>
      )}
      {rows.length > 0 && (
        <DndContext
          sensors={sensors}
          onDragStart={noClick.onDragStart}
          onDragEnd={(event) => void onDragEnd(event)}
          onDragCancel={noClick.onDragDone}
        >
          <div className="-mx-4 flex flex-1 gap-3 overflow-x-auto px-4 pb-4 sm:-mx-6 sm:px-6 lg:-mx-10 lg:px-10">
            {STAGES.map((stage) => (
              <Column
                key={stage}
                id={stage}
                title={STAGE_LABELS[stage]}
                tone={STAGE_TONES[stage]}
                applications={open.filter((row) => row.stage === stage)}
                draggable={canWrite}
              />
            ))}
            <Column
              id={CLOSED}
              title="Closed"
              tone="neutral"
              applications={closed}
              draggable={canWrite}
            />
          </div>
        </DndContext>
      )}
      <OutcomeDialog
        application={closing}
        onCancel={() => setClosing(null)}
        onPick={(outcome) => {
          if (closing) move.mutate({ id: closing.id, outcome });
          setClosing(null);
        }}
      />
    </Page>
  );
}
