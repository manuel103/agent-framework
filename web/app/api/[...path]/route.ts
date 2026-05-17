/**
 * Catch-all proxy from the browser to the FastAPI backend.
 *
 * Why a proxy: the backend authenticates via X-API-Key, and we don't want
 * to expose that key to the browser. The frontend talks to `/api/*` (this
 * route), which is server-side and adds the key on the way out.
 */
import { NextRequest, NextResponse } from "next/server";

const BACKEND = process.env.API_BACKEND_URL ?? "http://localhost:8000";
const KEY = process.env.API_KEY ?? "dev-api-key-change-me";

type Context = { params: Promise<{ path: string[] }> };

async function proxy(req: NextRequest, path: string[]) {
  const url = `${BACKEND}/${path.join("/")}${req.nextUrl.search}`;
  const hasBody = !["GET", "DELETE", "HEAD"].includes(req.method);

  const upstream = await fetch(url, {
    method: req.method,
    headers: {
      "X-API-Key": KEY,
      "Content-Type":
        req.headers.get("content-type") ?? "application/json",
      Accept: "application/json",
    },
    body: hasBody ? await req.text() : undefined,
    // We're the only cache layer; never store stale results
    cache: "no-store",
  });

  // 204 / no body
  if (upstream.status === 204) {
    return new NextResponse(null, { status: 204 });
  }

  const body = await upstream.text();
  return new NextResponse(body, {
    status: upstream.status,
    headers: {
      "Content-Type":
        upstream.headers.get("content-type") ?? "application/json",
    },
  });
}

export async function GET(req: NextRequest, ctx: Context) {
  const { path } = await ctx.params;
  return proxy(req, path);
}
export async function POST(req: NextRequest, ctx: Context) {
  const { path } = await ctx.params;
  return proxy(req, path);
}
export async function DELETE(req: NextRequest, ctx: Context) {
  const { path } = await ctx.params;
  return proxy(req, path);
}
export async function PATCH(req: NextRequest, ctx: Context) {
  const { path } = await ctx.params;
  return proxy(req, path);
}
export async function PUT(req: NextRequest, ctx: Context) {
  const { path } = await ctx.params;
  return proxy(req, path);
}
