import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { Profile } from "@/api/profile";
import { NotificationsSection } from "@/components/settings/Sections";
import { json, serve } from "@/test/server";

const PROFILE = {
  timezone: "America/Toronto",
  hard: {},
  soft: {},
  notify: {
    quiet_hours: { start: "22:00:00", end: "08:00:00" },
    follow_up_after_days: 14,
    remind_next_action: true,
    remind_decision_due: true,
    remind_quiet: true,
    daily_digest: true,
    digest_hour: 8,
    alert_min_score: null,
  },
  home: null,
  onboarded: true,
} as unknown as Profile;

describe("NotificationsSection", () => {
  it("saves when the daily summary goes out and from which score a match is announced", async () => {
    document.cookie = "csrftoken=token";
    const requests = serve({ "PATCH /api/profile": () => json(200, PROFILE) });
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={queryClient}>
        <NotificationsSection profile={PROFILE} />
      </QueryClientProvider>,
    );
    const user = userEvent.setup();

    expect(screen.getByLabelText("Each day from")).toBeChecked();
    expect(screen.getByLabelText("Strong matches")).toHaveValue(null);
    await user.selectOptions(screen.getByLabelText("Daily summary from"), "07:00");
    await user.type(screen.getByLabelText("Strong matches"), "85");
    await user.click(screen.getByRole("button", { name: "Save" }));

    const sent = requests.find((request) => request.method === "PATCH");
    expect(await sent?.json()).toMatchObject({
      notify: { daily_digest: true, digest_hour: 7, alert_min_score: 85 },
    });
  });
});
