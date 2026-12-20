import { type ReactNode, type RefObject, useState } from "react";
import type { CatalogSearchHistoryItem } from "@sniffcast/shared";
import { ArrowLeft, ClipboardPaste, Link2, Loader2, Search, X } from "lucide-react";
import { Button } from "@sniffcast/ui/button";
import { Input } from "@sniffcast/ui/input";
import { cn } from "@sniffcast/ui/utils";
import type { SmartInputIntent } from "@/modules/catalog/helpers";
import { SearchHistoryPopover } from "@/modules/search/SearchHistoryPopover";

interface SearchCommandRowProps {
  isMobile: boolean;
  isDesktop: boolean;
  queryOrUrl: string;
  onChangeQuery: (value: string) => void;
  intent: SmartInputIntent;
  submitBusy: boolean;
  pasting: boolean;
  clipboardSupported: boolean;
  actionLabel: string;
  searchHistory: CatalogSearchHistoryItem[];
  onRemoveSearchHistory?: (query: string) => void;
  onClearSearchHistory?: () => void;
  onSubmit: () => void;
  onSelectHistory: (query: string) => void;
  onPaste: () => void;
  onCancelMobileSearch?: () => void;
  onHistoryOpenChange?: (open: boolean) => void;
  hideInlineHistoryPopover?: boolean;
  localCastSlot?: ReactNode;
  inputRef?: RefObject<HTMLInputElement | null>;
}

/** Shared search/URL command input row tailored to phone (compact icon actions) vs tablet/PC. */
export function SearchCommandRow({
  isMobile,
  isDesktop,
  queryOrUrl,
  onChangeQuery,
  intent,
  submitBusy,
  pasting,
  clipboardSupported,
  actionLabel,
  searchHistory,
  onRemoveSearchHistory,
  onClearSearchHistory,
  onSubmit,
  onSelectHistory,
  onPaste,
  onCancelMobileSearch,
  onHistoryOpenChange,
  hideInlineHistoryPopover = false,
  localCastSlot,
  inputRef,
}: SearchCommandRowProps) {
  const [historyOpen, setHistoryOpen] = useState(false);
  const updateHistoryOpen = (next: boolean) => {
    setHistoryOpen(next);
    onHistoryOpenChange?.(next);
  };
  const showPasteButton = clipboardSupported && !queryOrUrl;

  const inputRightPadding = queryOrUrl
    ? "pr-10"
    : showPasteButton
      ? isMobile
        ? "pr-11"
        : isDesktop
          ? "pr-18"
          : "pr-20"
      : "pr-3";

  return (
    <div className="flex items-center gap-2">
      {isMobile && onCancelMobileSearch ? (
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="-ml-1 size-10 shrink-0 text-muted-foreground hover:text-foreground"
          onClick={onCancelMobileSearch}
          aria-label="取消搜索"
          title="返回"
        >
          <ArrowLeft className="size-4" />
        </Button>
      ) : null}

      <div className="relative flex min-w-0 flex-1 items-center">
        <span className="pointer-events-none absolute left-3 text-muted-foreground">
          {intent === "url" ? (
            <Link2 className="size-4" />
          ) : (
            <Search className="size-4" />
          )}
        </span>
        <Input
          ref={inputRef}
          type="text"
          value={queryOrUrl}
          onFocus={() => updateHistoryOpen(true)}
          onBlur={() => updateHistoryOpen(false)}
          onChange={(e) => onChangeQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              updateHistoryOpen(false);
              onSubmit();
            }
            if (e.key === "Escape") {
              updateHistoryOpen(false);
              onCancelMobileSearch?.();
            }
          }}
          placeholder="搜片名或贴链接"
          className={cn(
            "pl-9",
            isMobile ? "h-10 text-base" : isDesktop ? "h-9.5 text-sm" : "h-10 text-sm",
            inputRightPadding
          )}
          aria-label="搜索片名或输入视频链接"
        />
        {!hideInlineHistoryPopover ? (
          <SearchHistoryPopover
            open={historyOpen && intent !== "url"}
            items={searchHistory}
            filterText={queryOrUrl}
            onSelect={(q) => {
              updateHistoryOpen(false);
              onSelectHistory(q);
            }}
            onRemove={(q) => onRemoveSearchHistory?.(q)}
            onClearAll={() => {
              onClearSearchHistory?.();
              updateHistoryOpen(false);
            }}
          />
        ) : null}
        {queryOrUrl ? (
          <button
            type="button"
            onClick={() => onChangeQuery("")}
            className="absolute right-1.5 inline-flex size-8 cursor-pointer items-center justify-center rounded-md text-muted-foreground hover:text-foreground"
            aria-label="清空输入"
          >
            <X className="size-4" />
          </button>
        ) : showPasteButton ? (
          <button
            type="button"
            disabled={pasting}
            onClick={onPaste}
            className={cn(
              "absolute right-1.5 inline-flex cursor-pointer items-center justify-center rounded-md border border-border bg-secondary text-secondary-foreground transition-colors hover:bg-secondary/80 disabled:opacity-50",
              isMobile
                ? "size-8.5"
                : isDesktop
                  ? "h-7 gap-1 px-2 text-xs font-medium"
                  : "h-8.5 gap-1 px-2.5 text-xs font-medium"
            )}
            title="从剪贴板粘贴并搜索或解析"
            aria-label="粘贴"
          >
            <ClipboardPaste className="size-3.5" />
            {isMobile ? null : <span>粘贴</span>}
          </button>
        ) : null}
      </div>

      <Button
        type="button"
        size={isMobile ? "icon" : "default"}
        className={cn(
          "shrink-0",
          isMobile ? "size-10" : isDesktop ? "h-9.5 px-4 text-xs" : "h-10 px-4 text-xs"
        )}
        disabled={intent === "empty" || submitBusy}
        onClick={() => {
          updateHistoryOpen(false);
          onSubmit();
        }}
        aria-label={actionLabel}
        title={actionLabel}
      >
        {submitBusy ? (
          <Loader2 className="size-4 animate-spin" />
        ) : intent === "url" ? (
          <Link2 className="size-4" />
        ) : (
          <Search className="size-4" />
        )}
        {isMobile ? null : <span>{actionLabel}</span>}
      </Button>

      {localCastSlot}
    </div>
  );
}
