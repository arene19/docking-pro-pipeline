/**
 * The frontend test runner.
 *
 * It exists because three pull requests in a row shipped UI that nothing had
 * rendered: #74's report form, #81's error view, and the fix for the form's
 * label layout. `tsc` and `vite build` were the only gates the web app had,
 * and neither can see that a control has landed beside its label instead of
 * under it.
 *
 * Kept separate from vite.config.ts on purpose: that file carries the dev
 * server's proxy and host settings, which a test run has no use for.
 */
import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    css: true, // the layout assertions below read real class names
    restoreMocks: true,
  },
});
