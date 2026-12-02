import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  poweredByHeader: false,
  reactStrictMode: true,
  async rewrites() {
    return {
      beforeFiles: [
        // Serve the original Miso interactive product preview at the root URL.
        // The authenticated/persistent reliability workspace has its own route.
        { source: "/", destination: "/demo/index.html" },
      ],
    };
  },
};

export default nextConfig;
