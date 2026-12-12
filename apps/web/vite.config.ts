import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const api = "http://127.0.0.1:8000";
const routes = ["versions", "compare", "knowledge", "commands", "datapacks", "tests", "jobs", "projects", "agents", "evidence"];

export default defineConfig({
  base: "/ui/",
  plugins: [react(), tailwindcss()],
  server: { proxy: Object.fromEntries(routes.map((r) => [`/${r}`, api])) },
});
