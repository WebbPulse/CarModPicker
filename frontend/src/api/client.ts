/**
 * Shared HTTP client for the CarModPicker API. Identity only since row 13, so
 * the access token comes from `AuthClient` and never from `localStorage`.
 */

import {
  ApiError,
  createApiClient,
  type ParsedRequestOptions,
  type QueryParams,
  type RequestOptions,
  type ResponseParser,
} from '@webbpulse/api-client';
import { getIdentityClient } from './identityClient';
import { appConfig } from '../config/app';

/**
 * Get the access token.
 *
 * The token lives in `AuthClient`'s closure rather than in `localStorage`.
 * Reading it through here keeps the one caller that needs the raw string,
 * `ExtensionAuth`, to a single call.
 *
 * @returns The in-memory access token, or null when signed out or when no
 *   identity client exists.
 */
export const getStoredToken = (): string | null =>
  getIdentityClient()?.getAccessToken() ?? null;

/**
 * Store the token. A no-op, kept callable so call sites need no branch; the
 * access token stays in memory and only `AuthClient` may set one.
 *
 * @param _token - The token a caller would store; ignored.
 */
export const setStoredToken = (_token: string): void => {};

/**
 * Forget the token. Also a no-op; only the server can revoke the refresh
 * cookie, so the caller wants `AuthClient.logout()`.
 */
export const removeStoredToken = (): void => {};

/**
 * The identity token provider. Passing `auth` turns on the shared client's
 * retry-once-on-401 pipeline, which `treatGatewayDenialAsUnauthorized` extends
 * to the API Gateway authorizer's bare 403 on a bearer request.
 */
const identityAuth = getIdentityClient();

const sharedClient = createApiClient({
  baseUrl: appConfig.apiBaseUrl,
  credentials: 'include',
  timeoutMs: 30000,
  shareReads: { freshMs: 2000 },
  treatGatewayDenialAsUnauthorized: true,
  ...(identityAuth !== null ? { auth: identityAuth } : {}),
});

/**
 * Response shape call sites destructure. Only `data` is exposed so callers do
 * not depend on the transport; status arrives on the thrown `ApiError`.
 */
export interface ApiClientResponse<T> {
  data: T;
}

/**
 * Tells whether a value is a non-null object whose fields can be enumerated.
 *
 * @param value - The value to check.
 * @returns True when `value` is a non-null object.
 */
const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null;

/** The axios-shaped request options this application's call sites pass. */
export interface ApiRequestConfig {
  params?: QueryParams | URLSearchParams | undefined;
  headers?: Record<string, string> | undefined;
  signal?: AbortSignal | undefined;
}

/**
 * Maps axios-style `params` onto the shared client's `query`, accepting a
 * `URLSearchParams` and repeating keys for array values as the backend needs.
 *
 * @param params - The axios-style params, as a record or `URLSearchParams`.
 * @returns The equivalent query record, or undefined when no params were given.
 */
const toQuery = (
  params: ApiRequestConfig['params']
): QueryParams | undefined => {
  if (params === undefined) return undefined;
  if (params instanceof URLSearchParams) {
    const query: Record<string, string | string[]> = {};
    for (const [key, value] of params.entries()) {
      const existing = query[key];
      if (existing === undefined) {
        query[key] = value;
      } else if (Array.isArray(existing)) {
        existing.push(value);
      } else {
        query[key] = [existing, value];
      }
    }
    return query;
  }
  return params;
};

/**
 * Translates an axios-style config into shared client `RequestOptions`. Drops
 * `multipart/form-data` so the browser sets its own boundary, and encodes a
 * form-urlencoded body into `URLSearchParams`.
 *
 * @param config - The axios-style request config, if any.
 * @param body - The request body to encode for the declared content type.
 * @returns The shared client's request options and the possibly re-encoded body.
 */
const toRequestOptions = (
  config: ApiRequestConfig | undefined,
  body?: unknown
): { options: RequestOptions; body: unknown } => {
  const options: RequestOptions = {};
  const query = toQuery(config?.params);
  if (query !== undefined) options.query = query;
  if (config?.signal !== undefined) options.signal = config.signal;

  let encodedBody = body;
  const headers: Record<string, string> = {};
  for (const [key, value] of Object.entries(config?.headers ?? {})) {
    const contentType =
      key.toLowerCase() === 'content-type' ? value.toLowerCase() : undefined;
    if (contentType?.includes('multipart/form-data') === true) {
      continue;
    }
    if (contentType?.includes('application/x-www-form-urlencoded') === true) {
      if (
        isRecord(encodedBody) &&
        !(encodedBody instanceof URLSearchParams) &&
        !(encodedBody instanceof FormData)
      ) {
        const search = new URLSearchParams();
        for (const [field, fieldValue] of Object.entries(encodedBody)) {
          if (
            typeof fieldValue === 'string' ||
            typeof fieldValue === 'number' ||
            typeof fieldValue === 'boolean'
          ) {
            search.append(field, String(fieldValue));
          }
        }
        encodedBody = search;
      }
      continue;
    }
    headers[key] = value;
  }
  if (Object.keys(headers).length > 0) options.headers = headers;

  return { options, body: encodedBody };
};

/** An axios-shaped request config whose `parse` types the response body. */
export interface ParsedRequestConfig<T> extends ApiRequestConfig {
  parse: ResponseParser<T>;
}

/**
 * Attaches the caller's parser to the translated options.
 *
 * @param options - The shared client options built from the config.
 * @param parse - The parser that types the response body.
 * @returns The options with `parse` attached.
 */
const withParser = <T>(
  options: RequestOptions,
  parse: ResponseParser<T>
): ParsedRequestOptions<T> => ({ ...options, parse });

/**
 * Sends a GET. With `parse` the body is validated and typed by it; without
 * one it is `unknown`.
 *
 * @param path - The API path, relative to the base URL.
 * @param config - Query, headers, signal and the response parser.
 * @returns The response's `data`.
 */
function get<T>(
  path: string,
  config: ParsedRequestConfig<T>
): Promise<ApiClientResponse<T>>;
function get(
  path: string,
  config?: ApiRequestConfig
): Promise<ApiClientResponse<unknown>>;
function get<T>(
  path: string,
  config?: ApiRequestConfig | ParsedRequestConfig<T>
): Promise<ApiClientResponse<unknown>> {
  const { options } = toRequestOptions(config);
  return config !== undefined && 'parse' in config
    ? sharedClient.get(path, withParser(options, config.parse))
    : sharedClient.get(path, options);
}

/**
 * Sends a POST. With `parse` the body is validated and typed by it; without
 * one it is `unknown`.
 *
 * @param path - The API path, relative to the base URL.
 * @param data - The request body.
 * @param config - Query, headers, signal and the response parser.
 * @returns The response's `data`.
 */
function post<T>(
  path: string,
  data: unknown,
  config: ParsedRequestConfig<T>
): Promise<ApiClientResponse<T>>;
function post(
  path: string,
  data?: unknown,
  config?: ApiRequestConfig
): Promise<ApiClientResponse<unknown>>;
function post<T>(
  path: string,
  data?: unknown,
  config?: ApiRequestConfig | ParsedRequestConfig<T>
): Promise<ApiClientResponse<unknown>> {
  const { options, body } = toRequestOptions(config, data);
  return config !== undefined && 'parse' in config
    ? sharedClient.post(path, body, withParser(options, config.parse))
    : sharedClient.post(path, body, options);
}

/**
 * Sends a PUT. With `parse` the body is validated and typed by it; without
 * one it is `unknown`.
 *
 * @param path - The API path, relative to the base URL.
 * @param data - The request body.
 * @param config - Query, headers, signal and the response parser.
 * @returns The response's `data`.
 */
function put<T>(
  path: string,
  data: unknown,
  config: ParsedRequestConfig<T>
): Promise<ApiClientResponse<T>>;
function put(
  path: string,
  data?: unknown,
  config?: ApiRequestConfig
): Promise<ApiClientResponse<unknown>>;
function put<T>(
  path: string,
  data?: unknown,
  config?: ApiRequestConfig | ParsedRequestConfig<T>
): Promise<ApiClientResponse<unknown>> {
  const { options, body } = toRequestOptions(config, data);
  return config !== undefined && 'parse' in config
    ? sharedClient.put(path, body, withParser(options, config.parse))
    : sharedClient.put(path, body, options);
}

/**
 * Sends a PATCH. With `parse` the body is validated and typed by it; without
 * one it is `unknown`.
 *
 * @param path - The API path, relative to the base URL.
 * @param data - The request body.
 * @param config - Query, headers, signal and the response parser.
 * @returns The response's `data`.
 */
function patch<T>(
  path: string,
  data: unknown,
  config: ParsedRequestConfig<T>
): Promise<ApiClientResponse<T>>;
function patch(
  path: string,
  data?: unknown,
  config?: ApiRequestConfig
): Promise<ApiClientResponse<unknown>>;
function patch<T>(
  path: string,
  data?: unknown,
  config?: ApiRequestConfig | ParsedRequestConfig<T>
): Promise<ApiClientResponse<unknown>> {
  const { options, body } = toRequestOptions(config, data);
  return config !== undefined && 'parse' in config
    ? sharedClient.patch(path, body, withParser(options, config.parse))
    : sharedClient.patch(path, body, options);
}

/**
 * Sends a DELETE. With `parse` the body is validated and typed by it; without
 * one it is `unknown`.
 *
 * @param path - The API path, relative to the base URL.
 * @param config - Query, headers, signal and the response parser.
 * @returns The response's `data`.
 */
function del<T>(
  path: string,
  config: ParsedRequestConfig<T>
): Promise<ApiClientResponse<T>>;
function del(
  path: string,
  config?: ApiRequestConfig
): Promise<ApiClientResponse<unknown>>;
function del<T>(
  path: string,
  config?: ApiRequestConfig | ParsedRequestConfig<T>
): Promise<ApiClientResponse<unknown>> {
  const { options } = toRequestOptions(config);
  return config !== undefined && 'parse' in config
    ? sharedClient.delete(path, withParser(options, config.parse))
    : sharedClient.delete(path, options);
}

/**
 * Application-facing client. Each method resolves to `{ data }`, typed by the
 * config's `parse` or `unknown` without one, and rejects with `ApiError` on a
 * non 2xx or `ApiResponseValidationError` when the parser rejects the body.
 */
export const apiClient = { get, post, put, patch, delete: del };

/**
 * True when the error came back from the API carrying an HTTP status.
 *
 * @param error - The thrown value to inspect.
 * @returns True when `error` is an `ApiError`.
 */
export const isApiErrorWithStatus = (error: unknown): error is ApiError =>
  error instanceof ApiError;

export default apiClient;
