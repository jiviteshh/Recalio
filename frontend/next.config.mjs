/** @type {import('next').NextConfig} */
const fastApiUrl = (process.env.FASTAPI_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '')

const nextConfig = {
  async rewrites() {
    return [{ source: '/api/:path*', destination: `${fastApiUrl}/api/:path*` }]
  },
  async headers() {
    return [{
      source: '/:path*',
      headers: [
        { key: 'X-Content-Type-Options', value: 'nosniff' },
        { key: 'X-Frame-Options', value: 'SAMEORIGIN' },
        { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
        { key: 'Strict-Transport-Security', value: 'max-age=63072000' },
        { key: 'Permissions-Policy', value: 'camera=(), microphone=(), geolocation=()' },
      ],
    }]
  },
}

export default nextConfig
