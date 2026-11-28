import type { NextConfig } from "next";

const config: NextConfig = {
  poweredByHeader: false,
  devIndicators: false,
  agentRules: false,
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${process.env.CRAFTORS_API_ORIGIN || "http://127.0.0.1:8000"}/api/:path*` }];
  },
};

export default config;

