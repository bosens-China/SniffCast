import * as React from "react";
import * as TabsPrimitive from "@radix-ui/react-tabs";
import { cn } from "@sniffcast/ui/utils";

export const Tabs = TabsPrimitive.Root;

export function TabsList({
  className,
  ...props
}: React.ComponentProps<typeof TabsPrimitive.List>) {
  return (
    <TabsPrimitive.List
      className={cn(
        "inline-flex h-8 w-full items-center justify-center rounded-xl bg-muted p-0.5 text-muted-foreground",
        className
      )}
      {...props}
    />
  );
}

export function TabsTrigger({
  className,
  ...props
}: React.ComponentProps<typeof TabsPrimitive.Trigger>) {
  return (
    <TabsPrimitive.Trigger
      className={cn(
        "inline-flex flex-1 items-center justify-center gap-1.5 whitespace-nowrap rounded-lg px-2.5 py-1 text-xs font-medium transition-all cursor-pointer focus-visible:outline-none disabled:pointer-events-none disabled:opacity-50 data-[state=active]:bg-background data-[state=active]:text-foreground data-[state=active]:shadow-xs data-[state=active]:ring-1 data-[state=active]:ring-border/60",
        className
      )}
      {...props}
    />
  );
}

export function TabsContent({
  className,
  ...props
}: React.ComponentProps<typeof TabsPrimitive.Content>) {
  return (
    <TabsPrimitive.Content
      className={cn("mt-2 focus-visible:outline-none", className)}
      {...props}
    />
  );
}

export interface SegmentedTabOption<T extends string = string> {
  value: T;
  label: React.ReactNode;
  title?: string;
  disabled?: boolean;
  className?: string;
}

interface SegmentedTabsProps<T extends string = string> {
  value: T;
  onValueChange: (value: T) => void;
  items: SegmentedTabOption<T>[];
  ariaLabel: string;
  className?: string;
  itemClassName?: string;
  stretchMobile?: boolean;
}

export function SegmentedTabs<T extends string = string>({
  value,
  onValueChange,
  items,
  ariaLabel,
  className,
  itemClassName,
  stretchMobile = false,
}: SegmentedTabsProps<T>) {
  return (
    <TabsPrimitive.Root
      value={value}
      onValueChange={(next) => onValueChange(next as T)}
      className={cn("min-w-0 max-w-full", stretchMobile && "w-full sm:w-auto")}
    >
      <TabsPrimitive.List
        aria-label={ariaLabel}
        className={cn(
          "inline-flex min-w-0 max-w-full items-center gap-1 overflow-x-auto rounded-lg border border-border bg-muted/50 p-1 text-muted-foreground [scrollbar-width:none] [&::-webkit-scrollbar]:hidden",
          stretchMobile && "flex w-full justify-between gap-0.5 sm:inline-flex sm:w-auto sm:justify-start sm:gap-1",
          className
        )}
      >
        {items.map((item) => (
          <TabsPrimitive.Trigger
            key={item.value}
            value={item.value}
            title={item.title}
            disabled={item.disabled}
            className={cn(
              "inline-flex h-9 shrink-0 cursor-pointer items-center justify-center gap-1.5 rounded-md px-3 text-xs font-medium whitespace-nowrap transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-50 data-[state=active]:bg-card data-[state=active]:text-foreground data-[state=active]:shadow-2xs sm:h-8",
              stretchMobile && "flex-auto px-1.5 text-[11px] sm:flex-none sm:px-3 sm:text-xs",
              itemClassName,
              item.className
            )}
          >
            {item.label}
          </TabsPrimitive.Trigger>
        ))}
      </TabsPrimitive.List>
    </TabsPrimitive.Root>
  );
}
