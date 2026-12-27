/**
 * Guard: CarModPicker's theme sets every token `@webbpulse/ui` defines, so the
 * package's neutral fallback never decides how a component looks here.
 */

import { readFileSync } from 'fs';
import { createRequire } from 'module';
import { resolve } from 'path';
import { describe, expect, it } from 'vitest';

const TOKEN_DECLARATION_RE = /(--wp-[a-z0-9-]+)\s*:/g;

/**
 * Lists the distinct `--wp-*` custom properties a stylesheet declares.
 *
 * @param css - The stylesheet source.
 * @returns The declared token names, sorted.
 */
const declaredTokens = (css: string): string[] =>
  [...new Set([...css.matchAll(TOKEN_DECLARATION_RE)].map((m) => m[1] ?? ''))]
    .filter((name) => name !== '')
    .sort();

const require = createRequire(import.meta.url);
const packageTokens = declaredTokens(
  readFileSync(require.resolve('@webbpulse/ui/tokens.css'), 'utf8')
);
const themeTokens = declaredTokens(
  readFileSync(resolve(__dirname, 'tokens.css'), 'utf8')
);

describe('CarModPicker theme tokens', () => {
  it('reads a non-empty token list from @webbpulse/ui', () => {
    expect(packageTokens.length).toBeGreaterThan(0);
  });

  it('sets every token @webbpulse/ui defines', () => {
    expect(packageTokens.filter((name) => !themeTokens.includes(name))).toEqual(
      []
    );
  });

  it('sets no token @webbpulse/ui does not define', () => {
    expect(themeTokens.filter((name) => !packageTokens.includes(name))).toEqual(
      []
    );
  });
});
