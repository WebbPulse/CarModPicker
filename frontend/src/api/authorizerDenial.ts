/**
 * Reads an API Gateway authorizer denial as the lost session it is.
 *
 * The gateway's authorizer rejects a missing, invalid or expired token with a
 * 403 whose body is only `{"message": "Forbidden"}` (or `Unauthorized`, or the
 * REST API's "User is not authorized to access this resource"). That denial
 * means what a 401 means, but the shared client refreshes and replays on a 401
 * alone, so a tab that slept past its token's expiry would stay broken.
 *
 * The backend never answers in that shape: its error envelope always carries
 * `success`, `status` and `request_id`. So a 403 whose body is exactly the
 * gateway's, on a request that sent a bearer token, is handed on as a 401, and
 * every other answer, including an application 403, passes through untouched.
 */

/** The messages an API Gateway authorizer denial answers with. */
const GATEWAY_DENIAL_MESSAGES: ReadonlySet<string> = new Set([
  'Forbidden',
  'Unauthorized',
  'User is not authorized to access this resource',
  'User is not authorized to access this resource with an explicit deny',
]);

/**
 * Whether the request carried a bearer token the authorizer could reject.
 *
 * @param input - The fetch input, a URL string, `URL` or `Request`.
 * @param init - The fetch init, whose headers win over the `Request`'s.
 * @returns True when an `Authorization: Bearer` header was sent.
 */
const sentBearer = (input: RequestInfo | URL, init?: RequestInit): boolean => {
  const headers = new Headers(
    init?.headers ?? (input instanceof Request ? input.headers : undefined)
  );
  return /^bearer\s/i.test(headers.get('authorization') ?? '');
};

/**
 * Whether a response body is the gateway's authorizer denial and nothing else.
 *
 * @param text - The raw response body.
 * @returns True for a JSON object whose only key is a gateway denial `message`.
 */
export const isGatewayDenialBody = (text: string): boolean => {
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    return false;
  }
  if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) {
    return false;
  }
  if (Object.keys(parsed).length !== 1 || !('message' in parsed)) {
    return false;
  }
  const { message } = parsed;
  return typeof message === 'string' && GATEWAY_DENIAL_MESSAGES.has(message);
};

/**
 * Wraps a `fetch` so a gateway authorizer denial reaches the client as a 401,
 * which turns on the shared client's single refresh and replay.
 *
 * @param fetchImpl - The underlying fetch, resolved on every call.
 * @returns A fetch with the same signature.
 */
export const withAuthorizerDenialAsUnauthorized =
  (fetchImpl: () => typeof globalThis.fetch): typeof globalThis.fetch =>
  async (input, init) => {
    const response = await fetchImpl()(input, init);
    if (response.status !== 403 || !sentBearer(input, init)) {
      return response;
    }
    const text = await response.clone().text();
    if (!isGatewayDenialBody(text)) {
      return response;
    }
    return new Response(text, {
      status: 401,
      statusText: 'Unauthorized',
      headers: response.headers,
    });
  };
