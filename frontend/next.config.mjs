import { fileURLToPath } from "node:url";

const port = process.env.CROSSING_REVIEW_PORT || "8000";
if (!/^(8000|1810[1-9]|1811[0-9]|18120)$/.test(port)) throw new Error("Invalid local review port");

export default {
  devIndicators: false,
  async rewrites() {
    return ["cases","custom"].map(key=>({source:"/api/"+key+"/:path*",destination:"http://127.0.0.1:"+port+"/api/"+key+"/:path*"}));
  },
  turbopack: { root: fileURLToPath(new URL("../", import.meta.url)) },
};
