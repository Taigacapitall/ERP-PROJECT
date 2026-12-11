import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter } from "react-router";

import { createApiClient } from "@/api/client";
import { App } from "@/app/App";
import { createQueryClient } from "@/app/query";
import { routes } from "@/app/routes";
import { createI18n } from "@/i18n";
import "@/styles/index.css";

const root = document.getElementById("root");
if (root === null) {
  throw new Error("missing_root_element");
}

createRoot(root).render(
  <StrictMode>
    <App
      api={createApiClient()}
      queryClient={createQueryClient()}
      i18n={createI18n()}
      router={createBrowserRouter(routes)}
    />
  </StrictMode>,
);
