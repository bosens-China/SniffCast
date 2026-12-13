import { THEME_MODE_LABELS, type ThemeMode } from "@sniffcast/shared";
import { Cpu, Monitor, Moon, Radio, Settings2, Sun } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

interface RemoteHeaderProps {
  baseUrl: string;
  wsConnected: boolean;
  themeMode: ThemeMode;
  onChangeTheme: (mode: ThemeMode) => void;
  onOpenCapabilities: () => void;
  onOpenSettings: () => void;
}

const THEME_OPTIONS: Array<{
  mode: ThemeMode;
  label: string;
  Icon: typeof Sun;
}> = [
  { mode: "light", label: THEME_MODE_LABELS.light, Icon: Sun },
  { mode: "dark", label: THEME_MODE_LABELS.dark, Icon: Moon },
  { mode: "system", label: THEME_MODE_LABELS.system, Icon: Monitor },
];

export function RemoteHeader({
  baseUrl,
  wsConnected,
  themeMode,
  onChangeTheme,
  onOpenCapabilities,
  onOpenSettings,
}: RemoteHeaderProps) {
  return (
    <header className="flex flex-col gap-3 rounded-2xl border border-border bg-card px-4 py-3.5 shadow-2xs sm:flex-row sm:items-center sm:justify-between">
      <div className="flex items-center gap-3 min-w-0">
        <div className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-primary text-primary-foreground shadow-xs">
          <Radio className="size-5" />
        </div>
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-base font-bold tracking-tight text-foreground">
              SniffCast 嗅投
            </h1>
            <Badge
              variant="secondary"
              className="font-mono text-[11px]"
            >
              <span
                className={cn(
                  "size-1.5 rounded-full",
                  wsConnected ? "bg-emerald-500" : "bg-muted-foreground"
                )}
              />
              <span className="truncate max-w-[210px] sm:max-w-none">
                {baseUrl}
              </span>
            </Badge>
          </div>
          <p className="mt-0.5 text-xs text-muted-foreground">
            局域网沙发遥控台 · 支持手机与桌面浏览器同步控播
          </p>
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 sm:justify-end">
        <div
          role="group"
          aria-label="主题模式"
          className="inline-flex items-center rounded-lg border border-border bg-muted/60 p-0.5"
        >
          {THEME_OPTIONS.map(({ mode, label, Icon }) => {
            const active = themeMode === mode;
            return (
              <button
                key={mode}
                type="button"
                title={`主题：${label}`}
                aria-label={`主题：${label}`}
                aria-pressed={active}
                onClick={() => onChangeTheme(mode)}
                className={cn(
                  "inline-flex h-7 items-center justify-center gap-1 rounded-md px-2 text-[11px] font-medium transition-colors cursor-pointer",
                  active
                    ? "bg-card text-foreground shadow-2xs"
                    : "text-muted-foreground hover:text-foreground"
                )}
              >
                <Icon className="size-3.5" />
                <span className="hidden md:inline">{label}</span>
              </button>
            );
          })}
        </div>

        <div className="flex items-center gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onOpenCapabilities}
          >
            <Cpu className="size-3.5" />
            解码能力
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onOpenSettings}
          >
            <Settings2 className="size-3.5" />
            设置
          </Button>
        </div>
      </div>
    </header>
  );
}
