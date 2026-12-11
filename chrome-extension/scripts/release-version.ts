/// <reference types="node" />

/**
 * Release versioning for the Chrome extension.
 *
 * The published version is one patch above the newer of the newest
 * `chrome-extension-vX.Y.Z` tag and the committed manifest version, stamped
 * into the built `manifest.json` only, so a release never has to commit a
 * version bump to a protected branch.
 *
 * Usage:
 *   git tag -l 'chrome-extension-v*' | node scripts/release-version.ts next manifest.json
 *   git tag -l 'chrome-extension-v*' | node scripts/release-version.ts latest
 *   node scripts/release-version.ts stamp manifest.json 1.2.3
 *
 * `next` and `latest` print `key=value` lines ready to append to
 * `$GITHUB_OUTPUT`.
 */

import { readFileSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

/** The tag prefix every extension release carries. */
export const TAG_PREFIX = 'chrome-extension-v';

/** A parsed `MAJOR.MINOR.PATCH` version. */
export type Version = readonly [number, number, number];

const VERSION_PATTERN = /^(\d+)\.(\d+)\.(\d+)$/;

/**
 * Parse a strict `MAJOR.MINOR.PATCH` version.
 *
 * @param text - The candidate version string.
 * @returns The parsed version, or `null` when `text` is not strict semver core.
 */
export function parseVersion(text: string): Version | null {
  const match = VERSION_PATTERN.exec(text.trim());
  if (!match) {
    return null;
  }
  const [, major, minor, patch] = match;
  return [Number(major), Number(minor), Number(patch)];
}

/**
 * Format a parsed version as `MAJOR.MINOR.PATCH`.
 *
 * @param version - The version to format.
 * @returns The dotted version string.
 */
export function formatVersion(version: Version): string {
  return version.join('.');
}

/**
 * Order two versions numerically.
 *
 * @param a - The first version.
 * @param b - The second version.
 * @returns A negative number when `a < b`, positive when `a > b`, else zero.
 */
export function compareVersions(a: Version, b: Version): number {
  return a[0] - b[0] || a[1] - b[1] || a[2] - b[2];
}

/**
 * Find the newest released version among git tag names.
 *
 * Tags that do not carry the release prefix or a strict version are ignored.
 *
 * @param tags - Tag names, such as the lines of `git tag -l`.
 * @returns The newest released version, or `null` when there is none.
 */
export function latestReleaseVersion(tags: readonly string[]): string | null {
  let latest: Version | null = null;
  for (const tag of tags) {
    const name = tag.trim();
    if (!name.startsWith(TAG_PREFIX)) {
      continue;
    }
    const version = parseVersion(name.slice(TAG_PREFIX.length));
    if (version && (!latest || compareVersions(version, latest) > 0)) {
      latest = version;
    }
  }
  return latest ? formatVersion(latest) : null;
}

/** The versions a release run needs. */
export interface ReleasePlan {
  /** The newest released version, or `null` before the first tagged release. */
  readonly last: string | null;
  /** The version this run publishes. */
  readonly next: string;
  /** The tag this run creates. */
  readonly tag: string;
}

/**
 * Plan the next release: one patch above the newer of the newest tag and the
 * committed manifest version, so a hand-raised manifest sets the next line.
 *
 * @param tags - Tag names, such as the lines of `git tag -l`.
 * @param manifestVersion - The `version` field of the committed manifest.
 * @returns The last and next versions and the tag to create.
 * @throws Error when `manifestVersion` is not strict semver.
 */
export function planRelease(
  tags: readonly string[],
  manifestVersion: string
): ReleasePlan {
  const manifest = parseVersion(manifestVersion);
  if (!manifest) {
    throw new Error(
      `manifest.json version is not MAJOR.MINOR.PATCH: ${manifestVersion}`
    );
  }
  const last = latestReleaseVersion(tags);
  const tagged = last ? parseVersion(last) : null;
  const base =
    tagged && compareVersions(tagged, manifest) > 0 ? tagged : manifest;
  const next = formatVersion([base[0], base[1], base[2] + 1]);
  return { last, next, tag: `${TAG_PREFIX}${next}` };
}

/**
 * Set the `version` field of a manifest document.
 *
 * @param manifestJson - The manifest file's contents.
 * @param version - The version to stamp.
 * @returns The rewritten manifest, two-space indented with a trailing newline.
 * @throws Error when `version` is not strict semver or the manifest is not a JSON object.
 */
export function stampManifestVersion(
  manifestJson: string,
  version: string
): string {
  if (!parseVersion(version)) {
    throw new Error(
      `Refusing to stamp a non MAJOR.MINOR.PATCH version: ${version}`
    );
  }
  const manifest: unknown = JSON.parse(manifestJson);
  if (
    typeof manifest !== 'object' ||
    manifest === null ||
    Array.isArray(manifest)
  ) {
    throw new Error('manifest.json is not a JSON object');
  }
  return `${JSON.stringify({ ...manifest, version }, null, 2)}\n`;
}

/**
 * Read the `version` field of a manifest file.
 *
 * @param path - The manifest file path.
 * @returns The version string, or an empty string when the field is missing.
 */
function readManifestVersion(path: string): string {
  const manifest: unknown = JSON.parse(readFileSync(path, 'utf-8'));
  if (
    typeof manifest === 'object' &&
    manifest !== null &&
    'version' in manifest
  ) {
    const { version } = manifest;
    return typeof version === 'string' ? version : '';
  }
  return '';
}

/**
 * Run one command line invocation.
 *
 * @param args - The arguments after the script path.
 * @param stdin - Standard input, holding tag names for `next` and `latest`.
 * @returns The text to print.
 * @throws Error on an unknown command or missing argument.
 */
export function runCli(args: readonly string[], stdin: string): string {
  const [command, first, second] = args;
  const tags = stdin.split('\n').filter((line) => line.trim() !== '');
  if (command === 'latest') {
    return `last=${latestReleaseVersion(tags) ?? ''}\n`;
  }
  if (command === 'next' && first) {
    const plan = planRelease(tags, readManifestVersion(first));
    return `last=${plan.last ?? ''}\nnew=${plan.next}\ntag=${plan.tag}\n`;
  }
  if (command === 'stamp' && first && second) {
    writeFileSync(
      first,
      stampManifestVersion(readFileSync(first, 'utf-8'), second)
    );
    return `stamped ${first} with ${second}\n`;
  }
  throw new Error(
    'usage: release-version.ts latest | next <manifest.json> | stamp <manifest.json> <version>'
  );
}

/**
 * Report whether this module is the process entry point.
 *
 * @returns True when run directly with `node`, false when imported.
 */
function isEntryPoint(): boolean {
  const entry = process.argv[1];
  return (
    entry !== undefined && resolve(entry) === fileURLToPath(import.meta.url)
  );
}

if (isEntryPoint()) {
  const needsStdin = process.argv[2] === 'latest' || process.argv[2] === 'next';
  process.stdout.write(
    runCli(process.argv.slice(2), needsStdin ? readFileSync(0, 'utf-8') : '')
  );
}
