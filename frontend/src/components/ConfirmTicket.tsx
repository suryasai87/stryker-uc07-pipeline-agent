import { AnimatePresence, motion } from "framer-motion";
import { ShieldCheck, TicketPlus, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, apiPost, newIdempotencyKey } from "../lib/api";
import type { Prepared, Ticket } from "../lib/types";
import { StatusChip } from "./StatusChip";
import { Button } from "./ui";

/** Two-step write: the server materialises the draft + signs a one-use token; the user confirms the exact preview. */
export function useTicketProposal() {
  const [state, setState] = useState<{ prepared: Prepared; key: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const prepare = async (path: string) => {
    setBusy(true); setError(null);
    const key = newIdempotencyKey();
    try {
      const p = await apiPost<Prepared>(path, undefined, { "Idempotency-Key": key });
      setState({ prepared: p, key });
    } catch (e) {
      setError(e instanceof ApiError ? e.detail : String(e));
    } finally { setBusy(false); }
  };
  return { state, error, busy, prepare, close: () => setState(null), setError };
}

export function ConfirmTicketModal({ prepared, idemKey, onClose, onCreated }: {
  prepared: Prepared; idemKey: string; onClose: () => void; onCreated?: (t: Ticket) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [created, setCreated] = useState<{ ticket: Ticket; replayed: boolean } | null>(null);
  const [left, setLeft] = useState<number>(() => prepared.expires_at ? Math.max(0, Math.round((Date.parse(prepared.expires_at) - Date.now()) / 1000)) : 0);
  useEffect(() => {
    if (!prepared.expires_at) return;
    const t = setInterval(() => setLeft(Math.max(0, Math.round((Date.parse(prepared.expires_at!) - Date.now()) / 1000))), 1000);
    return () => clearInterval(t);
  }, [prepared.expires_at]);
  const d = prepared.draft;
  const confirm = async () => {
    if (!prepared.token) return;
    setBusy(true); setErr(null);
    try {
      const r = await apiPost<{ ticket: Ticket; replayed: boolean }>("/tickets/confirm", { token: prepared.token }, { "Idempotency-Key": idemKey });
      setCreated(r);
      onCreated?.(r.ticket);
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.detail}${e.status ? ` (${e.status})` : ""}` : String(e));
    } finally { setBusy(false); }
  };
  const expired = !!prepared.token && left <= 0;
  return (
    <AnimatePresence>
      <motion.div className="fixed inset-0 z-[1500] grid place-items-center bg-black/60 p-4" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
        role="dialog" aria-modal="true" aria-label="Confirm discrepancy ticket" data-testid="confirm-ticket">
        <motion.div initial={{ y: 16, opacity: 0 }} animate={{ y: 0, opacity: 1 }} transition={{ type: "spring", stiffness: 260, damping: 28 }}
          className="w-full max-w-2xl rounded-xl border border-border bg-popover shadow-2xl">
          <div className="flex items-center justify-between border-b border-border px-4 py-3">
            <div className="flex items-center gap-2 text-ui-md font-bold"><TicketPlus size={17} className="text-primary" /> Save as discrepancy ticket</div>
            <button type="button" onClick={onClose} aria-label="Close" className="rounded p-1 hover:bg-accent"><X size={16} /></button>
          </div>
          <div className="max-h-[65vh] space-y-3 overflow-y-auto px-4 py-3 text-ui-sm">
            <p className="text-ui-xs text-muted-foreground">The server built this preview from the governed source ({d.evidence_summary}). Nothing is stored until you confirm; the confirmation is signed for you, single-use and expires.</p>
            <div className="text-ui-md font-semibold" data-testid="draft-title">{d.title}</div>
            <div className="grid gap-2 sm:grid-cols-2">
              <Field label="Table" value={<span className="font-mono">{d.table_name}</span>} />
              <Field label="Columns" value={<span className="font-mono">{d.column_names?.length ? d.column_names.join(", ") : "table level"}</span>} />
              <Field label="Category" value={d.category} />
              <Field label="Suggested severity" value={<StatusChip status={d.ai_severity} />} />
            </div>
            <Field label="Suggested root cause (a steward approves or overrides it)" value={d.ai_root_cause} />
            <Field label="Description" value={<span className="whitespace-pre-wrap">{d.description}</span>} />
            {!!d.related_check_ids?.length && <Field label="Verification checks" value={<span className="font-mono text-ui-xs">{d.related_check_ids.join(", ")}</span>} />}
            {prepared.duplicate_of && (
              <div className="rounded-lg border border-warning/40 bg-warning/10 p-3 text-ui-xs" data-testid="duplicate-of">
                An open ticket already tracks this discrepancy: <Link className="font-semibold text-primary underline" to={`/tickets/${prepared.duplicate_of}`} onClick={onClose}>{prepared.duplicate_of}</Link>.
              </div>
            )}
            {created && (
              <div className="rounded-lg border border-success/40 bg-success/10 p-3 text-ui-xs" data-testid="ticket-created">
                {created.replayed ? "Already created (replayed): " : "Created "}<Link className="font-semibold text-primary underline" to={`/tickets/${created.ticket.ticket_id}`} onClick={onClose}>{created.ticket.ticket_id}</Link> in status {created.ticket.status}.
              </div>
            )}
            {err && <div className="rounded-lg border border-destructive/40 bg-destructive/10 p-3 text-ui-xs text-destructive" role="alert">{err}</div>}
          </div>
          <div className="flex items-center justify-between gap-2 border-t border-border px-4 py-3">
            <span className="text-ui-2xs text-muted-foreground">{prepared.token ? (expired ? "Confirmation expired. Prepare it again." : `Expires in ${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`) : ""}</span>
            <div className="flex gap-2">
              <Button onClick={onClose}>{created ? "Close" : "Cancel"}</Button>
              {!created && prepared.token && (
                <Button variant="cta" icon={<ShieldCheck size={14} />} disabled={busy || expired} onClick={confirm} data-testid="confirm-create">
                  {busy ? "Creating…" : "Confirm & create"}
                </Button>
              )}
            </div>
          </div>
        </motion.div>
      </motion.div>
    </AnimatePresence>
  );
}

function Field({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div>
      <div className="text-ui-2xs font-bold uppercase tracking-wider text-muted-foreground">{label}</div>
      <div className="mt-0.5 text-ui-sm">{value}</div>
    </div>
  );
}
