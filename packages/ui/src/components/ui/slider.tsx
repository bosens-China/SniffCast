import * as React from "react";
import * as SliderPrimitive from "@radix-ui/react-slider";
import { cn } from "@sniffcast/ui/utils";

interface SliderProps
  extends React.ComponentProps<typeof SliderPrimitive.Root> {
  size?: "default" | "touch";
}

export function Slider({
  className,
  size = "default",
  ...props
}: SliderProps) {
  const isTouch = size === "touch";
  return (
    <SliderPrimitive.Root
      className={cn(
        "relative flex w-full touch-none select-none items-center cursor-pointer",
        isTouch && "py-2",
        className
      )}
      {...props}
    >
      <SliderPrimitive.Track
        className={cn(
          "relative w-full grow overflow-hidden rounded-full bg-secondary",
          isTouch ? "h-2" : "h-1.5"
        )}
      >
        <SliderPrimitive.Range className="absolute h-full bg-primary" />
      </SliderPrimitive.Track>
      <SliderPrimitive.Thumb
        className={cn(
          "block rounded-full border-2 border-primary bg-background shadow-xs transition-transform hover:scale-110 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50",
          isTouch ? "size-5 shadow-sm" : "size-3.5"
        )}
      />
    </SliderPrimitive.Root>
  );
}
