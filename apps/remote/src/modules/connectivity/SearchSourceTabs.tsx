import type { CatalogConnectivityResponse, CatalogConnectivitySourceId } from "@sniffcast/shared";
import { Card, CardContent } from "@sniffcast/ui/card";
import { SegmentedTabs } from "@sniffcast/ui/tabs";
import { cn } from "@sniffcast/ui/utils";
import type { SearchSourceTab } from "@/modules/routing/routes";

export interface SearchTabItem {
  id: SearchSourceTab;
  label: string;
  count: string;
  unreachable?: boolean;
}

export function isSearchSourceUnreachable(
  sourceId: CatalogConnectivitySourceId,
  itemCount: number,
  errors: Record<string, string>,
  report?: CatalogConnectivityResponse | null,
  hasSearchResult = false
): boolean {
  if (itemCount > 0) return false;
  if (errors[sourceId]) return true;
  if (hasSearchResult) return false;
  const probed = report?.sources.find((item) => item.id === sourceId);
  return Boolean(probed && !probed.ok);
}

export function SearchSourceTabs({
  tabs,
  selectedTab,
  onSelectTab,
}: {
  tabs: SearchTabItem[];
  selectedTab: SearchSourceTab;
  onSelectTab: (tab: SearchSourceTab) => void;
}) {
  return (
    <SegmentedTabs
      value={selectedTab}
      onValueChange={onSelectTab}
      ariaLabel="搜索片源筛选"
      stretchMobile
      items={tabs.map((tab) => ({
        value: tab.id,
        title: tab.unreachable ? `${tab.label} 当前无法连接` : undefined,
        className: tab.unreachable
          ? "text-muted-foreground/60 hover:text-muted-foreground"
          : undefined,
        label: (
          <>
            {tab.unreachable ? (
              <span
                className="size-1.5 shrink-0 rounded-full bg-amber-500"
                aria-hidden="true"
              />
            ) : null}
            <span>{tab.label}</span>
            <span
              className={cn(
                "rounded-full bg-muted px-1 text-[10px] tabular-nums sm:px-1.5",
                tab.unreachable ? "text-muted-foreground/60" : "text-muted-foreground"
              )}
            >
              {tab.count}
            </span>
          </>
        ),
      }))}
    />
  );
}

export function UnreachableSourceNotice({ label }: { label: string }) {
  return (
    <Card className="border-border bg-card">
      <CardContent className="flex items-center justify-center gap-2 py-8 text-center text-xs text-muted-foreground">
        <span className="size-2 shrink-0 rounded-full bg-amber-500" aria-hidden="true" />
        <span>当前无法连接 {label}，请确认网络或代理已开启后刷新页面。</span>
      </CardContent>
    </Card>
  );
}
