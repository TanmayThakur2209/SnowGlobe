import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
export default defineConfig(({ mode }) => ({
  plugins: [react(), tailwindcss(), ...(mode === 'cloud' ? [{ name: 'cloud-preview', transformIndexHtml: (html: string) => html.replace('<head>', '<head><meta name="cloud-app" content="true">') }] : [])],
  server: {
    proxy: { "/api": { target: mode === 'cloud' ? 'https://45nnoqo8t0.execute-api.ap-south-1.amazonaws.com' : "http://127.0.0.1:8000", changeOrigin: true } },
  },
}));
