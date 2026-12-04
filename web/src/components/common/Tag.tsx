import type { ComponentProps } from "react";

import { Badge } from "@/components/ui/badge";
import { type Tone, TONE_PILLS } from "@/lib/tones";
import { cn } from "@/lib/utils";

/** A small status pill, on the generated Badge, coloured by meaning (`lib/tones.ts`). */
export function Tag({
  tone = "neutral",
  className,
  ...props
}: Omit<ComponentProps<typeof Badge>, "variant"> & { tone?: Tone }) {
  return <Badge variant="secondary" className={cn(TONE_PILLS[tone], className)} {...props} />;
}
