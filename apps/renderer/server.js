// Renders web pages in headless Chrome (Puppeteer) and returns the resulting HTML, for pages
// that build their content with JavaScript. The API calls POST /render {url}.
//
// Every request the page makes (the page itself, redirects, scripts, fetch/XHR calls) is
// checked: only http(s) to public addresses is allowed, so a page can't make this service
// read internal hosts (SSRF). WebSockets aren't covered by request interception, which is one
// reason this service runs on its own Docker network with no route to the database or storage.

import http from "node:http";
import dns from "node:dns/promises";
import net from "node:net";
import puppeteer from "puppeteer";

const PORT = Number(process.env.PORT || 3001);
const ALLOW_PRIVATE = /^(1|true|yes)$/i.test(process.env.ALLOW_PRIVATE_NETWORKS || "");
const MAX_CONCURRENCY = Number(process.env.MAX_CONCURRENCY || 2);
const NAV_TIMEOUT_MS = Number(process.env.NAV_TIMEOUT_MS || 30000);
const SETTLE_MS = 1500; // after the page loads, give late scripts a moment to fill it in
const MAX_HTML_BYTES = 5 * 1024 * 1024;
const BLOCKED_RESOURCES = new Set(["image", "media", "font"]);

// ---------------------------------------------------------------------------
// Address checks
// ---------------------------------------------------------------------------
const blocked = new net.BlockList();
for (const [range, bits] of [
  ["0.0.0.0", 8], ["10.0.0.0", 8], ["100.64.0.0", 10], ["127.0.0.0", 8], ["169.254.0.0", 16],
  ["172.16.0.0", 12], ["192.0.0.0", 24], ["192.0.2.0", 24], ["192.168.0.0", 16], ["198.18.0.0", 15],
  ["198.51.100.0", 24], ["203.0.113.0", 24], ["224.0.0.0", 4], ["240.0.0.0", 4],
]) blocked.addSubnet(range, bits, "ipv4");
for (const [range, bits] of [
  ["::", 128], ["::1", 128], ["64:ff9b::", 96], ["100::", 64], ["2001:db8::", 32],
  ["fc00::", 7], ["fe80::", 10], ["ff00::", 8],
]) blocked.addSubnet(range, bits, "ipv6");

function isPublicAddress(address) {
  const mapped = address.match(/^::ffff:(\d+\.\d+\.\d+\.\d+)$/i);
  if (mapped) address = mapped[1];
  return !blocked.check(address, net.isIP(address) === 6 ? "ipv6" : "ipv4");
}

const hostCache = new Map(); // host -> Promise<boolean>, per render

async function isAllowedUrl(raw, cache = hostCache) {
  let url;
  try {
    url = new URL(raw);
  } catch {
    return false;
  }
  if (["data:", "blob:", "about:"].includes(url.protocol)) return true; // no network involved
  if (!["http:", "https:"].includes(url.protocol)) return false;
  if (url.username || url.password) return false;
  if (ALLOW_PRIVATE) return true;
  const host = url.hostname.replace(/^\[|\]$/g, "");
  if (!cache.has(host)) {
    cache.set(
      host,
      (net.isIP(host) ? Promise.resolve([{ address: host }]) : dns.lookup(host, { all: true }))
        .then((addresses) => addresses.length > 0 && addresses.every((a) => isPublicAddress(a.address)))
        .catch(() => false),
    );
  }
  return cache.get(host);
}

// ---------------------------------------------------------------------------
// Browser
// ---------------------------------------------------------------------------
let browserPromise = null;

function getBrowser() {
  if (!browserPromise) {
    browserPromise = puppeteer
      .launch({
        headless: true,
        args: process.env.CHROME_NO_SANDBOX === "1" ? ["--no-sandbox"] : [],
      })
      .then((browser) => {
        browser.on("disconnected", () => (browserPromise = null)); // relaunch on next request
        return browser;
      })
      .catch((error) => {
        browserPromise = null;
        throw error;
      });
  }
  return browserPromise;
}

let active = 0;
const waiting = [];
async function withSlot(fn) {
  if (active >= MAX_CONCURRENCY) await new Promise((resolve) => waiting.push(resolve));
  active++;
  try {
    return await fn();
  } finally {
    active--;
    waiting.shift()?.();
  }
}

class RenderError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

async function render(url) {
  if (!/^https?:\/\//i.test(url)) throw new RenderError(422, "Only http and https URLs can be rendered");
  if (!(await isAllowedUrl(url, new Map()))) {
    throw new RenderError(422, "That URL points to a private or local address, which isn't allowed");
  }
  const browser = await getBrowser();
  const context = await browser.createBrowserContext(); // fresh cookies and storage every time
  try {
    const page = await context.newPage();
    const cache = new Map();
    await page.setBypassServiceWorker(true);
    await page.setUserAgent((await browser.userAgent()) + " KnowledgeBaseBot/1.0");
    await page.setRequestInterception(true);
    page.on("request", async (request) => {
      if (request.isInterceptResolutionHandled()) return;
      if (BLOCKED_RESOURCES.has(request.resourceType())) return request.abort("blockedbyclient");
      const allowed = await isAllowedUrl(request.url(), cache);
      if (request.isInterceptResolutionHandled()) return;
      if (!allowed) console.warn(`blocked request to ${request.url().slice(0, 200)}`);
      return allowed ? request.continue() : request.abort("blockedbyclient");
    });

    let response = null;
    try {
      response = await page.goto(url, { waitUntil: "networkidle2", timeout: NAV_TIMEOUT_MS });
    } catch (error) {
      if (/ERR_BLOCKED_BY_CLIENT/.test(error.message)) {
        throw new RenderError(422, "The page redirected to a private or local address, which isn't allowed");
      }
      // Pages that never go quiet (analytics, polling) still have content worth reading.
      if (!(error instanceof puppeteer.TimeoutError) || page.url() === "about:blank") {
        throw new RenderError(502, `Could not load ${url}`);
      }
    }
    await new Promise((resolve) => setTimeout(resolve, SETTLE_MS));
    if (page.url().startsWith("chrome-error://")) {
      // A script sent the page somewhere that was blocked or failed to load.
      throw new RenderError(422, "The page navigated to an address that isn't allowed or didn't load");
    }
    const html = await page.content();
    if (Buffer.byteLength(html) > MAX_HTML_BYTES) throw new RenderError(413, "The page is too large");
    return { url: page.url(), status: response ? response.status() : 200, title: await page.title(), html };
  } finally {
    await context.close().catch(() => {});
  }
}

// ---------------------------------------------------------------------------
// HTTP
// ---------------------------------------------------------------------------
function send(res, status, body) {
  const data = JSON.stringify(body);
  res.writeHead(status, { "content-type": "application/json", "content-length": Buffer.byteLength(data) });
  res.end(data);
}

function readJson(req, limit = 16 * 1024) {
  return new Promise((resolve, reject) => {
    let size = 0;
    const chunks = [];
    req.on("data", (chunk) => {
      size += chunk.length;
      if (size > limit) {
        reject(new RenderError(413, "Request too large"));
        req.destroy();
      } else chunks.push(chunk);
    });
    req.on("end", () => {
      try {
        resolve(JSON.parse(Buffer.concat(chunks).toString("utf8") || "{}"));
      } catch {
        reject(new RenderError(400, "Body must be JSON"));
      }
    });
    req.on("error", reject);
  });
}

const server = http.createServer(async (req, res) => {
  if (req.method === "GET" && req.url === "/health") return send(res, 200, { ok: true });
  if (req.method !== "POST" || req.url !== "/render") return send(res, 404, { error: "Not found" });
  const started = Date.now();
  try {
    const { url } = await readJson(req);
    if (typeof url !== "string" || !url) throw new RenderError(400, "url is required");
    const result = await withSlot(() => render(url));
    console.log(`rendered ${url} -> ${result.status} (${result.html.length} chars, ${Date.now() - started} ms)`);
    send(res, 200, result);
  } catch (error) {
    const status = error instanceof RenderError ? error.status : 500;
    if (status === 500) console.error(error);
    else console.warn(`render failed (${status}): ${error.message}`);
    send(res, status, { error: status === 500 ? "The renderer failed" : error.message });
  }
});

server.listen(PORT, () => console.log(`renderer listening on ${PORT} (private networks ${ALLOW_PRIVATE ? "allowed" : "blocked"})`));
for (const signal of ["SIGTERM", "SIGINT"]) {
  process.on(signal, async () => {
    server.close();
    if (browserPromise) await (await browserPromise).close().catch(() => {});
    process.exit(0);
  });
}
