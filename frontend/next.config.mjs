import { fileURLToPath } from "node:url";

export default {
  devIndicators: false,
  async rewrites() {
    return ["cases","custom"].map(key=>({source:"/api/"+key+"/:path*",destination:"http://127.0.0.1:8000/api/"+key+"/:path*"}));
  },
  turbopack: { root: fileURLToPath(new URL("../", import.meta.url)) },
};
