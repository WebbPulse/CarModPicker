/**
 * Tests for api error message extraction.
 */

import { describe, expect, it } from 'vitest';
import { ApiError } from '@webbpulse/api-client';
import { buildApiError } from '../test/apiResponse';
import { getApiErrorCode, getApiErrorDetails } from './apiError';

/** The envelope every backend renders on a non-2xx. */
const envelope = (over: Record<string, unknown> = {}) => ({
  success: false,
  status: 400,
  message: 'Something specific went wrong.',
  request_id: 'req-1',
  ...over,
});

describe('getApiErrorCode', () => {
  it.each([
    'UNAUTHORIZED',
    'BAD_REQUEST',
    'VALIDATION_ERROR',
    'NOT_FOUND',
    'PART_ALREADY_EXISTS',
  ])('reads %s off the envelope', (code) => {
    const err = buildApiError(400, envelope({ error_code: code }));
    expect(getApiErrorCode(err)).toBe(code);
  });

  it('is undefined when the envelope carries no code', () => {
    expect(getApiErrorCode(buildApiError(400, envelope()))).toBeUndefined();
  });

  it('is undefined for a value that is not an ApiError', () => {
    expect(getApiErrorCode(new Error('boom'))).toBeUndefined();
  });
});

describe('getApiErrorDetails', () => {
  it('returns a route-specific details object', () => {
    const err = buildApiError(
      409,
      envelope({
        status: 409,
        error_code: 'PART_ALREADY_EXISTS',
        details: { existing_part_id: 'part-123' },
      })
    );
    expect(getApiErrorDetails(err)).toEqual({ existing_part_id: 'part-123' });
  });

  it('returns null for a 422 detail list, which is a different shape', () => {
    const err = buildApiError(
      422,
      envelope({
        status: 422,
        error_code: 'VALIDATION_ERROR',
        details: [{ field: 'name', message: 'required', type: 'missing' }],
      })
    );
    expect(getApiErrorDetails(err)).toBeNull();
  });

  it('returns null when the envelope carries no details', () => {
    expect(getApiErrorDetails(buildApiError(400, envelope()))).toBeNull();
  });

  it('returns null for a value that is not an ApiError', () => {
    expect(getApiErrorDetails({ response: { data: {} } })).toBeNull();
  });
});

describe('the ApiError contract these rest on', () => {
  it('carries the parsed envelope on .body', () => {
    const err = buildApiError(400, envelope());
    expect(err).toBeInstanceOf(ApiError);
    expect(err.body).toEqual(envelope());
  });
});
