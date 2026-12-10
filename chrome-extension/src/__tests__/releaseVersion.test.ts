/**
 * The release job derives its version from tags and stamps only the built
 * manifest, so these rules are what keep every publish strictly increasing
 * without committing to a protected branch.
 */

import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  latestReleaseVersion,
  planRelease,
  runCli,
  stampManifestVersion,
} from '../../scripts/release-version.ts';

describe('latestReleaseVersion', () => {
  it('orders numerically, not lexically', () => {
    expect(
      latestReleaseVersion([
        'chrome-extension-v1.1.9',
        'chrome-extension-v1.1.19',
        'chrome-extension-v1.1.2',
      ])
    ).toBe('1.1.19');
  });

  it('ignores tags without the prefix or a strict version', () => {
    expect(
      latestReleaseVersion([
        '2026-12-09-release',
        'chrome-extension-v9.9',
        'chrome-extension-v2.0.0-rc1',
        'chrome-extension-v1.0.3',
      ])
    ).toBe('1.0.3');
  });

  it('returns null when nothing has been released', () => {
    expect(latestReleaseVersion([])).toBeNull();
  });
});

describe('planRelease', () => {
  it('bumps the patch of the newest tag', () => {
    expect(
      planRelease(
        ['chrome-extension-v1.1.18', 'chrome-extension-v1.1.19'],
        '1.1.18'
      )
    ).toEqual({
      last: '1.1.19',
      next: '1.1.20',
      tag: 'chrome-extension-v1.1.20',
    });
  });

  it('falls back to the manifest version before the first tag', () => {
    expect(planRelease([], '1.4.0')).toEqual({
      last: null,
      next: '1.4.1',
      tag: 'chrome-extension-v1.4.1',
    });
  });

  it('follows a hand-raised manifest version past the newest tag', () => {
    expect(planRelease(['chrome-extension-v1.0.3'], '2.0.0')).toEqual({
      last: '1.0.3',
      next: '2.0.1',
      tag: 'chrome-extension-v2.0.1',
    });
  });

  it('rejects a malformed manifest version', () => {
    expect(() => planRelease([], '1.4')).toThrow(/MAJOR.MINOR.PATCH/);
    expect(() => planRelease(['chrome-extension-v1.0.3'], '1.4')).toThrow(
      /MAJOR.MINOR.PATCH/
    );
  });
});

describe('stampManifestVersion', () => {
  it('rewrites only the version', () => {
    const stamped = stampManifestVersion(
      JSON.stringify({
        name: 'CarModPicker',
        version: '1.0.0',
        manifest_version: 3,
      }),
      '1.2.3'
    );
    expect(JSON.parse(stamped)).toEqual({
      name: 'CarModPicker',
      version: '1.2.3',
      manifest_version: 3,
    });
    expect(stamped.endsWith('}\n')).toBe(true);
  });

  it('refuses a version the Web Store would reject', () => {
    expect(() => stampManifestVersion('{}', 'v1.2.3')).toThrow(/non MAJOR/);
  });

  it('refuses a manifest that is not an object', () => {
    expect(() => stampManifestVersion('[]', '1.2.3')).toThrow(
      /not a JSON object/
    );
  });
});

describe('runCli', () => {
  const manifestPath = (): string => {
    const path = join(
      mkdtempSync(join(tmpdir(), 'release-version-')),
      'manifest.json'
    );
    writeFileSync(path, JSON.stringify({ version: '1.1.18' }));
    return path;
  };

  it('prints GITHUB_OUTPUT lines for the next release', () => {
    expect(
      runCli(['next', manifestPath()], 'chrome-extension-v1.1.19\nother-tag\n')
    ).toBe('last=1.1.19\nnew=1.1.20\ntag=chrome-extension-v1.1.20\n');
  });

  it('prints an empty last version before the first tag', () => {
    expect(runCli(['latest'], '')).toBe('last=\n');
  });

  it('stamps the manifest file in place', () => {
    const path = manifestPath();
    runCli(['stamp', path, '1.1.20'], '');
    expect(JSON.parse(readFileSync(path, 'utf-8'))).toEqual({
      version: '1.1.20',
    });
  });

  it('rejects an unknown command', () => {
    expect(() => runCli(['bump'], '')).toThrow(/usage/);
  });
});
