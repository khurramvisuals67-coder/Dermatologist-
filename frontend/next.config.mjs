// /api/* is proxied to the FastAPI backend, so the browser only ever talks to this one origin
// (works the same on localhost:3000 and behind a public ngrok URL; no CORS, backend port stays private).
const BACKEND = process.env.BACKEND_URL || "http://127.0.0.1:8000";

export default {
  reactStrictMode: true,
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${BACKEND}/api/:path*` }];
  },
};
