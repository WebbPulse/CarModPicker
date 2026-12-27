import { readFileSync } from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { describe, expect, it } from 'vitest';
import { z } from 'zod';

const TEMPLATE_PATH = path.resolve(
  process.cwd(),
  '../terraform/cloudfront_functions/viewer_request.js.tftpl'
);

const resultSchema = z.object({
  uri: z.string().optional(),
  statusCode: z.number().optional(),
  headers: z.record(z.string(), z.object({ value: z.string() })),
});

type HandlerResult = z.infer<typeof resultSchema>;

interface QueryEntry {
  value: string;
  multiValue?: { value: string }[];
}

/**
 * Runs the CloudFront viewer-request handler as Terraform would render it.
 *
 * @param host - The Host header the viewer sent.
 * @param uri - The request path.
 * @param querystring - The query in the CloudFront Functions event shape.
 * @returns The redirect response, or the request passed on to the origin.
 */
function handle(
  host: string,
  uri: string,
  querystring: Record<string, QueryEntry> = {}
): HandlerResult {
  const source = readFileSync(TEMPLATE_PATH, 'utf8').replaceAll(
    '${domain}',
    'carmodpicker.com'
  );
  const event = {
    request: { uri, querystring, headers: { host: { value: host } } },
  };
  const result: unknown = vm.runInNewContext(`${source};appHandler(event)`, {
    event,
  });
  return resultSchema.parse(result);
}

describe('viewer-request CloudFront function', () => {
  it('sends www to a marked apex URL that is never cached', () => {
    const result = handle('www.carmodpicker.com', '/');
    expect(result.statusCode).toBe(302);
    expect(result.headers['location']?.value).toBe(
      'https://carmodpicker.com/?from_www=1'
    );
    expect(result.headers['cache-control']?.value).toBe('no-store');
  });

  it('keeps the path and the encoded query as received', () => {
    const result = handle('www.carmodpicker.com', '/builds', {
      state: { value: 'a%2Bb%20c' },
      tag: { value: 'x', multiValue: [{ value: 'x' }, { value: 'y' }] },
    });
    expect(result.headers['location']?.value).toBe(
      'https://carmodpicker.com/builds?state=a%2Bb%20c&tag=x&tag=y&from_www=1'
    );
  });

  it.each([
    ['/', '/'],
    ['/parts', '/parts/index.html'],
    ['/parts/', '/parts/index.html'],
    ['/assets/app.js', '/assets/app.js'],
    ['/.well-known/webauthn', '/.well-known/webauthn'],
  ])('serves %s on the apex from %s without redirecting', (uri, expected) => {
    const result = handle('carmodpicker.com', uri);
    expect(result.statusCode).toBeUndefined();
    expect(result.uri).toBe(expected);
  });
});
