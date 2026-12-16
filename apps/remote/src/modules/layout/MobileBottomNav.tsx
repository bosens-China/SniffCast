import { Compass, History, Link2, Loader2 } from "lucide-react";
import { cn } from "@sniffcast/ui/utils";
import type { RemoteSection } from "./types";

interface MobileBottomNavProps {
  activeSection: RemoteSection;
  onSelectSection: (section: RemoteSection) => void;
  sniffActive: boolean;
  historyCount: number;
}

export function MobileBottomNav({
  activeSection,
  onSelectSection,
  sniffActive,
  historyCount,
}: MobileBottomNavProps) {
  const items: Array<{
    id: RemoteSection;
    label: string;
    Icon: typeof Compass;
    spinning?: boolean;
    badge?: number;
  }> = [
    { id: "discover", label: "发现", Icon: Compass },
    {
      id: "sniff",
      label: "解析",
      Icon: sniffActive ? Loader2 : Link2,
      spinning: sniffActive,
    },
    {
      id: "history",
      label: "历史",
      Icon: History,
      badge: historyCount > 0 ? historyCount : undefined,
    },
  ];

  return (
    <nav
      aria-label="移动端底部导航"
      className="fixed inset-x-0 bottom-0 z-30 border-t border-border bg-card/95 pb-[env(safe-area-inset-bottom)] backdrop-blur-md md:hidden"
    >
      <div className="grid grid-cols-3">
        {items.map(({ id, label, Icon, spinning, badge }) => {
          const active = activeSection === id;
          return (
            <button
              key={id}
              type="button"
              onClick={() => onSelectSection(id)}
              className={cn(
                "relative flex h-13 cursor-pointer flex-col items-center justify-center gap-0.5 text-[11px] font-medium transition-colors",
                active
                  ? "text-foreground"
                  : "text-muted-foreground hover:text-foreground"
              )}
            >
              <Icon className={cn("size-4", spinning && "animate-spin")} />
              <span>{label}</span>
              {badge ? (
                <span className="absolute top-1.5 right-[calc(50%-20px)] rounded-full bg-muted px-1 text-[9px] text-muted-foreground tabular-nums">
                  {badge > 99 ? "99+" : badge}
                </span>
              ) : null}
            </button>
          );
        })}
      </div>
    </nav>
  );
}
