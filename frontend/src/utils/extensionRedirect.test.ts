import { describe, expect, it } from 'vitest';
import { allowedExtensionIds } from './extensionRedirect';

describe('allowedExtensionIds', () => {
  it('reads a comma separated list', () => {
    expect(
      allowedExtensionIds({ VITE_ALLOWED_EXTENSION_IDS: 'aaa, bbb ,ccc' })
    ).toEqual(['aaa', 'bbb', 'ccc']);
  });

  it('trusts nothing when the variable is unset', () => {
    expect(allowedExtensionIds({})).toEqual([]);
    expect(allowedExtensionIds({ VITE_ALLOWED_EXTENSION_IDS: '' })).toEqual([]);
  });
});
