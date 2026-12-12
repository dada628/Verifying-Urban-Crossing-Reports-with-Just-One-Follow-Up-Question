import { fileURLToPath } from "node:url";

export default {
  devIndicators: false,
  async rewrites() {
    return [{ source: "/api/cases/:path*", destination: "http://127.0.0.1:8000/api/cases/:path*" }];
  },
  turbopack: { root: fileURLToPath(new URL("../", import.meta.url)) },
};
