import { Waypoints } from "lucide-react";
import { useMemo } from "react";
import { Card } from "../components/Card";
import { EmptyState } from "../components/EmptyState";
import { ErrorBoundary } from "../components/ErrorBoundary";
import { PageHeader } from "../components/PageHeader";
import { SkeletonCard } from "../components/Skeleton";
import { SourcePill } from "../components/SourcePill";
import { useAppState } from "../context/AppState";
import { useApi } from "../hooks/useApi";
import { ErExplorer, toErModel } from "../modules/datamodel";

export default function DataModel() {
  const { theme } = useAppState();
  const dm = useApi<Record<string, unknown>>("/data-model");
  const model = useMemo(() => (dm.data ? toErModel(dm.data) : null), [dm.data]);
  return (
    <div className="space-y-4">
      <PageHeader title="Data model" icon={<Waypoints size={18} />} eyebrow="Govern · ER explorer"
        why="Architecture → domains → entities → columns of everything the agent reads (Unity Catalog estate) and writes (Lakebase app state). SAP, Informatica and the Oracle DW stay outside the boundary: referenced, never written back."
        meta={dm} />
      {!model && (dm.loading ? <SkeletonCard lines={10} /> : <EmptyState title="Data model unavailable" message={dm.degraded_reason ?? dm.error?.message} />)}
      {model && (
        <Card className="!p-3" testId="er-card">
          <ErrorBoundary label="The data-model explorer">
            <ErExplorer model={model} filePrefix="stryker-uc07-data-model" dark={theme === "dark"}
              sourceSlot={<SourcePill source={dm.source} as_of={dm.as_of} degraded_reason={dm.degraded_reason} />} />
          </ErrorBoundary>
        </Card>
      )}
    </div>
  );
}
