import { ShieldAlertIcon, ShieldCheckIcon } from "lucide-react";

import { Tag } from "@/components/common/Tag";
import { authSummary } from "@/lib/mail";

/** What the person's own mail provider found about the sender. A pass is the usual case and
 * reads as quiet text; only a sender it cannot vouch for gets a coloured tag. */
export function AuthTag({ authentication }: { authentication: Parameters<typeof authSummary>[0] }) {
  const auth = authSummary(authentication);
  if (auth.trusted) {
    return (
      <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
        <ShieldCheckIcon className="size-3.5 shrink-0" aria-hidden="true" />
        {auth.text}
      </span>
    );
  }
  return (
    <Tag tone="warning">
      <ShieldAlertIcon aria-hidden="true" />
      {auth.text}
    </Tag>
  );
}
