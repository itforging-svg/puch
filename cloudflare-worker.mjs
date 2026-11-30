export default {
  async fetch(request, env) {
    const rawOrigin = env.ORIGIN_URL?.trim();
    if (!rawOrigin) {
      console.error(JSON.stringify({ message: "ORIGIN_URL is not configured" }));
      return new Response(
        JSON.stringify({ error: "ORIGIN_URL is not configured on the Cloudflare Worker." }),
        {
          status: 503,
          headers: { "content-type": "application/json; charset=utf-8" },
        },
      );
    }

    let originUrl;
    try {
      originUrl = new URL(rawOrigin);
    } catch {
      console.error(JSON.stringify({ message: "Invalid ORIGIN_URL", origin: rawOrigin }));
      return new Response(
        JSON.stringify({ error: "ORIGIN_URL is not a valid URL." }),
        {
          status: 500,
          headers: { "content-type": "application/json; charset=utf-8" },
        },
      );
    }

    const incomingUrl = new URL(request.url);
    const targetUrl = new URL(incomingUrl.pathname + incomingUrl.search, originUrl.origin);

    const headers = new Headers(request.headers);
    headers.delete("host");
    headers.set("x-forwarded-host", incomingUrl.host);
    headers.set("x-forwarded-proto", incomingUrl.protocol.replace(":", ""));

    try {
      const upstreamResponse = await fetch(targetUrl.toString(), {
        method: request.method,
        headers,
        body: request.method === "GET" || request.method === "HEAD" ? undefined : request.body,
        redirect: "manual",
      });

      const responseHeaders = new Headers(upstreamResponse.headers);
      const location = responseHeaders.get("location");
      if (location && location.startsWith(originUrl.origin)) {
        responseHeaders.set("location", incomingUrl.origin + location.slice(originUrl.origin.length));
      }

      return new Response(upstreamResponse.body, {
        status: upstreamResponse.status,
        statusText: upstreamResponse.statusText,
        headers: responseHeaders,
      });
    } catch (error) {
      console.error(
        JSON.stringify({
          message: "Upstream request failed",
          path: incomingUrl.pathname,
          error: error instanceof Error ? error.message : String(error),
        }),
      );
      return new Response(
        JSON.stringify({ error: "Upstream attendance service is unreachable." }),
        {
          status: 502,
          headers: { "content-type": "application/json; charset=utf-8" },
        },
      );
    }
  },
};
