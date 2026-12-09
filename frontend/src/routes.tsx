import { lazy } from "react";
import { Navigate, RouteObject } from "react-router-dom";
import { Layout } from "./shell/Layout";
import { DEFAULT_ROUTE } from "./shell/nav";

// Every page is a lazy chunk; Layout wraps each in an ErrorBoundary (reset on navigation) + Suspense.
const HowItWorks = lazy(() => import("./pages/HowItWorks"));
const AgentConsole = lazy(() => import("./pages/AgentConsole"));
const LegacyExplorer = lazy(() => import("./pages/LegacyExplorer"));
const Lineage = lazy(() => import("./pages/Lineage"));
const KeyValidation = lazy(() => import("./pages/KeyValidation"));
const Impact = lazy(() => import("./pages/Impact"));
const Validation = lazy(() => import("./pages/Validation"));
const Tickets = lazy(() => import("./pages/Tickets"));
const DataModel = lazy(() => import("./pages/DataModel"));
const Admin = lazy(() => import("./pages/Admin"));
const NotFound = lazy(() => import("./pages/NotFound"));

export const PAGE_ROUTES: RouteObject[] = [
  { index: true, element: <Navigate to={DEFAULT_ROUTE} replace /> },
  { path: "how-it-works", element: <HowItWorks /> },
  { path: "agent", element: <AgentConsole /> },
  { path: "agent/:runId", element: <AgentConsole /> },
  { path: "legacy", element: <LegacyExplorer /> },
  { path: "legacy/:artifactId", element: <LegacyExplorer /> },
  { path: "lineage", element: <Lineage /> },
  { path: "keys", element: <KeyValidation /> },
  { path: "impact", element: <Impact /> },
  { path: "validation", element: <Validation /> },
  { path: "tickets", element: <Tickets /> },
  { path: "tickets/:ticketId", element: <Tickets /> },
  { path: "data-model", element: <DataModel /> },
  { path: "admin", element: <Admin /> },
  { path: "*", element: <NotFound /> },
];

export const ROUTES: RouteObject[] = [{ path: "/", element: <Layout />, children: PAGE_ROUTES }];
