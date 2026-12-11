/**
 * Tests for findOption.
 */

import { describe, expect, it } from 'vitest';
import { findOption } from './options';

const SIZES = ['small', 'large'] as const;

describe('findOption', () => {
  it('returns the option that equals the value', () => {
    expect(findOption(SIZES, 'large')).toBe('large');
  });

  it('returns undefined for a value outside the options', () => {
    expect(findOption(SIZES, 'medium')).toBeUndefined();
  });

  it('matches case-sensitively', () => {
    expect(findOption(SIZES, 'Small')).toBeUndefined();
  });
});
