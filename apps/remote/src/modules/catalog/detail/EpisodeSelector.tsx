import { useMemo, useState } from "react";
import type { CatalogEpisodeItem } from "@sniffcast/shared";
import { ArrowUpDown, Check, Loader2, Play, SkipForward } from "lucide-react";
import { Badge } from "@sniffcast/ui/badge";
import { Button } from "@sniffcast/ui/button";
import { Card, CardContent } from "@sniffcast/ui/card";
import { cn } from "@sniffcast/ui/utils";
import { useViewport } from "@/modules/viewport/useViewport";

const CHUNK_SIZE = 50;

interface EpisodeSelectorProps {
  episodes: CatalogEpisodeItem[];
  seasons: number[];
  watchedUrls: string[];
  lastWatchedUrl: string;
  lastWatchedLabel: string;
  playingEpisodeUrl?: string | null;
  castingTargetKey?: string | null;
  onPlayEpisode: (episode: CatalogEpisodeItem) => void;
}

export function EpisodeSelector({
  episodes,
  seasons,
  watchedUrls,
  lastWatchedUrl,
  lastWatchedLabel,
  playingEpisodeUrl,
  castingTargetKey,
  onPlayEpisode,
}: EpisodeSelectorProps) {
  const { isDesktop } = useViewport();
  const isTouch = !isDesktop;
  const seasonList = useMemo(() => {
    if (seasons.length > 0) return seasons;
    return Array.from(new Set(episodes.map((ep) => ep.season))).sort((a, b) => a - b);
  }, [episodes, seasons]);

  const lastWatchedIndex = useMemo(
    () => (lastWatchedUrl ? episodes.findIndex((ep) => ep.url === lastWatchedUrl) : -1),
    [episodes, lastWatchedUrl]
  );
  const lastWatchedEpisode = lastWatchedIndex >= 0 ? episodes[lastWatchedIndex] : null;
  const nextEpisode =
    lastWatchedIndex >= 0 && lastWatchedIndex + 1 < episodes.length
      ? episodes[lastWatchedIndex + 1]
      : null;

  const initialSeason = lastWatchedEpisode?.season ?? seasonList[0] ?? 1;
  const [selectedSeason, setSelectedSeason] = useState<number>(initialSeason);
  const [reversed, setReversed] = useState(false);

  const activeSeason = seasonList.includes(selectedSeason)
    ? selectedSeason
    : (seasonList[0] ?? 1);

  const seasonEpisodes = useMemo(
    () => episodes.filter((ep) => ep.season === activeSeason),
    [episodes, activeSeason]
  );

  const chunks = useMemo(() => {
    const list: Array<{ label: string; items: CatalogEpisodeItem[] }> = [];
    for (let i = 0; i < seasonEpisodes.length; i += CHUNK_SIZE) {
      const start = i + 1;
      const end = Math.min(i + CHUNK_SIZE, seasonEpisodes.length);
      list.push({
        label: `${start}-${end}`,
        items: seasonEpisodes.slice(i, end),
      });
    }
    return list;
  }, [seasonEpisodes]);

  const defaultChunkIdx = useMemo(() => {
    if (!lastWatchedUrl) return 0;
    const idx = seasonEpisodes.findIndex((ep) => ep.url === lastWatchedUrl);
    return idx >= 0 ? Math.floor(idx / CHUNK_SIZE) : 0;
  }, [seasonEpisodes, lastWatchedUrl]);

  const [selectedChunk, setSelectedChunk] = useState<number>(defaultChunkIdx);
  const activeChunkIdx =
    selectedChunk >= 0 && selectedChunk < chunks.length ? selectedChunk : 0;

  const visibleEpisodes = useMemo(() => {
    const base = chunks[activeChunkIdx]?.items ?? seasonEpisodes;
    return reversed ? [...base].reverse() : base;
  }, [chunks, activeChunkIdx, seasonEpisodes, reversed]);

  const watchedSet = useMemo(() => new Set(watchedUrls), [watchedUrls]);

  const handleSelectSeason = (season: number) => {
    setSelectedSeason(season);
    setSelectedChunk(0);
  };

  const handleToggleReverse = () => {
    const next = !reversed;
    setReversed(next);
    if (chunks.length > 1) {
      setSelectedChunk(next ? chunks.length - 1 : 0);
    }
  };

  return (
    <Card className="border-border bg-card">
      <CardContent className="space-y-3 p-3.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-semibold text-foreground">
              选集播放 · 4k影视
            </span>
            <Badge variant="secondary" className="px-1.5 py-0 text-[10px] tabular-nums">
              共 {episodes.length} 集
            </Badge>
            {watchedSet.size > 0 ? (
              <span className="text-[11px] text-muted-foreground tabular-nums">
                已看 {watchedSet.size} 集
              </span>
            ) : null}
          </div>

          <Button
            type="button"
            variant="ghost"
            size="sm"
            className={cn(
              "gap-1 text-xs text-muted-foreground hover:text-foreground",
              isTouch ? "h-9 px-2.5" : "h-7 px-2"
            )}
            onClick={handleToggleReverse}
          >
            <ArrowUpDown className="size-3.5" />
            <span>{reversed ? "倒序" : "正序"}</span>
          </Button>
        </div>

        {lastWatchedEpisode ? (
          <div className="flex flex-wrap items-center gap-2 rounded-xl border border-border/80 bg-muted/40 px-3 py-2">
            <button
              type="button"
              onClick={() => onPlayEpisode(lastWatchedEpisode)}
              className={cn(
                "inline-flex min-w-0 cursor-pointer items-center gap-1.5 text-xs font-medium text-foreground transition-opacity hover:opacity-80",
                isTouch ? "min-h-9" : "min-h-7"
              )}
            >
              <span className="size-2 shrink-0 rounded-full bg-emerald-500" />
              <span className="truncate">
                上次看到：{lastWatchedLabel || lastWatchedEpisode.label}
              </span>
            </button>
            <div className="flex w-full shrink-0 items-center justify-end gap-1.5 sm:ml-auto sm:w-auto">
              <Button
                type="button"
                size="sm"
                variant="secondary"
                className={cn(
                  "flex-1 text-xs sm:flex-none",
                  isTouch ? "h-9 px-3" : "h-7 px-2.5"
                )}
                onClick={() => onPlayEpisode(lastWatchedEpisode)}
              >
                <Play className="size-3 fill-current" />
                继续播放
              </Button>
              {nextEpisode ? (
                <Button
                  type="button"
                  size="sm"
                  variant="default"
                  className={cn(
                    "flex-1 text-xs sm:flex-none",
                    isTouch ? "h-9 px-3" : "h-7 px-2.5"
                  )}
                  onClick={() => onPlayEpisode(nextEpisode)}
                >
                  <SkipForward className="size-3" />
                  下一集
                </Button>
              ) : null}
            </div>
          </div>
        ) : null}

        {seasonList.length > 1 ? (
          <div
            role="tablist"
            aria-label="分季切换"
            className="flex flex-nowrap items-center gap-1.5 overflow-x-auto pb-0.5 sm:flex-wrap sm:overflow-visible sm:pb-0"
          >
            {seasonList.map((season) => {
              const active = season === activeSeason;
              return (
                <button
                  key={season}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => handleSelectSeason(season)}
                  className={cn(
                    "shrink-0 cursor-pointer rounded-lg border py-1 text-xs font-medium transition-colors",
                    isTouch ? "min-h-9 px-3" : "min-h-7 px-2.5",
                    active
                      ? "border-primary bg-primary text-primary-foreground"
                      : "border-border bg-muted/40 text-muted-foreground hover:text-foreground"
                  )}
                >
                  第 {season} 季
                </button>
              );
            })}
          </div>
        ) : null}

        {chunks.length > 1 ? (
          <div className="flex flex-nowrap items-center gap-1.5 overflow-x-auto pb-0.5 sm:flex-wrap sm:overflow-visible sm:pb-0">
            {chunks.map((chunk, idx) => {
              const active = idx === activeChunkIdx;
              return (
                <button
                  key={chunk.label}
                  type="button"
                  onClick={() => setSelectedChunk(idx)}
                  className={cn(
                    "shrink-0 cursor-pointer rounded-md font-medium tabular-nums transition-colors",
                    isTouch
                      ? "min-h-9 px-3 py-1 text-xs"
                      : "min-h-7 px-2 py-0.5 text-[11px]",
                    active
                      ? "bg-secondary text-foreground"
                      : "text-muted-foreground hover:bg-muted/60 hover:text-foreground"
                  )}
                >
                  {chunk.label}
                </button>
              );
            })}
          </div>
        ) : null}

        <div className="grid grid-cols-4 gap-2 sm:grid-cols-6 sm:gap-1.5 lg:grid-cols-6 xl:grid-cols-8">
          {visibleEpisodes.map((ep) => {
            const isCasting = Boolean(castingTargetKey && ep.url === castingTargetKey);
            const isPlaying = Boolean(playingEpisodeUrl && ep.url === playingEpisodeUrl);
            const isLast = Boolean(lastWatchedUrl && ep.url === lastWatchedUrl);
            const isWatched = isPlaying || isLast || watchedSet.has(ep.url);
            return (
              <button
                key={ep.id || ep.url}
                type="button"
                disabled={isCasting}
                onClick={() => onPlayEpisode(ep)}
                title={
                  isCasting
                    ? `${ep.label}（正在后台解析并投屏...）`
                    : isPlaying
                      ? `${ep.label}（正在电视播放）`
                      : isLast
                        ? `${ep.label}（上次看到 · 点击继续）`
                        : isWatched
                          ? `${ep.label}（已观看 · 点击重播）`
                          : `直接投屏 ${ep.label}`
                }
                className={cn(
                  "relative flex cursor-pointer items-center justify-center gap-1 rounded-lg border px-2 text-xs transition-colors active:scale-95 disabled:cursor-wait",
                  isTouch ? "h-11 sm:h-10" : "h-9",
                  isCasting
                    ? "border-primary bg-primary text-primary-foreground font-semibold"
                    : isPlaying
                      ? "border-emerald-500/70 bg-emerald-500/10 font-semibold text-foreground"
                      : isLast
                        ? "border-primary bg-primary/10 font-semibold text-foreground"
                        : isWatched
                          ? "border-border/70 bg-muted/60 text-muted-foreground hover:border-border hover:text-foreground"
                          : "border-border bg-background text-foreground hover:bg-muted/50"
                )}
              >
                {isCasting ? (
                  <Loader2 className="size-3 shrink-0 animate-spin" />
                ) : null}
                <span className="truncate">{ep.label}</span>
                {!isCasting && isPlaying ? (
                  <span
                    className="size-1.5 shrink-0 animate-pulse rounded-full bg-emerald-500"
                    aria-label="正在播放"
                  />
                ) : !isCasting && isLast ? (
                  <span
                    className="size-1.5 shrink-0 rounded-full bg-emerald-500"
                    aria-label="上次看到"
                  />
                ) : !isCasting && isWatched ? (
                  <Check
                    className="size-3 shrink-0 text-emerald-500"
                    aria-label="已看"
                  />
                ) : null}
              </button>
            );
          })}
        </div>
      </CardContent>
    </Card>
  );
}
