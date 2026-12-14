// Resolve @source relative to this package's globals.css, not the process cwd.
export function tailwindSources(app: string) {
  return {
    name: "sniffcast-tailwind-sources",
    enforce: "pre" as const,
    transform(code: string, id: string) {
      const path = id.split("?")[0]?.replace(/\\/g, "/");
      if (!path?.endsWith("/src/styles/globals.css")) return;
      return code.replace(
        '@import "tailwindcss";',
        `@import "tailwindcss" source(none);
@source "../components/ui";
@source "../../../../apps/${app}/src";`
      );
    },
  };
}
