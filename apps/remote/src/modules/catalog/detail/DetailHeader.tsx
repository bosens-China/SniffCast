import { useState } from "react";
import type { CatalogCard, CatalogDetailResponse } from "@sniffcast/shared";
import { ChevronDown, ChevronUp, Film, Star } from "lucide-react";
import { Badge } from "@sniffcast/ui/badge";
import { Card, CardContent } from "@sniffcast/ui/card";
import { cn } from "@sniffcast/ui/utils";

interface DetailHeaderProps {
  seed: CatalogCard | null;
  detail: CatalogDetailResponse | null;
  loading: boolean;
}

export function DetailHeader({ seed, detail, loading }: DetailHeaderProps) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(false);

  const title = detail?.title || seed?.title || "影片详情";
  const year = detail?.year || seed?.year || "";
  const rating = detail?.rating || seed?.rating || "";
  const posterUrl = detail?.poster_url || seed?.poster_url || "";
  const imgFailed = Boolean(posterUrl && failedSrc === posterUrl);

  const episodeCount = detail?.episodes?.length ?? 0;
  const mediaKind =
    episodeCount > 1
      ? "drama"
      : detail?.media_kind && detail.media_kind !== "unknown"
        ? detail.media_kind
        : seed?.media_kind ?? "unknown";
  const mediaKindLabel =
    mediaKind === "drama" ? "剧集" : mediaKind === "movie" ? "电影" : "";

  const releaseDate = detail?.release_date?.trim() || "";
  const dateLabel = releaseDate || year;
  const synopsis = detail?.synopsis?.trim() || "";
  const canExpandSynopsis = synopsis.length > 80;
  const cast = (detail?.cast ?? []).filter(Boolean);
  const aliases = detail?.aliases?.trim() || "";
  const tags = Array.from(new Set((detail?.tags ?? []).filter(Boolean))).slice(0, 4);

  return (
    <Card className="border-border bg-card">
      <CardContent className="flex items-start gap-3.5 p-3.5 sm:gap-4 sm:p-4 lg:flex-col">
        {posterUrl && !imgFailed ? (
          <img
            src={posterUrl}
            alt={title}
            onError={() => setFailedSrc(posterUrl)}
            className="aspect-[2/3] w-22 shrink-0 rounded-xl border border-border/70 bg-muted object-cover sm:w-28 lg:mx-auto lg:w-44"
          />
        ) : (
          <div className="flex aspect-[2/3] w-22 shrink-0 items-center justify-center rounded-xl border border-border/70 bg-muted text-muted-foreground/60 sm:w-28 lg:mx-auto lg:w-44">
            <Film className="size-7" />
          </div>
        )}

        <div className="min-w-0 flex-1 space-y-2">
          <div className="space-y-1.5">
            <h2 className="text-base leading-snug font-semibold text-foreground sm:text-lg">
              {title}
            </h2>

            <div className="flex flex-wrap items-center gap-1.5">
              {rating ? (
                <Badge variant="secondary" className="gap-1 px-1.5 py-0 text-[11px]">
                  <Star className="size-3 fill-amber-400 text-amber-400" />
                  豆瓣 {rating}
                </Badge>
              ) : null}
              {mediaKindLabel ? (
                <Badge variant="secondary" className="px-1.5 py-0 text-[11px]">
                  {mediaKindLabel}
                </Badge>
              ) : null}
              {dateLabel ? (
                <Badge variant="outline" className="px-1.5 py-0 text-[11px]">
                  {dateLabel}
                </Badge>
              ) : null}
              {episodeCount > 1 ? (
                <Badge variant="outline" className="px-1.5 py-0 text-[11px] tabular-nums">
                  共 {episodeCount} 集
                </Badge>
              ) : null}
              {tags.map((tag) => (
                <Badge
                  key={tag}
                  variant="outline"
                  className="px-1.5 py-0 text-[10px] text-muted-foreground"
                >
                  {tag}
                </Badge>
              ))}
            </div>
          </div>

          {synopsis ? (
            <div className="space-y-1">
              <p
                className={cn(
                  "text-xs leading-relaxed text-muted-foreground",
                  !expanded && canExpandSynopsis && "line-clamp-3"
                )}
              >
                {synopsis}
              </p>
              {canExpandSynopsis ? (
                <button
                  type="button"
                  onClick={() => setExpanded((prev) => !prev)}
                  className="-mx-1.5 inline-flex min-h-9 cursor-pointer items-center gap-0.5 rounded-md px-2 py-1 text-xs font-medium text-foreground/80 transition-colors hover:bg-muted/60 hover:text-foreground lg:min-h-6 lg:px-1.5 lg:text-[11px]"
                >
                  {expanded ? (
                    <>
                      <span>收起</span>
                      <ChevronUp className="size-3" />
                    </>
                  ) : (
                    <>
                      <span>展开简介</span>
                      <ChevronDown className="size-3" />
                    </>
                  )}
                </button>
              ) : null}
            </div>
          ) : loading ? (
            <div className="space-y-1.5 pt-0.5">
              <div className="h-3 w-full animate-pulse rounded bg-muted" />
              <div className="h-3 w-4/5 animate-pulse rounded bg-muted" />
            </div>
          ) : null}

          {cast.length > 0 || aliases ? (
            <div className="space-y-0.5 border-t border-border/60 pt-2 text-[11px] text-muted-foreground">
              {cast.length > 0 ? (
                <p className="line-clamp-1">
                  <span className="font-medium text-foreground/80">主演：</span>
                  {cast.join(" / ")}
                </p>
              ) : null}
              {aliases ? (
                <p className="line-clamp-1">
                  <span className="font-medium text-foreground/80">又名：</span>
                  {aliases}
                </p>
              ) : null}
            </div>
          ) : null}
        </div>
      </CardContent>
    </Card>
  );
}
