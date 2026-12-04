import { ShieldAlertIcon, ShieldCheckIcon } from "lucide-react";

import { Tag } from "@/components/common/Tag";
import { authSummary } from "@/lib/mail";

/** What the person's own mail provider found about the sender: green only when it vouches. */
export function AuthTag({ authentication }: { authentication: Parameters<typeof authSummary>[0] }) {
  const auth = authSummary(authentication);
  const Icon = auth.trusted ? ShieldCheckIcon : ShieldAlertIcon;
  return (
    <Tag tone={auth.trusted ? "success" : "warning"}>
      <Icon aria-hidden="true" />
      {auth.text}
    </Tag>
  );
}
