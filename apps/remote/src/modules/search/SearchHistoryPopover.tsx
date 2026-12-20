import type { CatalogSearchHistoryItem } from "@sniffcast/shared";
import { Clock, Trash2, X } from "lucide-react";

interface SearchHistoryPopoverProps {
  open: boolean;
  items: CatalogSearchHistoryItem[];
  filterText?: string;
  inline?: boolean;
  onSelect: (query: string) => void;
  onRemove: (query: string) => void;
  onClearAll: () => void;
}

export function SearchHistoryPopover({
  open,
  items,
  filterText = "",
  inline = false,
  onSelect,
  onRemove,
  onClearAll,
}: SearchHistoryPopoverProps) {
  if (!open || items.length === 0) return null;

  const cleanFilter = filterText.trim().toLowerCase();
  const visible = cleanFilter
    ? items.filter((it) => it.query.toLowerCase().includes(cleanFilter))
    : items;

  if (visible.length === 0) return null;

  return (
    <div
      role="listbox"
      aria-label="最近搜索记录"
      onMouseDown={(event) => event.preventDefault()}
      className={
        inline
          ? "w-full rounded-xl border border-border bg-card p-3 shadow-xs"
          : "absolute inset-x-0 top-full z-40 mt-1.5 rounded-xl border border-border bg-card p-3 shadow-lg"
      }
    >
      <div className="mb-2 flex items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1.5 text-[11px] font-medium text-muted-foreground">
          <Clock className="size-3" />
          最近搜索
        </span>
        <button
          type="button"
          onClick={onClearAll}
          className="inline-flex cursor-pointer items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
        >
          <Trash2 className="size-3" />
          清空
        </button>
      </div>

      <div className="flex flex-wrap gap-1.5">
        {visible.map((item) => (
          <div
            key={item.query}
            className="inline-flex max-w-full items-center rounded-lg border border-border/70 bg-muted/50 text-xs text-foreground transition-colors hover:border-border hover:bg-muted"
          >
            <button
              type="button"
              onClick={() => onSelect(item.query)}
              className="min-h-9 max-w-[200px] cursor-pointer truncate py-1.5 pr-1.5 pl-3 text-left sm:min-h-7 sm:py-1 sm:pl-2.5"
              title={item.query}
            >
              {item.query}
            </button>
            <button
              type="button"
              onClick={() => onRemove(item.query)}
              aria-label={`删除搜索记录 ${item.query}`}
              title="删除该条记录"
              className="mr-0.5 inline-flex size-8 shrink-0 cursor-pointer items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-background/80 hover:text-foreground sm:size-6"
            >
              <X className="size-3.5 sm:size-3" />
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
