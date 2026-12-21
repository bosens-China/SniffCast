import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { CatalogConnectivityResponse, CatalogSiteConnectivityStatus } from "@sniffcast/shared";
import { remoteApi } from "@/modules/hooks/client";

export interface SourceConnectivityState {
  checking: boolean;
  report: CatalogConnectivityResponse | null;
  unreachable: CatalogSiteConnectivityStatus[];
  dismissed: boolean;
  recheck: () => Promise<void>;
  dismiss: () => void;
}

/** Check catalog domain reachability from the gateway whenever the H5 app opens. */
export function useSourceConnectivity(): SourceConnectivityState {
  const [checking, setChecking] = useState(false);
  const [report, setReport] = useState<CatalogConnectivityResponse | null>(null);
  const [dismissed, setDismissed] = useState(false);
  const seqRef = useRef(0);
  const mountedRef = useRef(true);

  const recheck = useCallback(async () => {
    const seq = ++seqRef.current;
    setChecking(true);
    try {
      const next = await remoteApi.checkCatalogConnectivity();
      if (!mountedRef.current || seqRef.current !== seq) return;
      setReport(next);
      if (!next.all_ok) {
        setDismissed(false);
      }
    } catch {
      // Gateway offline/unreachable is already surfaced by PwaStatusBar.
    } finally {
      if (mountedRef.current && seqRef.current === seq) {
        setChecking(false);
      }
    }
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    void recheck();
    return () => {
      mountedRef.current = false;
      seqRef.current += 1;
    };
  }, [recheck]);

  const unreachable = useMemo(
    () => (report?.sources ?? []).filter((item) => !item.ok),
    [report]
  );

  const dismiss = useCallback(() => {
    setDismissed(true);
  }, []);

  return { checking, report, unreachable, dismissed, recheck, dismiss };
}
