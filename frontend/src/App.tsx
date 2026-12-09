import { useMemo } from "react";
import { createBrowserRouter, RouterProvider } from "react-router-dom";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { AppStateProvider } from "./context/AppState";
import { ROUTES } from "./routes";

export default function App() {
  const router = useMemo(() => createBrowserRouter(ROUTES), []);
  return (
    <ErrorBoundary label="The app">
      <AppStateProvider><RouterProvider router={router} /></AppStateProvider>
    </ErrorBoundary>
  );
}
