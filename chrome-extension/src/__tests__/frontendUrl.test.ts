import { describe, expect, it } from 'vitest';

import { frontendUrlFor } from '../utils/frontendUrl';

describe('frontendUrlFor', () => {
  it('maps a missing or non-string setting to production', () => {
    expect(frontendUrlFor(undefined)).toBe('https://www.carmodpicker.com');
    expect(frontendUrlFor('')).toBe('https://www.carmodpicker.com');
    expect(frontendUrlFor(42)).toBe('https://www.carmodpicker.com');
  });

  it('maps local API URLs to the local dev server', () => {
    expect(frontendUrlFor('http://localhost:8000/api')).toBe(
      'http://localhost:4000'
    );
    expect(frontendUrlFor('http://127.0.0.1:8000/api')).toBe(
      'http://localhost:4000'
    );
  });

  it('maps the staging API to the staging web app', () => {
    expect(frontendUrlFor('https://api.staging.carmodpicker.com/api')).toBe(
      'https://staging.carmodpicker.com'
    );
  });

  it('maps the production API to the production web app', () => {
    expect(frontendUrlFor('https://api.carmodpicker.com/api')).toBe(
      'https://www.carmodpicker.com'
    );
  });
});
