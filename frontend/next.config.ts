import type { NextConfig } from "next";

const config: NextConfig = {
  output: "standalone",
  /** ビルド時に確定する内部 API の中継先を設定する。 */
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${process.env.API_INTERNAL_URL ?? "http://localhost:8000"}/api/:path*` }];
  },
};
export default config;
