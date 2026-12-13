import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { App } from "@/app/App";
import { createServices } from "@/app/services";
import "@/styles/index.css";

const root = document.getElementById("root");
if (root === null) {
  throw new Error("missing_root_element");
}

createRoot(root).render(
  <StrictMode>
    <App {...createServices()} />
  </StrictMode>,
);
