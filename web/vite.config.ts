import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

const apiOrigin = process.env.DOCKING_PRO_API_ORIGIN || "http://127.0.0.1:8000";
// xfwd: send X-Forwarded-Host/Proto/Port so the API knows the origin the user opened
// (browser OAuth returns to that host, not a hard-coded :8000).
const apiProxy = { target: apiOrigin, changeOrigin: true, xfwd: true };

/** WebView2 often opens http://127.0.0.1:5173/ (no /app). Serve the SPA there too. */
function serveAppAtRoot(): Plugin {
  return {
    name: "serve-app-at-root",
    configureServer(server) {
      server.middlewares.use((req, _res, next) => {
        const url = req.url || "";
        if (url === "/" || url === "/index.html" || url === "/app") {
          req.url = "/app/";
        }
        next();
      });
    },
  };
}

export default defineConfig({
  plugins: [serveAppAtRoot(), react()],
  base: "/app/",
  server: {
    // 0.0.0.0 so Windows Tauri can reach WSL Vite via localhost forwarding.
    host: "0.0.0.0",
    port: 5173,
    strictPort: true,
    hmr: {
      host: "127.0.0.1",
      port: 5173,
      clientPort: 5173,
    },
    proxy: {
      "/stations": apiProxy,
      "/jobs": apiProxy,
      "/ui": apiProxy,
      "/health": apiProxy,
      "/desktop": apiProxy,
      "/oauth": apiProxy,
      "/admin": apiProxy,
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
});
