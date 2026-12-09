/** App mark: Databricks lava hexagon around a branching pipeline. */
export function LogoMark({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="8" fill="hsl(var(--db-lava) / 0.12)" />
      <path d="M16 5 27 11.5v9L16 27 5 20.5v-9Z" fill="none" stroke="hsl(var(--db-lava))" strokeWidth="2.4" strokeLinejoin="round" />
      <path d="M10 16h5m0 0 4-4h3m-7 4 4 4h3" stroke="hsl(var(--primary-strong))" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" fill="none" />
      <circle cx="10" cy="16" r="1.8" fill="hsl(var(--primary-strong))" />
    </svg>
  );
}
