import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Avoid year-long HTML cache (s-maxage=31536000) breaking /_next chunks after rebuild.
  headers: async () => [
    {
      source: "/((?!_next/static|_next/image|favicon.ico|.*\\..*).*)",
      headers: [
        {
          key: "Cache-Control",
          value: "private, no-cache, no-store, max-age=0, must-revalidate",
        },
      ],
    },
  ],
};

export default nextConfig;
