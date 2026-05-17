/** @type {import('next').NextConfig} */
const nextConfig = {
  experimental: {
    typedRoutes: false,
  },
  // Disable server-side fetch cache for our proxy; we want fresh data.
  // The TanStack Query layer handles client-side caching.
};

export default nextConfig;
