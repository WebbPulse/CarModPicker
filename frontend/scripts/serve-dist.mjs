/**
 * Serves dist/ the way CloudFront serves the bucket, for the end to end tests:
 * a file or prerendered route directory as is, index.html for everything else,
 * and the `script-src` policy declared in terraform/cloudfront.tf.
 *
 * Usage: `node scripts/serve-dist.mjs <port>`.
 */

import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { extname, join, normalize, resolve } from 'node:path';

const ROOT = resolve(import.meta.dirname, '..');
const DIST = join(ROOT, 'dist');
const CLOUDFRONT = resolve(ROOT, '..', 'terraform', 'cloudfront.tf');

/** @type {Record<string, string>} */
const CONTENT_TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
};

/**
 * Builds the `script-src` directive from the Terraform declaration.
 *
 * @returns {Promise<string>} The Content-Security-Policy header value.
 */
async function scriptPolicy() {
  const source = await readFile(CLOUDFRONT, 'utf8');
  const block = /script_src\s*=\s*\[([^\]]*)\]/.exec(source)?.[1];
  if (block === undefined) throw new Error('no script_src in cloudfront.tf');
  const sources = [...block.matchAll(/"([^"]+)"/g)].map((match) => match[1]);
  return `script-src 'self' ${sources.join(' ')}`;
}

/**
 * Finds the file CloudFront would answer a path with.
 *
 * @param {string} pathname - The requested path.
 * @returns {Promise<{ body: Buffer, type: string }>} The body and its type.
 */
async function lookUp(pathname) {
  const file = join(DIST, normalize(pathname));
  for (const candidate of [file, join(file, 'index.html')]) {
    try {
      const body = await readFile(candidate);
      return {
        body,
        type: CONTENT_TYPES[extname(candidate)] ?? 'application/octet-stream',
      };
    } catch {
      continue;
    }
  }
  return {
    body: await readFile(join(DIST, 'index.html')),
    type: 'text/html; charset=utf-8',
  };
}

const policy = await scriptPolicy();
const port = Number(process.argv[2] ?? 4173);

createServer((request, response) => {
  const { pathname } = new URL(request.url ?? '/', 'http://localhost');
  lookUp(pathname).then(
    ({ body, type }) => {
      response.setHeader('Content-Type', type);
      response.setHeader('Content-Security-Policy', policy);
      response.end(body);
    },
    () => {
      response.statusCode = 500;
      response.end();
    }
  );
}).listen(port, 'localhost');
