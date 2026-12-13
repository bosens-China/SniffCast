import babel from "@rolldown/plugin-babel";
import tailwindcss from "@tailwindcss/vite";
import react, { reactCompilerPreset } from "@vitejs/plugin-react";

function fromConfigDir(relativePath: string): string {
  const pathname = decodeURIComponent(
    new URL(relativePath, import.meta.url).pathname
  );
  return /^\/[A-Za-z]:\//.test(pathname) ? pathname.slice(1) : pathname;
}

const tailwindRemoteSourcesPlugin = {
  name: "tailwind-remote-sources",
  enforce: "pre" as const,
  transform(code: string, id: string) {
    const cleanId = id.split("?")[0]?.replace(/\\/g, "/") ?? "";
    if (cleanId.endsWith("/src/styles/globals.css")) {
      return code.replace(
        '@import "tailwindcss";',
        '@import "tailwindcss";\n@source "../components/ui";\n@source "../remote";'
      );
    }
    return undefined;
  },
};

export default {
  root: fromConfigDir("./src/remote"),
  base: "/static/",
  publicDir: fromConfigDir("./src/remote/public"),
  plugins: [
    tailwindRemoteSourcesPlugin,
    react(),
    tailwindcss(),
    babel({
      presets: [reactCompilerPreset()],
    }),
  ],
  resolve: {
    alias: {
      "@": fromConfigDir("./src"),
    },
  },
  build: {
    outDir: fromConfigDir("../gateway/backend/static"),
    emptyOutDir: true,
  },
};
