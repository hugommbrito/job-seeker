import {
  ActivityIcon,
  Building2Icon,
  BriefcaseBusinessIcon,
  CirclePlusIcon,
  FileUserIcon,
  GaugeIcon,
  InboxIcon,
  type LucideIcon,
  RssIcon,
  SettingsIcon,
  SquareKanbanIcon,
} from "lucide-react";

import type { User } from "@/api/client";

export interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  /** Active only on this exact path, not on the pages under it. */
  end?: boolean;
  /** Shown only to these roles; everyone when absent. */
  roles?: readonly User["role"][];
  /** A count shown beside the label: things on that page waiting for the person. */
  counter?: NavCounter;
}

/** The counts a navigation item can show; the shell knows how to fetch each. */
export type NavCounter = "inbox";

export interface NavGroup {
  label: string;
  items: NavItem[];
}

/**
 * The main navigation, grouped by what the person is doing: finding postings, tracking
 * applications, keeping their own record, and watching the system. A new page goes here once.
 */
export const NAV_GROUPS: NavGroup[] = [
  {
    label: "Discover",
    items: [
      { to: "/feed", label: "Feed", icon: RssIcon },
      { to: "/companies", label: "Companies", icon: Building2Icon },
      { to: "/capture", label: "Add posting", icon: CirclePlusIcon },
    ],
  },
  {
    label: "Track",
    items: [
      { to: "/board", label: "Board", icon: SquareKanbanIcon },
      { to: "/applications", label: "Applications", icon: BriefcaseBusinessIcon },
      { to: "/inbox", label: "Inbox", icon: InboxIcon, counter: "inbox" },
    ],
  },
  {
    label: "You",
    items: [
      { to: "/experience", label: "Experience", icon: FileUserIcon },
      { to: "/settings", label: "Settings", icon: SettingsIcon },
    ],
  },
  {
    label: "System",
    items: [
      { to: "/operations/ai", label: "AI usage", icon: GaugeIcon },
      // Whether the background work is getting done: the server answers the owner only.
      { to: "/operations", label: "Operations", icon: ActivityIcon, end: true, roles: ["owner"] },
    ],
  },
];

/** The groups as one role sees them, without empty groups. */
export function navigationFor(role: User["role"]): NavGroup[] {
  return NAV_GROUPS.map((group) => ({
    ...group,
    items: group.items.filter((item) => !item.roles || item.roles.includes(role)),
  })).filter((group) => group.items.length > 0);
}
