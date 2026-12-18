import { readFileSync } from "node:fs";
import babel from "@rolldown/plugin-babel";
import { tailwindSources } from "@sniffcast/ui/tailwindSources";
import tailwindcss from "@tailwindcss/vite";
import { reactCompilerPreset } from "@vitejs/plugin-react";
import { defineConfig } from "wxt";

const { version } = JSON.parse(
  readFileSync(new URL("./package.json", import.meta.url), "utf8"),
) as { version: string };

export default defineConfig({
  srcDir: "src",
  modules: ["@wxt-dev/module-react"],
  dev: {
    server: {
      host: "127.0.0.1",
      port: 3000,
      origin: "http://127.0.0.1:3000",
    },
  },
  vite: () => ({
    plugins: [
      tailwindSources("extension"),
      tailwindcss(),
      babel({
        presets: [reactCompilerPreset()],
      }),
    ],
  }),
  manifest: {
    name: "SniffCast 嗅投",
    description:
      "网页视频流 / blob 源嗅探、YouTube 4K 直投、磁力链接秒播到智能电视与 DLNA 设备",
    version,
    permissions: [
      "storage",
      "tabs",
      "activeTab",
      "webRequest",
      "cookies",
      "scripting",
      "contextMenus",
      "sidePanel",
    ],
    host_permissions: ["<all_urls>"],
    icons: {
      16: "icon/16.png",
      32: "icon/32.png",
      48: "icon/48.png",
      128: "icon/128.png",
    },
    action: {
      default_title: "SniffCast 嗅投",
      default_icon: {
        16: "icon/16.png",
        32: "icon/32.png",
        48: "icon/48.png",
        128: "icon/128.png",
      },
    },
  },
});
