import { createServer, request as httpRequest, type Server } from 'node:http';
import type { AddressInfo } from 'node:net';
import { test, expect } from '@playwright/test';

const APEX = 'carmodpicker.localhost';
const WWW = `www.${APEX}`;

/** Which host the simulated edge treats as canonical. */
type Canonical = 'www' | 'apex';

/** The two hostnames in front of the dev server, as the edge redirects them. */
interface Edge {
  server: Server;
  port: number;
  canonical: Canonical;
  documents: string[];
}

/**
 * Encodes a URL's query once more, as the edge did before the apex switch.
 *
 * @param url - A path with an optional query of `key=value` segments.
 * @returns The path with every query key and value encoded again.
 */
function reencodeQuery(url: string): string {
  const [path = '', query] = url.split('?');
  if (query === undefined) return path;
  const segments = query
    .split('&')
    .map((segment) => segment.split('=').map(encodeURIComponent).join('='));
  return `${path}?${segments.join('&')}`;
}

/**
 * Starts an edge that redirects like production did before the apex switch
 * (`www`) or as it does now (`apex`), and proxies everything else to the app.
 *
 * @param appUrl - Base URL of the running app.
 * @returns The listening edge, starting with www canonical.
 */
async function startEdge(appUrl: string): Promise<Edge> {
  const edge: Edge = {
    server: createServer((incoming, outgoing) => {
      const host = (incoming.headers.host ?? '').split(':')[0] ?? '';
      const url = incoming.url ?? '/';
      if (incoming.headers['sec-fetch-dest'] === 'document') {
        edge.documents.push(`${host}${url}`);
      }
      if (host === APEX && edge.canonical === 'www') {
        outgoing.writeHead(301, {
          location: `http://${WWW}:${String(edge.port)}${reencodeQuery(url)}`,
        });
        outgoing.end();
        return;
      }
      if (host === WWW && edge.canonical === 'apex') {
        const separator = url.includes('?') ? '&' : '?';
        outgoing.writeHead(302, {
          location: `http://${APEX}:${String(edge.port)}${url}${separator}from_www=1`,
          'cache-control': 'no-store',
        });
        outgoing.end();
        return;
      }
      const upstream = httpRequest(
        new URL(url, appUrl),
        {
          method: incoming.method,
          headers: { ...incoming.headers, host: new URL(appUrl).host },
        },
        (response) => {
          outgoing.writeHead(response.statusCode ?? 502, response.headers);
          response.pipe(outgoing);
        }
      );
      upstream.on('error', () => outgoing.destroy());
      incoming.pipe(upstream);
    }),
    port: 0,
    canonical: 'www',
    documents: [],
  };
  await new Promise<void>((resolve) => {
    edge.server.listen(0, resolve);
  });
  edge.port = (edge.server.address() as AddressInfo).port;
  return edge;
}

for (const path of ['/', '/about?ref=cold%20air%2Bintake']) {
  test(`a cached apex to www redirect does not loop on ${path}`, async ({
    page,
    baseURL,
  }) => {
    const edge = await startEdge(baseURL ?? 'http://localhost:4000');
    const plainUrl = `http://${APEX}:${String(edge.port)}${path}`;
    try {
      await page.goto(plainUrl);
      expect(new URL(page.url()).hostname).toBe(WWW);

      edge.canonical = 'apex';
      edge.documents.length = 0;
      const refreshed = page.waitForResponse(
        (response) =>
          response.url() === plainUrl &&
          response.request().resourceType() === 'fetch'
      );
      await page.goto(plainUrl);
      const separator = path.includes('?') ? '&' : '?';
      expect(edge.documents).toEqual([
        `${WWW}${reencodeQuery(path)}`,
        `${APEX}${reencodeQuery(path)}${separator}from_www=1`,
      ]);
      await expect(page).toHaveURL(plainUrl);
      expect((await refreshed).status()).toBe(200);
      await (await refreshed).finished();

      edge.documents.length = 0;
      await page.goto(plainUrl);
      expect(edge.documents).toEqual([`${APEX}${path}`]);
      await expect(page).toHaveURL(plainUrl);
    } finally {
      edge.server.closeAllConnections();
      edge.server.close();
    }
  });
}
