import { withSentryConfig } from "@sentry/nextjs/config";
import type { NextConfig } from "next";

import pkg from "./package.json" with { type: "json" };

const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  // 「Misura について」に出す版。package.json の version を、画面から読めるようにする
  env: { NEXT_PUBLIC_APP_VERSION: pkg.version },
  async headers() {
    return [
      {
        source: "/(.*)",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
        ],
      },
    ];
  },
};

export default withSentryConfig(nextConfig, {
  silent: true,
  telemetry: false,
  // source map の送信は、デプロイのときに入れる
  sourcemaps: { disable: true },
  // 使わない部品を除く。除かないと、画面が読み込む JavaScript が 40 KB ほど増える
  bundleSizeOptimizations: {
    excludeTracing: true,
    excludeDebugStatements: true,
  },
});
