import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 52774,
    proxy: {
      "/bot-plaza": "http://127.0.0.1:8000",
      "/sessions": "http://127.0.0.1:8000",
      "/chat": "http://127.0.0.1:8000",
      "/agent": "http://127.0.0.1:8000",
      "/schedule": "http://127.0.0.1:8000",
      "/credential": "http://127.0.0.1:8000",
      "/health": "http://127.0.0.1:8000",
    },
  },
});
