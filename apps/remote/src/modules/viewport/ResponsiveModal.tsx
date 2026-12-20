import type { ReactNode } from "react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@sniffcast/ui/dialog";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@sniffcast/ui/sheet";
import { cn } from "@sniffcast/ui/utils";
import { useViewport } from "./useViewport";

interface ResponsiveModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: ReactNode;
  description?: ReactNode;
  desktopClassName?: string;
  mobileClassName?: string;
  children: ReactNode;
}

/** Renders a touch-friendly bottom Sheet on phone & tablet (<1024px) and a centered Dialog on PC (>=1024px). */
export function ResponsiveModal({
  open,
  onOpenChange,
  title,
  description,
  desktopClassName,
  mobileClassName,
  children,
}: ResponsiveModalProps) {
  const { isTouch, isTablet } = useViewport();

  if (isTouch) {
    return (
      <Sheet open={open} onOpenChange={onOpenChange}>
        <SheetContent
          side="bottom"
          className={cn(
            "gap-3.5",
            isTablet && "mx-auto max-w-2xl border-x px-6 pt-3.5",
            mobileClassName
          )}
        >
          <div className="mx-auto -mt-1 h-1 w-10 shrink-0 rounded-full bg-border" />
          <SheetHeader>
            <SheetTitle className={cn("flex items-center gap-2", isTablet ? "text-base" : "text-sm")}>
              {title}
            </SheetTitle>
            {description ? (
              <SheetDescription className="text-xs">{description}</SheetDescription>
            ) : null}
          </SheetHeader>
          {children}
        </SheetContent>
      </Sheet>
    );
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className={cn("max-w-lg p-5", desktopClassName)}>
        <DialogHeader className="mb-3">
          <DialogTitle className="flex items-center gap-2 text-base">
            {title}
          </DialogTitle>
          {description ? (
            <DialogDescription className="text-xs">{description}</DialogDescription>
          ) : null}
        </DialogHeader>
        {children}
      </DialogContent>
    </Dialog>
  );
}
