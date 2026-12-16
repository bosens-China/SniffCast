import { cn } from "@sniffcast/ui/utils";

interface RemoteToastProps {
  toast: { id: number; message: string; isError: boolean } | null;
  raised: boolean;
}

export function RemoteToast({ toast, raised }: RemoteToastProps) {
  if (!toast) return null;
  return (
    <div
      key={toast.id}
      role="status"
      aria-live="polite"
      className={cn(
        "pointer-events-none fixed inset-x-0 z-50 flex justify-center px-4",
        raised ? "bottom-32 md:bottom-20" : "bottom-16 md:bottom-5"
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
