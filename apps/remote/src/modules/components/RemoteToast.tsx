import { cn } from "@sniffcast/ui/utils";
import { useViewport } from "@/modules/viewport/useViewport";

interface RemoteToastProps {
  toast: { id: number; message: string; isError: boolean } | null;
  raised: boolean;
}

export function RemoteToast({ toast, raised }: RemoteToastProps) {
  const { isMobile, isTablet } = useViewport();
  if (!toast) return null;

  const bottomClass = isMobile
    ? raised
      ? "bottom-[calc(8.5rem+env(safe-area-inset-bottom))]"
      : "bottom-[calc(4.25rem+env(safe-area-inset-bottom))]"
    : isTablet
      ? raised
        ? "bottom-[calc(5.75rem+env(safe-area-inset-bottom))]"
        : "bottom-[calc(1.25rem+env(safe-area-inset-bottom))]"
      : raised
        ? "bottom-24"
        : "bottom-5";

  return (
    <div
      key={toast.id}
      role="status"
      aria-live="polite"
      className={cn(
        "pointer-events-none fixed inset-x-0 z-50 flex justify-center px-4",
        bottomClass
      )}
    >
      <div
        className={cn(
          "max-w-md rounded-full border px-4 py-2 text-center text-xs font-medium shadow-lg backdrop-blur-xs",
          toast.isError
            ? "border-destructive/40 bg-card text-destructive"
            : "border-border bg-card text-foreground"
        )}
      >
        {toast.message}
      </div>
    </div>
  );
}
