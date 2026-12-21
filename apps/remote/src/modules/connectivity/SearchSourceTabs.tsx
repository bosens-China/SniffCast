import type { CatalogConnectivityResponse, CatalogConnectivitySourceId } from "@sniffcast/shared";
import { Card, CardContent } from "@sniffcast/ui/card";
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
  isTouch,
  onSelectTab,
}: {
  tabs: SearchTabItem[];
  selectedTab: SearchSourceTab;
  isTouch: boolean;
  onSelectTab: (tab: SearchSourceTab) => void;
}) {
  return (
    <div
      role="tablist"
      aria-label="搜索片源筛选"
      className="flex w-full items-center justify-between gap-0.5 rounded-lg border border-border bg-muted/50 p-1 sm:justify-start sm:gap-1 lg:p-0.5"
    >
      {tabs.map((tab) => {
        const active = selectedTab === tab.id;
        return (
          <button
            key={tab.id}
            type="button"
            role="tab"
            aria-selected={active}
            title={tab.unreachable ? `${tab.label} 当前无法连接` : undefined}
            onClick={() => onSelectTab(tab.id)}
            className={cn(
              "inline-flex flex-auto cursor-pointer items-center justify-center gap-1 rounded-md font-medium whitespace-nowrap transition-colors sm:flex-none",
              isTouch
                ? "min-h-9 px-1.5 py-1.5 text-[11px] sm:px-3 sm:text-xs"
                : "min-h-7 px-2.5 py-1 text-xs",
              active
                ? "bg-card text-foreground shadow-2xs"
                : tab.unreachable
                  ? "text-muted-foreground/60 hover:text-muted-foreground"
                  : "text-muted-foreground hover:text-foreground"
            )}
          >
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
          </button>
        );
      })}
    </div>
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
