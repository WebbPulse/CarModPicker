// Post-build step: crawl the freshly built SPA in a headless Chrome, snapshot
// each public route's rendered HTML, and write it back into dist/ so S3 can
// serve fully-rendered HTML for those routes. Routes not listed here fall
// back to the SPA shell (index.html) via CloudFront's error response.
//
// Why this exists: AdSense/bot crawlers see dist/index.html as a mostly empty
// shell until JS runs. Static routes have no API dependencies, so we can
// render them once at build time with real content baked in.
//
// Run via `npm run build` (wired as a postbuild script).

import { createServer } from 'node:http';
import { mkdir, readFile, readdir, writeFile } from 'node:fs/promises';
import { existsSync } from 'node:fs';
import { dirname, extname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import puppeteer from 'puppeteer';
import { findExternalMarkup, stripExternalMarkup } from './externalMarkup.mjs';

const __dirname = dirname(fileURLToPath(import.meta.url));
const DIST = resolve(__dirname, '..', 'dist');

// Only prerender routes that render correctly without backend data. The home
// page renders its hero + layout synchronously; its featured-builds/popular-
// parts sections will show loading or empty states in the snapshot, which is
// acceptable (head metadata + hero content are what matter for crawlers).
const ROUTES = [
  '/',
  '/about',
  '/privacy-policy',
  '/terms-of-service',
  '/contact-us',
  '/support',
  '/pricing',
];

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.mjs': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.gif': 'image/gif',
  '.ico': 'image/x-icon',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
  '.ttf': 'font/ttf',
  '.map': 'application/json; charset=utf-8',
  '.xml': 'application/xml; charset=utf-8',
  '.txt': 'text/plain; charset=utf-8',
  '.webmanifest': 'application/manifest+json',
};

function serveDist() {
  return new Promise((resolvePromise) => {
    const server = createServer(async (req, res) => {
      const path = (req.url || '/').split('?')[0];
      const fileCandidate = path === '/' ? '/index.html' : path;
      const filePath = join(DIST, fileCandidate);

      try {
        const body = await readFile(filePath);
        res.setHeader(
          'Content-Type',
          MIME[extname(filePath)] ?? 'application/octet-stream'
        );
        res.end(body);
      } catch {
        // SPA fallback — same behavior as CloudFront 403/404 → /index.html.
        const body = await readFile(join(DIST, 'index.html'));
        res.setHeader('Content-Type', 'text/html; charset=utf-8');
        res.end(body);
      }
    });
    server.listen(0, '127.0.0.1', () => resolvePromise(server));
  });
}

// Vite's dynamic-import preload helper injects <link rel="modulepreload"> at
// runtime, resolved against the page origin — which here is the throwaway
// 127.0.0.1 server. Those elements were never in the built template, so drop
// them before snapshotting rather than baking localhost URLs into deployed HTML.
async function stripRuntimePreloads(page) {
  return page.evaluate(() => {
    let removed = 0;
    for (const link of document.querySelectorAll('link[rel="modulepreload"]')) {
      if (link.dataset.prerenderTemplate === undefined) {
        link.remove();
        removed += 1;
      } else {
        delete link.dataset.prerenderTemplate;
      }
    }
    return removed;
  });
}

// Marks the template's own modulepreload links, before the module graph runs,
// so the runtime-injected ones can be told apart.
async function markTemplatePreloads(page) {
  await page.evaluateOnNewDocument(() => {
    const mark = () => {
      for (const link of document.querySelectorAll(
        'link[rel="modulepreload"]'
      )) {
        link.dataset.prerenderTemplate = '';
      }
    };
    mark();
    document.addEventListener('readystatechange', mark, { once: true });
  });
}

// Last line of defence: any surviving absolute reference to the throwaway
// origin becomes root-relative, which is what the deployed site serves from.
function rewriteBaseUrl(html, baseUrl) {
  return html
    .split(baseUrl + '/')
    .join('/')
    .split(baseUrl)
    .join('/');
}

/**
 * Snapshot one route, failing if the throwaway server's own origin survives.
 *
 * Only that origin must not survive: a snapshot still pointing at it would send
 * the deployed site to a port nothing serves. The configured API origin is a
 * different matter, and on a local stack it is itself a 127.0.0.1 URL, so
 * matching every local origin would fail a build whose only fault is that the
 * backend it was pointed at runs on this machine.
 */
async function snapshotRoute(page, baseUrl, port, route) {
  const url = baseUrl + route;
  await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 30_000 });

  // Give effects a beat to run (useDocumentMeta sets title/description in an
  // effect; some routes fire API calls that will time out with no backend).
  // We don't wait for network idle because failing API calls can stall for
  // many seconds. 1.5s is plenty for the synchronous content we care about.
  await new Promise((r) => setTimeout(r, 1500));

  await stripRuntimePreloads(page);

  const raw = await page.evaluate(
    () => '<!doctype html>\n' + document.documentElement.outerHTML
  );
  const html = stripExternalMarkup(rewriteBaseUrl(raw, baseUrl));

  if (html.includes(baseUrl) || html.includes(`localhost:${port}`)) {
    throw new Error(
      `prerendered ${route} still references the prerender server ${baseUrl} after cleanup`
    );
  }

  const outPath =
    route === '/'
      ? join(DIST, 'index.html')
      : join(DIST, route.replace(/^\//, ''), 'index.html');

  await mkdir(dirname(outPath), { recursive: true });
  await writeFile(outPath, html, 'utf8');
  return outPath;
}

/**
 * Fails the build when any HTML file in dist/ loads from another origin.
 *
 * Checks every file rather than the prerendered ones alone, because CloudFront
 * answers unknown paths, token links included, with dist/index.html.
 *
 * @returns {Promise<number>} How many files were checked.
 */
async function assertNoExternalMarkup() {
  const problems = [];
  const files = (await readdir(DIST, { recursive: true })).filter((file) =>
    file.endsWith('.html')
  );
  for (const file of files) {
    const found = findExternalMarkup(await readFile(join(DIST, file), 'utf8'));
    problems.push(...found.map((tag) => `  dist/${file}: ${tag}`));
  }
  if (problems.length > 0) {
    throw new Error(
      `built HTML loads from an origin that is not allowed:\n${problems.join('\n')}`
    );
  }
  return files.length;
}

async function main() {
  if (!existsSync(DIST)) {
    throw new Error(`dist/ does not exist at ${DIST} — run vite build first.`);
  }

  const server = await serveDist();
  const { port } = server.address();
  const baseUrl = `http://127.0.0.1:${port}`;

  const browser = await puppeteer.launch({
    headless: true,
    args: ['--no-sandbox', '--disable-setuid-sandbox'],
  });

  const start = Date.now();
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(30_000);
    await markTemplatePreloads(page);
    // Silence failed API calls so they don't pollute build logs.
    await page.setRequestInterception(true);
    page.on('request', (req) => {
      const reqUrl = req.url();
      if (new URL(reqUrl).origin === baseUrl || reqUrl.startsWith('data:')) {
        req.continue();
      } else {
        // External (Google Fonts, analytics) and /api calls are aborted
        // quickly so snapshots don't wait on them.
        req.abort('failed');
      }
    });

    for (const route of ROUTES) {
      const out = await snapshotRoute(page, baseUrl, port, route);
      console.log(
        `  prerendered ${route.padEnd(22)} → ${out.replace(DIST, 'dist')}`
      );
    }
  } finally {
    await browser.close();
    await new Promise((r) => server.close(() => r()));
  }

  const checked = await assertNoExternalMarkup();
  console.log(`  checked ${checked} HTML files for external markup`);

  const elapsed = ((Date.now() - start) / 1000).toFixed(1);
  console.log(
    `\n✓ prerender complete (${ROUTES.length} routes in ${elapsed}s)`
  );
}

main().catch((err) => {
  console.error('prerender failed:', err);
  process.exit(1);
});
