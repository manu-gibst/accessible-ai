import type { NextConfig } from 'next';

// The Python app (and the Cloudflare Worker) serve this UI as plain static files,
// so build a static export. Image optimization needs a Next server, so it is off.
const nextConfig: NextConfig = {
  reactStrictMode: true,
  output: 'export',
  images: { unoptimized: true },
  transpilePackages: ['motion'],
};

export default nextConfig;
