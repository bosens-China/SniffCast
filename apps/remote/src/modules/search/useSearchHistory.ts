import { useCallback, useEffect, useState } from "react";
import type { CatalogSearchHistoryItem } from "@sniffcast/shared";
import { remoteApi } from "@/modules/hooks/client";

export function useSearchHistory(
  wsConnected: boolean,
  showToast: (message: string, isError?: boolean) => void
) {
  const [items, setItems] = useState<CatalogSearchHistoryItem[]>([]);
  const [loading, setLoading] = useState(false);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const res = await remoteApi.listSearchHistory();
      setItems(res.items ?? []);
    } catch {
      // Non-fatal while gateway reconnects
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    if (wsConnected) {
      void refresh();
    }
  }, [wsConnected, refresh]);

  const removeItem = useCallback(
    async (query: string) => {
      const clean = query.trim();
      if (!clean) return;
      try {
        const res = await remoteApi.deleteSearchHistory(clean);
        setItems(res.items ?? []);
      } catch (err) {
        showToast(err instanceof Error ? err.message : String(err), true);
      }
    },
    [showToast]
  );

  const clearAll = useCallback(async () => {
    try {
      const res = await remoteApi.deleteSearchHistory();
      setItems(res.items ?? []);
      showToast("已清空搜索历史");
    } catch (err) {
      showToast(err instanceof Error ? err.message : String(err), true);
    }
  }, [showToast]);

  return {
    items,
    loading,
    refresh,
    removeItem,
    clearAll,
  };
}
