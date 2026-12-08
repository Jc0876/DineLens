export async function onRequest(context) {
  const { request, params, env } = context;
  const backend = env.BACKEND_URL;
  if (!backend) {
    return new Response(
      JSON.stringify({
        error: "backend_not_configured",
        detail: "Set the BACKEND_URL environment variable in the Pages project settings.",
      }),
      { status: 500, headers: { "content-type": "application/json; charset=utf-8" } }
    );
  }

  const rawPath = Array.isArray(params.path) ? params.path.join("/") : (params.path || "");
  if (rawPath.includes("\\") || /[\r\n\0]/.test(rawPath)) {
    return new Response(
      JSON.stringify({ error: "invalid_path", detail: "Invalid request path." }),
      { status: 400, headers: { "content-type": "application/json; charset=utf-8" } }
    );
  }
  const cleanPath = rawPath.replace(/^\/+/, "");
  const segments = cleanPath ? cleanPath.split("/") : [];
  for (const segment of segments) {
    let decoded = segment;
    try {
      decoded = decodeURIComponent(segment);
    } catch {
      return new Response(
        JSON.stringify({ error: "invalid_path", detail: "Malformed path encoding." }),
        { status: 400, headers: { "content-type": "application/json; charset=utf-8" } }
      );
    }
    if (decoded === ".." || decoded.includes("/") || decoded.includes("\\")) {
      return new Response(
        JSON.stringify({ error: "invalid_path", detail: "Path traversal is not allowed." }),
        { status: 400, headers: { "content-type": "application/json; charset=utf-8" } }
      );
    }
  }

  const base = new URL(backend.replace(/\/+$/, "") + "/");
  const basePrefix = base.pathname.replace(/\/+$/, "");
  const target = new URL(base.href);
  target.pathname = basePrefix + "/" + cleanPath;
  target.search = new URL(request.url).search;
  if (target.origin !== base.origin) {
    return new Response(
      JSON.stringify({ error: "invalid_path", detail: "Target origin mismatch." }),
      { status: 400, headers: { "content-type": "application/json; charset=utf-8" } }
    );
  }

  const relativePath = target.pathname.slice(basePrefix.length).toLowerCase();
  if (relativePath === "/settings" || relativePath.startsWith("/settings/")) {
    return new Response(
      JSON.stringify({ error: "forbidden", detail: "Admin endpoints are not exposed publicly." }),
      { status: 403, headers: { "content-type": "application/json; charset=utf-8" } }
    );
  }
  if (relativePath === "/admin" || relativePath.startsWith("/admin/")) {
    return new Response(
      JSON.stringify({ error: "forbidden", detail: "Admin endpoints are not exposed publicly." }),
      { status: 403, headers: { "content-type": "application/json; charset=utf-8" } }
    );
  }

  const proxied = new Request(target.toString(), request);
  if (env.CF_ACCESS_CLIENT_ID && env.CF_ACCESS_CLIENT_SECRET) {
    proxied.headers.set("CF-Access-Client-Id", env.CF_ACCESS_CLIENT_ID);
    proxied.headers.set("CF-Access-Client-Secret", env.CF_ACCESS_CLIENT_SECRET);
  }

  try {
    const resp = await fetch(proxied);
    return new Response(resp.body, resp);
  } catch (err) {
    return new Response(
      JSON.stringify({ error: "backend_offline", detail: String(err) }),
      { status: 503, headers: { "content-type": "application/json; charset=utf-8" } }
    );
  }
}
