import type { RouteObject } from "react-router";

import { DemoPage } from "@/pages/DemoPage";
import { ErrorPage } from "@/pages/ErrorPage";
import { NotFoundPage } from "@/pages/NotFoundPage";

export const routes: RouteObject[] = [
  { path: "/", element: <DemoPage />, errorElement: <ErrorPage /> },
  { path: "*", element: <NotFoundPage />, errorElement: <ErrorPage /> },
];
