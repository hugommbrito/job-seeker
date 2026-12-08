import { Link, Route, Routes } from "react-router";

import { useSession } from "@/auth/session";
import { UserContext } from "@/auth/user";
import { CompassIcon, WifiOffIcon } from "lucide-react";

import { AppShell } from "@/components/layout/AppShell";
import { Page } from "@/components/layout/Page";
import { EmptyState, Loading } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import { ApplicationPage } from "@/pages/ApplicationPage";
import { CoverLetterPage } from "@/pages/CoverLetterPage";
import { QuestionsPage } from "@/pages/QuestionsPage";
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
    <Page width="narrow">
      <EmptyState
        icon={CompassIcon}
        title="Nothing here"
        level={1}
        action={
          <Button asChild variant="outline" size="sm">
            <Link to="/board">Back to the board</Link>
          </Button>
        }
      >
        The address may be old, or the page may have moved.
      </EmptyState>
    </Page>
  );
}

export function App() {
  const session = useSession();

  if (session.isPending) {
    return (
      <div className="flex min-h-svh items-center justify-center">
        <Loading />
      </div>
    );
  }
  if (session.isError) {
    return (
      <div className="flex min-h-svh flex-col items-center justify-center gap-4 p-4 text-center">
        <span className="flex size-11 items-center justify-center rounded-full bg-destructive/10 text-destructive">
          <WifiOffIcon className="size-5" aria-hidden="true" />
        </span>
        <p role="alert" className="font-heading text-base font-semibold">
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
          <Route path="applications/:id/questions" element={<QuestionsPage />} />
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
