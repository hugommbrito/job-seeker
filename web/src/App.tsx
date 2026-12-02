import { Link, Route, Routes } from "react-router";

import { useSession } from "@/auth/session";
import { UserContext } from "@/auth/user";
import { AppShell } from "@/components/layout/AppShell";
import { Button } from "@/components/ui/button";
import { ApplicationPage } from "@/pages/ApplicationPage";
import { CoverLetterPage } from "@/pages/CoverLetterPage";
import { CvBuildPage } from "@/pages/CvBuildPage";
import { ApplicationsPage } from "@/pages/ApplicationsPage";
import { BoardPage } from "@/pages/BoardPage";
import { CapturePage } from "@/pages/CapturePage";
import { CompaniesPage } from "@/pages/CompaniesPage";
import { ExperiencePage } from "@/pages/ExperiencePage";
import { FeedPage } from "@/pages/FeedPage";
import { ImportPage } from "@/pages/ImportPage";
import { InboxPage } from "@/pages/InboxPage";
import { LabelsPage } from "@/pages/LabelsPage";
import { LoginPage } from "@/pages/LoginPage";
import { NotificationsPage } from "@/pages/NotificationsPage";
import { AiPage } from "@/pages/AiPage";
import { AiTaskPage } from "@/pages/AiTaskPage";
import { OperationsPage } from "@/pages/OperationsPage";
import { ProposalPage } from "@/pages/ProposalPage";
import { ReviewCapturePage } from "@/pages/ReviewCapturePage";
import { ReviewImportPage } from "@/pages/ReviewImportPage";
import { SettingsPage } from "@/pages/SettingsPage";
import { StartPage } from "@/pages/StartPage";
import { WelcomePage } from "@/pages/WelcomePage";

function NotFound() {
  return (
    <div className="flex flex-col items-center gap-2 py-16 text-center">
      <h1 className="font-heading text-lg font-semibold">Nothing here</h1>
      <Link to="/board" className="text-sm underline">
        Back to the board
      </Link>
    </div>
  );
}

export function App() {
  const session = useSession();

  if (session.isPending) {
    return (
      <p className="flex min-h-svh items-center justify-center text-sm text-muted-foreground">
        Loading…
      </p>
    );
  }
  if (session.isError) {
    return (
      <div className="flex min-h-svh flex-col items-center justify-center gap-3">
        <p role="alert" className="text-sm">
          Could not reach the server.
        </p>
        <Button variant="outline" onClick={() => void session.refetch()}>
          Try again
        </Button>
      </div>
    );
  }
  if (!session.data) return <LoginPage />;

  return (
    <UserContext.Provider value={session.data}>
      <Routes>
        <Route element={<AppShell />}>
          <Route index element={<StartPage />} />
          <Route path="board" element={<BoardPage />} />
          <Route path="applications" element={<ApplicationsPage />} />
          <Route path="applications/:id" element={<ApplicationPage />} />
          <Route path="applications/:id/cv/:buildId" element={<CvBuildPage />} />
          <Route path="applications/:id/letters/:letterId" element={<CoverLetterPage />} />
          <Route path="capture" element={<CapturePage />} />
          <Route path="capture/:id" element={<ReviewCapturePage />} />
          <Route path="feed" element={<FeedPage />} />
          <Route path="feed/labels" element={<LabelsPage />} />
          <Route path="companies" element={<CompaniesPage />} />
          <Route path="experience" element={<ExperiencePage />} />
          <Route path="experience/import" element={<ImportPage />} />
          <Route path="experience/import/:id" element={<ReviewImportPage />} />
          <Route path="settings" element={<SettingsPage />} />
          <Route path="notifications" element={<NotificationsPage />} />
          <Route path="inbox" element={<InboxPage />} />
          <Route path="inbox/:id" element={<ProposalPage />} />
          <Route path="operations" element={<OperationsPage />} />
          <Route path="operations/ai" element={<AiPage />} />
          <Route path="operations/ai/:task" element={<AiTaskPage />} />
          <Route path="welcome" element={<WelcomePage />} />
          <Route path="*" element={<NotFound />} />
        </Route>
      </Routes>
    </UserContext.Provider>
  );
}
