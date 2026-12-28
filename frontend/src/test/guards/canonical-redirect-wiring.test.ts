import { readFileSync } from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { REDIRECT_MARKER_SEGMENT } from '../../lib/canonicalRedirect';

/**
 * Reads one Terraform file of this repository with its whitespace collapsed.
 *
 * @param name - The file name inside `terraform/`.
 * @returns The file's text on one line.
 */
function readTerraform(name: string): string {
  const file = path.resolve(process.cwd(), '../terraform', name);
  return readFileSync(file, 'utf8').replaceAll(/\s+/g, ' ');
}

/**
 * Reads the settings the frontend module builds its viewer-request function from.
 *
 * @returns Each quoted setting of `viewer_request_function` by name.
 */
function readRedirectSettings(): Map<string, string> {
  const block = /viewer_request_function = \{([^}]*)\}/.exec(
    readTerraform('cloudfront.tf')
  )?.[1];
  const settings = (block ?? '').matchAll(/(\w+) = "([^"]*)"/g);
  return new Map(
    Array.from(settings, ([, key = '', value = '']) => [key, value])
  );
}

describe('canonical redirect wiring', () => {
  it('keeps the apex canonical at the edge', () => {
    expect(readRedirectSettings().get('canonical_host')).toBe('apex');
  });

  it('has the edge add the marker the app strips', () => {
    const marker = readRedirectSettings().get('redirect_marker') ?? '';
    expect(`${marker}=1`).toBe(REDIRECT_MARKER_SEGMENT);
  });

  it('wraps the same handler in the staging access gate', () => {
    expect(readTerraform('staging_access_gate.tf')).toContain(
      'viewer_request_handler_js = module.frontend.viewer_request_handler_js'
    );
  });
});
