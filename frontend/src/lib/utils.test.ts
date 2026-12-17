import { describe, expect, it } from 'vitest';

import { cn } from './utils';

describe('cn', () => {
  it('lets a later Tailwind utility override a conflicting earlier one', () => {
    expect(cn('px-3 py-2', 'px-6')).toBe('py-2 px-6');
  });

  it('keeps dictionary keys whose value is truthy and flattens arrays', () => {
    expect(
      cn('base', { active: true, hidden: false }, ['nested', ['deep']])
    ).toBe('base active nested deep');
  });

  it('drops falsy values', () => {
    expect(cn('a', undefined, null, false, '', 'b')).toBe('a b');
  });
});
