import { createDesktopLocaleAdapter } from "../../../apps/desktop/src/renderer/src/platform/i18n-adapter";
import React, { useState, useMemo } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource-variable/inter/opsz.css";
import "@fontsource-variable/geist-mono";
import "../../../apps/desktop/src/renderer/src/globals.css";
import { ThemeProvider } from "@multica/ui/components/common/theme-provider";
import { CoreProvider, setCurrentWorkspace } from "@multica/core/platform";
import { WorkspaceSlugProvider } from "@multica/core/paths";
import { RESOURCES } from "@multica/views/locales";
import { DashboardLayout } from "@multica/views/layout";
import { NavigationProvider } from "@multica/views/navigation";
import { useCreateModeStore } from "@multica/core/issues/stores/create-mode-store";
import { AllViewsPage } from "@multica/views/issue-views";
import { InboxPage } from "@multica/views/inbox";
import { IssuesPage, IssueDetailRoute } from "@multica/views/issues/components";
import {
  ProjectsPage,
  ProjectDetail,
} from "@multica/views/projects/components";
import { MyIssuesPage } from "@multica/views/my-issues";
import { SearchCommand } from "@multica/views/search";
import { FloatingChat } from "@multica/views/chat/floating-chat";
import { localFetch, load, action, slug, workspace } from "./store.js";
import PI from "./pi.jsx";

class Boundary extends React.Component {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? (
      <div className="m-auto">
        页面无法在本机显示。
        <button onClick={() => action("tools")}>打开本机资料</button>
      </div>
    ) : (
      this.props.children
    );
  }
}

function Root() {
  const [path, setPath] = useState(window.startPath || "/" + slug + "/issues");
  React.useEffect(() => {
    window.go = setPath;
  }, []);
  React.useEffect(() => {
    action("route", { path });
  }, [path]);
  const url = new URL(path, "https://desktop.invalid");
  const nav = useMemo(
    () => ({
      pathname: url.pathname,
      searchParams: url.searchParams,
      hash: url.hash,
      push: setPath,
      replace: setPath,
      back: () => setPath("/" + slug + "/issues"),
      getShareableUrl: (path) => path,
    }),
    [path],
  );
  const [, , page, id] = url.pathname.split("/");
  let body;
  if (page === "issues")
    body = id ? <IssueDetailRoute routeId={id} /> : <IssuesPage />;
  else if (page === "projects")
    body = id ? <ProjectDetail projectId={id} /> : <ProjectsPage />;
  else if (page === "views") body = <AllViewsPage />;
  else if (page === "inbox") body = <InboxPage />;
  else if (page === "my-issues") body = <MyIssuesPage />;
  else body = <PI page={page} id={id} />;
  return (
    <NavigationProvider value={nav}>
      <WorkspaceSlugProvider slug={slug}>
        <DashboardLayout
          loadingIndicator="Multica PI"
          extra={
            <>
              <SearchCommand />
              <FloatingChat />
            </>
          }
        >
          <Boundary key={page}>{body}</Boundary>
        </DashboardLayout>
      </WorkspaceSlugProvider>
    </NavigationProvider>
  );
}
async function boot() {
  await load();
  useCreateModeStore.getState().setLastMode("manual");
  window.fetch = localFetch;
  setCurrentWorkspace(slug, workspace.id);
  createRoot(document.querySelector("#root")).render(
    <ThemeProvider>
      <CoreProvider
        wsUrl=""
        apiBaseUrl="https://desktop.invalid"
        cookieAuth
        localeAdapter={createDesktopLocaleAdapter("zh-Hans")}
        locale="zh-Hans"
        resources={{ "zh-Hans": RESOURCES["zh-Hans"] }}
      >
        <Root />
      </CoreProvider>
    </ThemeProvider>,
  );
}
boot().catch((error) => {
  document.querySelector("#root").textContent = error.message;
});
