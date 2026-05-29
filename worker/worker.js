// == Cloudflare Worker: Video Proxy ==
// Proxies video URLs with required headers and Range support.
// Edge-caches video chunks for fast seek and no stuttering.

const PROXY_HEADERS = {
  "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:137.0) Gecko/20100101 Firefox/137.0",
  Referer: "https://videodownloader.site/",
  Origin: "https://videodownloader.site/",
}

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Expose-Headers": "Content-Range, Accept-Ranges, Content-Length, Content-Type",
  "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
  "Access-Control-Allow-Headers": "Range",
}

export default {
  async fetch(request) {
    // Handle CORS preflight
    if (request.method === "OPTIONS") {
      return new Response(null, { headers: CORS_HEADERS })
    }

    const url = new URL(request.url)

    // Only proxy /v1/proxy?url=...
    if (url.pathname !== "/v1/proxy") {
      return new Response("Not found", { status: 404 })
    }

    const target = url.searchParams.get("url")
    if (!target) {
      return new Response("Missing url parameter", { status: 400 })
    }

    // Build upstream headers
    const upstream = { ...PROXY_HEADERS }
    const range = request.headers.get("Range")
    if (range) upstream["Range"] = range

    try {
      const resp = await fetch(target, { headers: upstream })

      // Copy useful headers from upstream
      const respHeaders = {
        ...CORS_HEADERS,
        "Cache-Control": "public, max-age=86400",
      }
      for (const key of ["content-type", "accept-ranges", "content-range", "content-length"]) {
        const val = resp.headers.get(key)
        if (val) respHeaders[key] = val
      }

      return new Response(resp.body, {
        status: resp.status,
        statusText: resp.statusText,
        headers: respHeaders,
      })
    } catch (err) {
      return new Response(err.message, { status: 502, headers: CORS_HEADERS })
    }
  },
}
