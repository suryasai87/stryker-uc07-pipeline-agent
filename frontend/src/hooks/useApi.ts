import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, apiGet, isEnvelope } from "../lib/api";
import type { Source } from "../lib/types";

export interface ApiState<T> {
  data: T | null;
  /** Which tier served the read (null for non-envelope endpoints such as /api/me). */
  source: Source | null;
  as_of: string | null;
  degraded_reason: string | null;
  loading: boolean;
  error: ApiError | null;
  /** Re-fetch (keeps the previous data on screen while loading). */
  reload: () => void;
}

/**
 * GET an /api path and unwrap the read Envelope. `path = null` skips the request (e.g. until a
 * required id is known). Re-fetches when `path` or any `deps` change; ignores stale responses.
 */
export function useApi<T>(path: string | null, deps: unknown[] = []): ApiState<T> {
  const [state, setState] = useState<Omit<ApiState<T>, "reload">>({
    data: null, source: null, as_of: null, degraded_reason: null, loading: path !== null, error: null,
  });
  const seq = useRef(0);
  const [tick, setTick] = useState(0);
  const reload = useCallback(() => setTick((t) => t + 1), []);

  useEffect(() => {
    if (path === null) {
      setState((s) => ({ ...s, loading: false }));
      return;
    }
    const my = ++seq.current;
    setState((s) => ({ ...s, loading: true, error: null }));
    apiGet<unknown>(path)
      .then((body) => {
        if (my !== seq.current) return;
        if (isEnvelope(body)) {
          setState({
            data: body.data as T, source: body.source, as_of: body.as_of ?? null,
            degraded_reason: body.degraded_reason ?? null, loading: false, error: null,
          });
        } else {
          setState({ data: body as T, source: null, as_of: null, degraded_reason: null, loading: false, error: null });
        }
      })
      .catch((e: unknown) => {
        if (my !== seq.current) return;
        const err = e instanceof ApiError ? e : new ApiError(0, e instanceof Error ? e.message : String(e), "client");
        setState((s) => ({ ...s, loading: false, error: err }));
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, tick, ...deps]);

  return { ...state, reload };
}
