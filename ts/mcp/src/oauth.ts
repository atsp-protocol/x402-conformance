// XC-309: OAuth 2.1 sign-in beside anonymous access on the hosted MCP surface.
//
// Authorization code with PKCE (S256 only), dynamic client registration (RFC 7591), authorization-server metadata
// (RFC 8414) and protected-resource metadata (RFC 9728). GitHub is the identity provider, through an OAuth app the
// owner creates (its client id and secret are Worker secrets). One read-only scope, "read".
//
// Nothing is stored. A registered client id, an authorization code and an access token are each a signed, expiring
// value (HMAC-SHA256 with OAUTH_SIGNING_KEY, a Worker secret), so any container instance can check them and none
// outlives its expiry. The GitHub token is used once, to read the user's login and id, and dropped. Codes are single
// use within an instance. No token, code, secret or Authorization header is ever written to a log.
//
// Anonymous read-only access stays the default: a request with no Authorization header is served as before.
import { createHash, createHmac, randomBytes, timingSafeEqual } from "node:crypto";
import type { IncomingMessage, ServerResponse } from "node:http";

export const SCOPE = "read";
export const CODE_TTL_S = 60;
export const TOKEN_TTL_S = 3600;
export const STATE_TTL_S = 600;

export interface OAuthConfig {
  issuer: string; // the public base, e.g. https://mcp.x402conformance.dev
  clientId: string; // the GitHub OAuth app
  clientSecret: string;
  signingKey: string;
  redirectAllow: string[]; // exact redirect URIs a client may register
  githubAuthorize: string;
  githubToken: string;
  githubUser: string;
}

/** The OAuth settings from the environment, or null when sign-in is not configured (anonymous only). */
export function oauthConfigFromEnv(env: Record<string, string | undefined>): OAuthConfig | null {
  const need = ["OAUTH_ISSUER", "OAUTH_GITHUB_CLIENT_ID", "OAUTH_GITHUB_CLIENT_SECRET", "OAUTH_SIGNING_KEY",
    "OAUTH_REDIRECT_ALLOW"];
  if (!need.some((k) => env[k])) return null;
  const missing = need.filter((k) => !env[k]);
  if (missing.length) throw new Error(`OAuth sign-in is half configured: missing ${missing.join(", ")}`);
  if ((env.OAUTH_SIGNING_KEY ?? "").length < 32) throw new Error("OAUTH_SIGNING_KEY must be at least 32 characters");
  const issuer = String(env.OAUTH_ISSUER).replace(/\/+$/, "");
  if (!issuer.startsWith("https://") && !/^http:\/\/127\.0\.0\.1(:\d+)?$/.test(issuer)) {
    throw new Error("OAUTH_ISSUER must be https (or http://127.0.0.1 for tests)");
  }
  const redirectAllow = String(env.OAUTH_REDIRECT_ALLOW).split(/[\s,]+/).filter(Boolean);
  for (const u of redirectAllow) {
    const p = new URL(u);
    if (p.hash || !(p.protocol === "https:" || (p.protocol === "http:" && ["127.0.0.1", "localhost"].includes(p.hostname)))) {
      throw new Error(`OAUTH_REDIRECT_ALLOW: ${u} must be https, or http on loopback, without a fragment`);
    }
  }
  return {
    issuer, clientId: String(env.OAUTH_GITHUB_CLIENT_ID), clientSecret: String(env.OAUTH_GITHUB_CLIENT_SECRET),
    signingKey: String(env.OAUTH_SIGNING_KEY), redirectAllow,
    githubAuthorize: env.OAUTH_GITHUB_AUTHORIZE_URL ?? "https://github.com/login/oauth/authorize",
    githubToken: env.OAUTH_GITHUB_TOKEN_URL ?? "https://github.com/login/oauth/access_token",
    githubUser: env.OAUTH_GITHUB_USER_URL ?? "https://api.github.com/user",
  };
}

// ---------------- signed values ----------------

const b64 = (b: Buffer | string) => Buffer.from(b).toString("base64url");

export function seal(cfg: OAuthConfig, kind: string, claims: Record<string, unknown>, ttlS: number, now = Date.now()): string {
  const body = b64(JSON.stringify({ ...claims, k: kind, exp: Math.floor(now / 1000) + ttlS, n: b64(randomBytes(9)) }));
  const mac = createHmac("sha256", cfg.signingKey).update(`${kind}.${body}`).digest("base64url");
  return `${body}.${mac}`;
}

export function open(cfg: OAuthConfig, kind: string, value: unknown, now = Date.now()): Record<string, any> | null {
  if (typeof value !== "string" || value.length > 4096) return null;
  const [body, mac, extra] = value.split(".");
  if (!body || !mac || extra !== undefined) return null;
  const want = createHmac("sha256", cfg.signingKey).update(`${kind}.${body}`).digest();
  let got: Buffer;
  try { got = Buffer.from(mac, "base64url"); } catch { return null; }
  if (got.length !== want.length || !timingSafeEqual(got, want)) return null;
  let claims: Record<string, any>;
  try { claims = JSON.parse(Buffer.from(body, "base64url").toString("utf8")); } catch { return null; }
  if (claims.k !== kind || typeof claims.exp !== "number" || claims.exp <= Math.floor(now / 1000)) return null;
  return claims;
}

const usedCodes = new Map<string, number>();

/** A code is single use within this instance until it expires; the map forgets each one at its expiry. */
function spend(code: string, exp: number, now = Date.now()): boolean {
  for (const [k, e] of usedCodes) if (e <= Math.floor(now / 1000)) usedCodes.delete(k);
  const key = createHash("sha256").update(code).digest("hex");
  if (usedCodes.has(key)) return false;
  usedCodes.set(key, exp);
  return true;
}

export function s256(verifier: string): string {
  return createHash("sha256").update(verifier).digest("base64url");
}

// ---------------- the documents ----------------

export function authServerMetadata(cfg: OAuthConfig): Record<string, unknown> {
  return {
    issuer: cfg.issuer,
    authorization_endpoint: `${cfg.issuer}/authorize`,
    token_endpoint: `${cfg.issuer}/token`,
    registration_endpoint: `${cfg.issuer}/register`,
    response_types_supported: ["code"],
    grant_types_supported: ["authorization_code"],
    code_challenge_methods_supported: ["S256"],
    token_endpoint_auth_methods_supported: ["none"],
    scopes_supported: [SCOPE],
  };
}

export function protectedResourceMetadata(cfg: OAuthConfig): Record<string, unknown> {
  return {
    resource: `${cfg.issuer}/mcp`,
    authorization_servers: [cfg.issuer],
    scopes_supported: [SCOPE],
    bearer_methods_supported: ["header"],
    resource_documentation: "https://github.com/atsp-protocol/x402-conformance",
  };
}

// ---------------- the HTTP side ----------------

function json(res: ServerResponse, status: number, doc: unknown, headers: Record<string, string> = {}): void {
  res.writeHead(status, { "content-type": "application/json", "cache-control": "no-store", ...headers });
  res.end(JSON.stringify(doc));
}

function oauthError(res: ServerResponse, status: number, error: string, description: string): void {
  json(res, status, { error, error_description: description });
}

function redirect(res: ServerResponse, to: string): void {
  res.writeHead(302, { location: to, "cache-control": "no-store" });
  res.end();
}

async function readForm(req: IncomingMessage): Promise<URLSearchParams> {
  const chunks: Buffer[] = [];
  let size = 0;
  for await (const c of req) {
    size += (c as Buffer).length;
    if (size > 64 * 1024) throw new Error("body too large");
    chunks.push(c as Buffer);
  }
  const text = Buffer.concat(chunks).toString("utf8");
  if ((req.headers["content-type"] ?? "").includes("application/json")) {
    const doc = text ? JSON.parse(text) : {};
    return new URLSearchParams(Object.entries(doc).map(([k, v]) => [k, String(v)]));
  }
  return new URLSearchParams(text);
}

async function readJson(req: IncomingMessage): Promise<any> {
  const chunks: Buffer[] = [];
  let size = 0;
  for await (const c of req) {
    size += (c as Buffer).length;
    if (size > 64 * 1024) throw new Error("body too large");
    chunks.push(c as Buffer);
  }
  return JSON.parse(Buffer.concat(chunks).toString("utf8") || "{}");
}

/** The paths this module answers. */
export const OAUTH_PATHS = ["/.well-known/oauth-authorization-server", "/.well-known/oauth-protected-resource",
  "/.well-known/oauth-protected-resource/mcp", "/register", "/authorize", "/oauth/callback", "/token"];

/** The bearer check for /mcp. undefined = anonymous (served as before); null = a token was sent and is not valid. */
export function bearer(cfg: OAuthConfig | null, req: IncomingMessage, now = Date.now()): Record<string, any> | null | undefined {
  const h = req.headers.authorization;
  if (h === undefined) return undefined;
  if (!cfg) return null;
  const m = /^Bearer\s+(\S+)$/i.exec(String(h));
  if (!m) return null;
  const t = open(cfg, "at", m[1], now);
  return t && t.aud === `${cfg.issuer}/mcp` && t.scope === SCOPE ? t : null;
}

export function unauthorized(cfg: OAuthConfig, res: ServerResponse): void {
  json(res, 401, { error: "invalid_token", error_description: "the access token is missing, expired or not valid" }, {
    "www-authenticate": `Bearer resource_metadata="${cfg.issuer}/.well-known/oauth-protected-resource", scope="${SCOPE}"`,
  });
}

/** Answers an OAuth path. Returns false when the path is not one of OAUTH_PATHS. */
export async function handleOAuth(cfg: OAuthConfig, req: IncomingMessage, res: ServerResponse,
  fetchFn: typeof fetch = fetch, now = () => Date.now()): Promise<boolean> {
  const url = new URL(req.url ?? "/", cfg.issuer);
  const path = url.pathname;
  if (!OAUTH_PATHS.includes(path)) return false;

  if (req.method === "GET" && path === "/.well-known/oauth-authorization-server") {
    json(res, 200, authServerMetadata(cfg), { "cache-control": "public, max-age=300" });
    return true;
  }
  if (req.method === "GET" && path.startsWith("/.well-known/oauth-protected-resource")) {
    json(res, 200, protectedResourceMetadata(cfg), { "cache-control": "public, max-age=300" });
    return true;
  }

  if (req.method === "POST" && path === "/register") {
    let doc: any;
    try { doc = await readJson(req); } catch { oauthError(res, 400, "invalid_client_metadata", "the body is not JSON"); return true; }
    const uris = doc?.redirect_uris;
    if (!Array.isArray(uris) || !uris.length || uris.length > 5 || !uris.every((u: unknown) => typeof u === "string")) {
      oauthError(res, 400, "invalid_redirect_uri", "redirect_uris must list one to five URIs");
      return true;
    }
    const off = uris.filter((u: string) => !cfg.redirectAllow.includes(u));
    if (off.length) {
      oauthError(res, 400, "invalid_redirect_uri", "a redirect URI is not on this server's allow-list (exact match)");
      return true;
    }
    if (doc.token_endpoint_auth_method && doc.token_endpoint_auth_method !== "none") {
      oauthError(res, 400, "invalid_client_metadata", "only public clients (token_endpoint_auth_method none)");
      return true;
    }
    const name = typeof doc.client_name === "string" ? doc.client_name.slice(0, 100) : undefined;
    const clientId = seal(cfg, "ci", { r: uris, ...(name ? { name } : {}) }, 90 * 24 * 3600, now());
    json(res, 201, {
      client_id: clientId, client_id_issued_at: Math.floor(now() / 1000), redirect_uris: uris,
      grant_types: ["authorization_code"], response_types: ["code"], token_endpoint_auth_method: "none",
      scope: SCOPE, ...(name ? { client_name: name } : {}),
    });
    return true;
  }

  if (req.method === "GET" && path === "/authorize") {
    const q = url.searchParams;
    const client = open(cfg, "ci", q.get("client_id"), now());
    const redirectUri = q.get("redirect_uri") ?? "";
    // Never redirect to a URI that is not both registered for this client and on the allow-list, exactly.
    if (!client || !Array.isArray(client.r) || !client.r.includes(redirectUri) || !cfg.redirectAllow.includes(redirectUri)) {
      oauthError(res, 400, "invalid_request", "unknown client, or a redirect_uri not registered for it");
      return true;
    }
    const back = (err: string, desc: string) => {
      const to = new URL(redirectUri);
      to.searchParams.set("error", err);
      to.searchParams.set("error_description", desc);
      if (q.get("state")) to.searchParams.set("state", String(q.get("state")));
      redirect(res, to.toString());
    };
    if (q.get("response_type") !== "code") { back("unsupported_response_type", "only response_type=code"); return true; }
    const challenge = q.get("code_challenge") ?? "";
    if (q.get("code_challenge_method") !== "S256" || !/^[A-Za-z0-9_-]{43}$/.test(challenge)) {
      back("invalid_request", "PKCE with code_challenge_method=S256 is required; plain is refused");
      return true;
    }
    const scope = q.get("scope") ?? SCOPE;
    if (scope !== SCOPE) { back("invalid_scope", `the only scope is ${SCOPE}`); return true; }
    const state = seal(cfg, "st", { c: q.get("client_id"), r: redirectUri, ch: challenge, s: q.get("state") ?? "" },
      STATE_TTL_S, now());
    const gh = new URL(cfg.githubAuthorize);
    gh.searchParams.set("client_id", cfg.clientId);
    gh.searchParams.set("redirect_uri", `${cfg.issuer}/oauth/callback`);
    gh.searchParams.set("scope", "");
    gh.searchParams.set("state", state);
    gh.searchParams.set("allow_signup", "false");
    redirect(res, gh.toString());
    return true;
  }

  if (req.method === "GET" && path === "/oauth/callback") {
    const st = open(cfg, "st", url.searchParams.get("state"), now());
    if (!st) { oauthError(res, 400, "invalid_request", "the sign-in state is missing or expired"); return true; }
    const ghCode = url.searchParams.get("code");
    const to = new URL(st.r);
    if (st.s) to.searchParams.set("state", st.s);
    if (!ghCode) {
      to.searchParams.set("error", "access_denied");
      redirect(res, to.toString());
      return true;
    }
    let login: string, id: number;
    try {
      const tr = await fetchFn(cfg.githubToken, {
        method: "POST", headers: { accept: "application/json", "content-type": "application/json" },
        body: JSON.stringify({ client_id: cfg.clientId, client_secret: cfg.clientSecret, code: ghCode,
          redirect_uri: `${cfg.issuer}/oauth/callback` }),
      });
      const tok = (await tr.json()) as any;
      if (!tr.ok || typeof tok?.access_token !== "string") throw new Error("token exchange refused");
      const ur = await fetchFn(cfg.githubUser, {
        headers: { accept: "application/vnd.github+json", authorization: `Bearer ${tok.access_token}`,
          "user-agent": "x402-conformance-mcp" },
      });
      const user = (await ur.json()) as any;
      if (!ur.ok || typeof user?.login !== "string" || typeof user?.id !== "number") throw new Error("user lookup refused");
      login = user.login;
      id = user.id;
      // the GitHub token goes out of scope here: it is neither stored nor returned
    } catch {
      to.searchParams.set("error", "server_error");
      to.searchParams.set("error_description", "the identity provider did not confirm the sign-in");
      redirect(res, to.toString());
      return true;
    }
    to.searchParams.set("code", seal(cfg, "code", { c: st.c, r: st.r, ch: st.ch, sub: String(id), login }, CODE_TTL_S, now()));
    redirect(res, to.toString());
    return true;
  }

  if (req.method === "POST" && path === "/token") {
    let f: URLSearchParams;
    try { f = await readForm(req); } catch { oauthError(res, 400, "invalid_request", "unreadable body"); return true; }
    if (f.get("grant_type") !== "authorization_code") {
      oauthError(res, 400, "unsupported_grant_type", "only authorization_code");
      return true;
    }
    const raw = f.get("code") ?? "";
    const code = open(cfg, "code", raw, now());
    const verifier = f.get("code_verifier") ?? "";
    if (!code || code.c !== f.get("client_id") || code.r !== f.get("redirect_uri")) {
      oauthError(res, 400, "invalid_grant", "the code is not valid for this client and redirect_uri");
      return true;
    }
    if (!/^[A-Za-z0-9._~-]{43,128}$/.test(verifier) || s256(verifier) !== code.ch) {
      oauthError(res, 400, "invalid_grant", "the PKCE code_verifier does not match (S256)");
      return true;
    }
    if (!spend(raw, code.exp, now())) {
      oauthError(res, 400, "invalid_grant", "the code was already used");
      return true;
    }
    const token = seal(cfg, "at", { sub: code.sub, login: code.login, scope: SCOPE, aud: `${cfg.issuer}/mcp` },
      TOKEN_TTL_S, now());
    json(res, 200, { access_token: token, token_type: "Bearer", expires_in: TOKEN_TTL_S, scope: SCOPE });
    return true;
  }

  oauthError(res, 405, "invalid_request", "method not allowed");
  return true;
}
