/**
 * Background service worker for API communication
 */

import type {
  ApiResponse,
  PartManufacturer,
  Car,
  Category,
  ExtensionMessage,
  PartCreate,
  PartRead,
  ImageUploadResponse,
  PartListingCreate,
  Retailer,
  User,
} from './types';
import { isRecord, readNumber, readString } from './utils/guards';
import {
  getCanonicalImageUrl,
  getHighResImageUrl,
} from './utils/imageUrlUtils';

const DEFAULT_API_URL = 'https://api.carmodpicker.com/api';

/** Old prod URLs to migrate to DEFAULT_API_URL when seen */
const LEGACY_PROD_API_URLS = [
  'https://carmodpicker.com/api',
  'https://api.carmodpicker.com',
];

/** Old localhost URLs to migrate: the extension talks to the backend on :8000
 * directly, because the :4000 frontend proxy sends no CORS headers for
 * chrome-extension:// origins. */
const LEGACY_LOCAL_API_URLS = [
  'http://localhost:4000/api',
  'http://127.0.0.1:4000/api',
];
const DEFAULT_LOCAL_API_URL = 'http://localhost:8000/api';

/**
 * Get API base URL from storage
 * @returns The configured API base URL, migrated off any legacy value.
 */
async function getApiUrl(): Promise<string> {
  const result = await chrome.storage.sync.get(['apiUrl']);
  const stored = result['apiUrl'];
  let apiUrl =
    typeof stored === 'string' && stored !== '' ? stored : DEFAULT_API_URL;
  if (LEGACY_PROD_API_URLS.includes(apiUrl)) {
    apiUrl = DEFAULT_API_URL;
    await chrome.storage.sync.set({ apiUrl });
  } else if (LEGACY_LOCAL_API_URLS.includes(apiUrl)) {
    apiUrl = DEFAULT_LOCAL_API_URL;
    await chrome.storage.sync.set({ apiUrl });
  }
  return apiUrl;
}

/**
 * Get the stored ingestion API key, or null when unset.
 *
 * Kept in `local` rather than `sync` because it is a shared secret that must
 * not replicate to every Chrome profile the user signs into.
 * @returns The ingestion API key, or null when none is stored.
 */
async function getApiKey(): Promise<string | null> {
  const result = await chrome.storage.local.get(['apiKey']);
  const apiKey = result['apiKey'];
  return typeof apiKey === 'string' && apiKey.length > 0 ? apiKey : null;
}

/**
 * Get stored authentication token
 * @returns The stored access token, or null when signed out.
 */
async function getToken(): Promise<string | null> {
  const result = await chrome.storage.local.get(['authToken']);
  const token = result['authToken'];
  return typeof token === 'string' && token !== '' ? token : null;
}

/**
 * Store authentication token
 * @param token
 */
async function setToken(token: string): Promise<void> {
  await chrome.storage.local.set({ authToken: token });
}

/**
 * Remove authentication token
 */
async function removeToken(): Promise<void> {
  await chrome.storage.local.remove(['authToken']);
}

/**
 * Make authenticated API request
 * @param endpoint
 * @param options
 * @returns The parsed response body on success, or the error the API reported.
 */
async function apiRequest<T>(
  endpoint: string,
  options: RequestInit = {}
): Promise<ApiResponse<T>> {
  const apiUrl = await getApiUrl();
  const token = await getToken();
  const apiKey = await getApiKey();

  const url = `${apiUrl}${endpoint}`;
  const headers = new Headers({ 'Content-Type': 'application/json' });
  new Headers(options.headers).forEach((value, name) => {
    headers.set(name, value);
  });

  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  if (apiKey) {
    headers.set('X-API-Key', apiKey);
  }

  try {
    const response = await fetch(url, { ...options, headers });

    const data: unknown = await response.json().catch(() => ({}));

    if (!response.ok) {
      const message = readString(data, 'message');
      const errorMessage =
        message !== undefined && message !== ''
          ? message
          : `HTTP ${response.status}: ${response.statusText}`;
      const details = isRecord(data) ? data['details'] : undefined;
      const errorData = isRecord(details) ? details : undefined;
      const failure: ApiResponse<T> = {
        success: false,
        error: errorMessage,
        status: response.status,
      };
      if (errorData) failure.errorData = errorData;
      return failure;
    }

    // eslint-disable-next-line @typescript-eslint/consistent-type-assertions -- the API's JSON body is trusted to match T until responses are schema-validated (CAR-102)
    return { success: true, data: data as T };
  } catch (error) {
    const errorMessage =
      error instanceof Error ? error.message : 'Request failed';
    return {
      success: false,
      error: errorMessage,
    };
  }
}

/**
 * Legacy delegated sign in: the web app posts a JWT back over
 * `chrome.runtime.sendMessage`, bound to a per-session state nonce.
 */
const AUTH_NONCE_STORAGE_KEY = 'pendingWebAuth';
const AUTH_NONCE_TTL_MS = 10 * 60 * 1000;
const ALLOWED_WEB_HOST_SUFFIXES: ReadonlyArray<string> = ['carmodpicker.com'];
const ALLOWED_EXACT_HOSTS: ReadonlyArray<string> = ['localhost', '127.0.0.1'];

/**
 * Whether a sender host may hand off an auth token to this extension.
 * @param hostname
 * @returns True when the host is a CarModPicker web host or a local one.
 */
function isAllowedWebHost(hostname: string): boolean {
  if (ALLOWED_EXACT_HOSTS.includes(hostname)) return true;
  return ALLOWED_WEB_HOST_SUFFIXES.some(
    (suffix) => hostname === suffix || hostname.endsWith('.' + suffix)
  );
}

type PendingWebAuth = {
  state: string;
  createdAt: number;
  tabId?: number;
};

/**
 * Read a stored pending sign in, rejecting anything not shaped like one.
 * @param value - The raw value from extension storage.
 * @returns The pending sign in, or null when the value is missing or malformed.
 */
function parsePendingAuth(value: unknown): PendingWebAuth | null {
  const state = readString(value, 'state');
  const createdAt = readNumber(value, 'createdAt');
  if (state === undefined || createdAt === undefined) return null;
  const tabId = readNumber(value, 'tabId');
  return tabId === undefined
    ? { state, createdAt }
    : { state, createdAt, tabId };
}

/**
 * A random 32 byte hex string used as a sign in state nonce.
 * @returns 64 lowercase hex characters.
 */
function generateNonce(): string {
  const bytes = new Uint8Array(32);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
}

/**
 * URL of the legacy `/extension-auth` sign in page for a given state nonce.
 * @param state
 * @returns The absolute URL of the legacy sign in page.
 */
async function getWebAuthUrl(state: string): Promise<string> {
  const origin = await getWebOrigin();
  return `${origin}/extension-auth?extensionId=${encodeURIComponent(
    chrome.runtime.id
  )}&state=${encodeURIComponent(state)}`;
}

/**
 * The in-flight legacy sign in, or null when none is pending or it expired.
 * @returns The pending legacy sign in, or null.
 */
async function getPendingWebAuth(): Promise<PendingWebAuth | null> {
  const result = await chrome.storage.local.get(AUTH_NONCE_STORAGE_KEY);
  const pending = parsePendingAuth(result[AUTH_NONCE_STORAGE_KEY]);
  if (!pending) return null;
  if (Date.now() - pending.createdAt > AUTH_NONCE_TTL_MS) {
    await chrome.storage.local.remove(AUTH_NONCE_STORAGE_KEY);
    return null;
  }
  return pending;
}

/** Forget any in-flight legacy sign in. */
async function clearPendingWebAuth(): Promise<void> {
  await chrome.storage.local.remove(AUTH_NONCE_STORAGE_KEY);
}

/**
 * Start a legacy sign in by opening the web app's auth page in a new tab.
 * @returns The URL opened, or the error that stopped the sign in.
 */
async function initiateWebAuth(): Promise<ApiResponse<{ authUrl: string }>> {
  const state = generateNonce();
  const pending: PendingWebAuth = { state, createdAt: Date.now() };
  await chrome.storage.local.set({ [AUTH_NONCE_STORAGE_KEY]: pending });

  let authUrl: string;
  try {
    authUrl = await getWebAuthUrl(state);
  } catch (e) {
    await clearPendingWebAuth();
    return {
      success: false,
      error: `Failed to build auth URL: ${e instanceof Error ? e.message : String(e)}`,
    };
  }

  try {
    const tab = await chrome.tabs.create({ url: authUrl, active: true });
    await chrome.storage.local.set({
      [AUTH_NONCE_STORAGE_KEY]: { ...pending, tabId: tab.id },
    });
    return { success: true, data: { authUrl } };
  } catch (e) {
    await clearPendingWebAuth();
    return {
      success: false,
      error: `Failed to open auth tab: ${e instanceof Error ? e.message : String(e)}`,
    };
  }
}

/**
 * Accept a token handed off by an allowed web page, if its state matches.
 * @param message
 * @param sender
 * @returns Whether the token was accepted, with the reason when it was not.
 */
async function handleExternalMessage(
  message: unknown,
  sender: chrome.runtime.MessageSender
): Promise<{ success: boolean; error?: string }> {
  const senderUrl = sender.url ? new URL(sender.url) : null;
  if (!senderUrl || !isAllowedWebHost(senderUrl.hostname)) {
    return { success: false, error: 'Unauthorized sender' };
  }

  if (readString(message, 'type') !== 'carmodpicker-auth-handoff') {
    return { success: false, error: 'Unknown message type' };
  }
  const token = readString(message, 'token');
  const state = readString(message, 'state');
  if (!token || !state) {
    return { success: false, error: 'Missing token or state' };
  }

  const pending = await getPendingWebAuth();
  if (!pending) {
    return { success: false, error: 'No pending auth session' };
  }
  if (state !== pending.state) {
    return { success: false, error: 'State mismatch' };
  }

  await setToken(token);
  const tabId = pending.tabId;
  await clearPendingWebAuth();
  if (typeof tabId === 'number') {
    await chrome.tabs.remove(tabId).catch(() => undefined);
  }
  return { success: true };
}

chrome.runtime.onMessageExternal.addListener(
  (message, sender, sendResponse) => {
    void handleExternalMessage(message, sender).then(sendResponse);
    return true;
  }
);

/**
 * Identity sign in: the web app redirects to a page inside this extension with
 * a short lived code in the URL fragment, and only this worker spends that code
 * for an access token. The handoff page accepts `chrome-extension:` redirect
 * targets only, which is why a bundled callback page stands in for
 * `chrome.identity.launchWebAuthFlow`.
 */

/** Where the web app sends the user back to. Must be a `chrome-extension:` URL. */
const IDENTITY_CALLBACK_PAGE = 'auth-callback.html';

/** The handoff page's route in the web app. */
const IDENTITY_HANDOFF_PATH = '/auth/extension-handoff';

/** Pending identity sign in, kept apart from the legacy nonce so neither mode
 * can consume the other's state. */
const IDENTITY_NONCE_STORAGE_KEY = 'pendingIdentityAuth';

type PendingIdentityAuth = {
  state: string;
  createdAt: number;
  tabId?: number;
};

/**
 * Which sign in the popup offers. A runtime setting rather than a build flag,
 * because the extension ships one artifact to the store. Defaults to identity
 * since row 13; only the exact string `legacy` selects the legacy flow.
 */
type AuthMode = 'legacy' | 'identity';

const AUTH_MODE_STORAGE_KEY = 'authMode';
const DEFAULT_AUTH_MODE: AuthMode = 'identity';

/**
 * The configured sign in mode, defaulting to identity on any other value.
 * @returns The sign in mode the popup should offer.
 */
async function getAuthMode(): Promise<AuthMode> {
  const result = await chrome.storage.sync.get([AUTH_MODE_STORAGE_KEY]);
  return result[AUTH_MODE_STORAGE_KEY] === 'legacy'
    ? 'legacy'
    : DEFAULT_AUTH_MODE;
}

/**
 * Derive the web app's origin from the configured API URL, so both sign in
 * modes agree on where the sign in pages live.
 * @returns The web app origin, such as `https://carmodpicker.com`.
 */
async function getWebOrigin(): Promise<string> {
  const apiUrl = await getApiUrl();
  const u = new URL(apiUrl);
  let host = u.host;
  if (host.startsWith('api.')) {
    host = host.slice(4);
  } else if (host === 'localhost:8000' || host === '127.0.0.1:8000') {
    host = host.replace(':8000', ':4000');
  }
  return `${u.protocol}//${host}`;
}

/**
 * URL of the identity handoff page for a given state nonce.
 * @param state
 * @returns The absolute URL of the identity handoff page.
 */
async function getIdentityAuthUrl(state: string): Promise<string> {
  const origin = await getWebOrigin();
  const redirectUri = chrome.runtime.getURL(IDENTITY_CALLBACK_PAGE);
  const params = new URLSearchParams({
    redirect_uri: redirectUri,
    state,
  });
  return `${origin}${IDENTITY_HANDOFF_PATH}?${params.toString()}`;
}

/**
 * The in-flight identity sign in, or null when none is pending or it expired.
 * @returns The pending identity sign in, or null.
 */
async function getPendingIdentityAuth(): Promise<PendingIdentityAuth | null> {
  const result = await chrome.storage.local.get(IDENTITY_NONCE_STORAGE_KEY);
  const pending = parsePendingAuth(result[IDENTITY_NONCE_STORAGE_KEY]);
  if (!pending) return null;
  if (Date.now() - pending.createdAt > AUTH_NONCE_TTL_MS) {
    await chrome.storage.local.remove(IDENTITY_NONCE_STORAGE_KEY);
    return null;
  }
  return pending;
}

/** Forget any in-flight identity sign in. */
async function clearPendingIdentityAuth(): Promise<void> {
  await chrome.storage.local.remove(IDENTITY_NONCE_STORAGE_KEY);
}

/**
 * Start an identity sign in by opening the handoff page in a new tab.
 * @returns The URL opened, or the error that stopped the sign in.
 */
async function initiateIdentityAuth(): Promise<
  ApiResponse<{ authUrl: string }>
> {
  const state = generateNonce();
  const pending: PendingIdentityAuth = { state, createdAt: Date.now() };
  await chrome.storage.local.set({ [IDENTITY_NONCE_STORAGE_KEY]: pending });

  let authUrl: string;
  try {
    authUrl = await getIdentityAuthUrl(state);
  } catch (e) {
    await clearPendingIdentityAuth();
    return {
      success: false,
      error: `Failed to build auth URL: ${e instanceof Error ? e.message : String(e)}`,
    };
  }

  try {
    const tab = await chrome.tabs.create({ url: authUrl, active: true });
    await chrome.storage.local.set({
      [IDENTITY_NONCE_STORAGE_KEY]: { ...pending, tabId: tab.id },
    });
    return { success: true, data: { authUrl } };
  } catch (e) {
    await clearPendingIdentityAuth();
    return {
      success: false,
      error: `Failed to open auth tab: ${e instanceof Error ? e.message : String(e)}`,
    };
  }
}

/**
 * Spend a handoff code for an access token and store it.
 *
 * Bypasses `apiRequest` so the call carries no Authorization header: the code
 * alone authorizes it, which is what lets a signed out extension sign in. No
 * refresh token comes back, so an expired token means signing in again.
 * @param code
 * @returns The token lifetime in seconds, or the error that stopped the exchange.
 */
async function exchangeHandoffCode(
  code: string
): Promise<ApiResponse<{ expiresIn: number }>> {
  const apiUrl = await getApiUrl();
  try {
    const response = await fetch(`${apiUrl}/auth/extension/token`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ code }),
    });
    if (!response.ok) {
      return {
        success: false,
        error: `Sign in could not be completed (${response.status})`,
      };
    }
    const body: unknown = await response.json();
    const accessToken = readString(body, 'access_token');
    if (typeof accessToken !== 'string' || accessToken.length === 0) {
      return { success: false, error: 'Sign in returned no token' };
    }
    await setToken(accessToken);
    const expiresIn = readNumber(body, 'expires_in') ?? 0;
    return { success: true, data: { expiresIn } };
  } catch (e) {
    return {
      success: false,
      error: `Sign in could not be completed: ${e instanceof Error ? e.message : String(e)}`,
    };
  }
}

/**
 * Finish an identity sign in from the code and state the callback page read out
 * of the URL fragment.
 * @param code
 * @param state
 * @returns The token lifetime in seconds, or the error that stopped the sign in.
 */
async function completeIdentityAuth(
  code: string,
  state: string
): Promise<ApiResponse<{ expiresIn: number }>> {
  const pending = await getPendingIdentityAuth();
  if (!pending) {
    return { success: false, error: 'No pending sign in' };
  }
  if (state !== pending.state) {
    return { success: false, error: 'State mismatch' };
  }

  const result = await exchangeHandoffCode(code);
  const tabId = pending.tabId;
  await clearPendingIdentityAuth();
  if (typeof tabId === 'number') {
    await chrome.tabs.remove(tabId).catch(() => undefined);
  }
  return result;
}

/**
 * Get the signed in user.
 * @returns The signed in user.
 */
async function getCurrentUser(): Promise<ApiResponse<User>> {
  return apiRequest<User>('/users/me', { method: 'GET' });
}

/**
 * List part categories.
 * @returns Every part category.
 */
async function getCategories(): Promise<ApiResponse<Category[]>> {
  return apiRequest<Category[]>('/categories', { method: 'GET' });
}

/** One page of a cursor paged list route. */
interface CursorPage<T> {
  items: T[];
  next_cursor: string | null;
  has_next: boolean;
}

/**
 * Unwrap the items of a cursor paged response.
 * @param endpoint
 * @returns The items of the first page.
 */
async function cursorPageItems<T>(endpoint: string): Promise<ApiResponse<T[]>> {
  const { data, ...rest } = await apiRequest<CursorPage<T>>(endpoint, {
    method: 'GET',
  });
  return data ? { ...rest, data: data.items } : rest;
}

/**
 * List car generations.
 * @param limit
 * @returns Up to `limit` car generations.
 */
async function getCars(limit: number = 1000): Promise<ApiResponse<Car[]>> {
  return cursorPageItems<Car>(`/car-generations?limit=${limit}`);
}

/**
 * Search car generations by name.
 * @param searchTerm
 * @param limit
 * @returns The matching car generations.
 */
async function searchCars(
  searchTerm: string,
  limit: number = 100
): Promise<ApiResponse<Car[]>> {
  return cursorPageItems<Car>(
    `/car-generations/search?q=${encodeURIComponent(searchTerm)}&limit=${limit}`
  );
}

/**
 * List part manufacturers, active ones only by default.
 * @param activeOnly
 * @returns The part manufacturers.
 */
async function getPartManufacturers(
  activeOnly: boolean = true
): Promise<ApiResponse<PartManufacturer[]>> {
  return apiRequest<PartManufacturer[]>(
    `/part-manufacturers/?active_only=${activeOnly}`,
    {
      method: 'GET',
    }
  );
}

/**
 * Search part manufacturers by name.
 * @param searchTerm
 * @param limit
 * @returns The matching part manufacturers.
 */
async function searchPartManufacturers(
  searchTerm: string,
  limit: number = 100
): Promise<ApiResponse<PartManufacturer[]>> {
  return cursorPageItems<PartManufacturer>(
    `/part-manufacturers/search?q=${encodeURIComponent(searchTerm)}&limit=${limit}`
  );
}

/**
 * Create a part manufacturer, returning the existing one on a name match.
 * @param name
 * @returns The created or existing part manufacturer.
 */
async function createPartManufacturer(
  name: string
): Promise<ApiResponse<PartManufacturer>> {
  return apiRequest<PartManufacturer>('/part-manufacturers/', {
    method: 'POST',
    body: JSON.stringify({ name: name.trim(), is_active: true }),
  });
}

/**
 * List retailers, active ones only by default.
 * @param activeOnly
 * @returns The retailers.
 */
async function getRetailers(
  activeOnly: boolean = true
): Promise<ApiResponse<Retailer[]>> {
  return apiRequest<Retailer[]>(`/retailers/?active_only=${activeOnly}`, {
    method: 'GET',
  });
}

/**
 * Look up a retailer by domain, creating it when the catalog has none.
 * @param domain
 * @param name
 * @param baseUrl
 * @returns The retailer for the domain.
 */
async function getOrCreateRetailerByDomain(
  domain: string,
  name?: string,
  baseUrl?: string
): Promise<ApiResponse<Retailer>> {
  const body: { domain: string; name?: string; base_url?: string } = {
    domain: domain.trim().toLowerCase(),
  };
  if (name?.trim()) body.name = name.trim();
  if (baseUrl?.trim()) body.base_url = baseUrl.trim();
  return apiRequest<Retailer>('/retailers/get-or-create', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

/**
 * Check whether a product URL is already in the catalog.
 * @param productUrl
 * @returns The id of the part already listing the URL, or null.
 */
async function checkProductUrl(
  productUrl: string
): Promise<ApiResponse<{ existing_part_id: string | null }>> {
  return apiRequest<{ existing_part_id: string | null }>(
    `/parts/check-url?product_url=${encodeURIComponent(productUrl)}`,
    { method: 'GET' }
  );
}

/**
 * Get one part by id, with its listings.
 * @param partId
 * @returns The part with its listings.
 */
async function getPart(partId: string): Promise<ApiResponse<PartRead>> {
  return apiRequest<PartRead>(`/parts/${partId}`, {
    method: 'GET',
  });
}

/**
 * Find a part by manufacturer and part number, failing when there is no match.
 * Lets the scraper tell an update from a create.
 * @param part_manufacturerId
 * @param partNumber
 * @returns The matching part, or an error when none matches.
 */
async function findExistingPartByPartManufacturerAndPartNumber(
  part_manufacturerId: string,
  partNumber: string
): Promise<ApiResponse<PartRead>> {
  const trimmed = partNumber?.trim();
  if (!trimmed) {
    return { success: false, error: 'Part number required' };
  }
  const url = `/parts/find-by-part-manufacturer-and-part-number?part_manufacturer_id=${encodeURIComponent(
    part_manufacturerId
  )}&part_number=${encodeURIComponent(trimmed)}`;
  return apiRequest<PartRead>(url, { method: 'GET' });
}

/**
 * Append image file keys to a part's gallery.
 * @param partId
 * @param fileKeys
 * @returns The updated part.
 */
async function appendImagesToPart(
  partId: string,
  fileKeys: string[]
): Promise<ApiResponse<PartRead>> {
  return apiRequest<PartRead>(`/parts/${partId}/append-images`, {
    method: 'POST',
    body: JSON.stringify({ file_keys: fileKeys }),
  });
}

/** Max images per part. Must match the backend's MAX_IMAGES_PER_GLOBAL_PART. */
const MAX_IMAGES_PER_GLOBAL_PART = 12;

/**
 * Report which source URLs are not yet cached, one high-res URL per canonical
 * image and at most MAX_IMAGES_PER_GLOBAL_PART of them.
 * @param sourceUrls
 * @returns The high-res URLs that still need uploading.
 */
async function checkUncachedImageUrls(
  sourceUrls: string[]
): Promise<ApiResponse<{ uncachedUrls: string[] }>> {
  const urls = sourceUrls.slice(0, MAX_IMAGES_PER_GLOBAL_PART);
  const byCanonical = new Map<string, string>();
  const getWidth = (u: string) => {
    try {
      return parseInt(new URL(u).searchParams.get('width') || '0', 10) || 0;
    } catch {
      return 0;
    }
  };
  for (const url of urls) {
    const c = getCanonicalImageUrl(url);
    if (!c) continue;
    const existing = byCanonical.get(c);
    if (!existing || getWidth(url) > getWidth(existing)) {
      byCanonical.set(c, url);
    }
  }
  const uncached: string[] = [];
  await Promise.all(
    Array.from(byCanonical.values()).map(async (url) => {
      const res = await getImageBySourceUrl(url);
      if (!res.success || !res.data?.fileKey) {
        uncached.push(getHighResImageUrl(url));
      }
    })
  );
  return { success: true, data: { uncachedUrls: uncached } };
}

/**
 * Add a part listing, which also records a price history entry.
 * @param data
 * @returns The API response for the created listing.
 */
async function addPartListing(
  data: PartListingCreate
): Promise<ApiResponse<unknown>> {
  return apiRequest(`/parts/${data.part_id}/listings`, {
    method: 'POST',
    body: JSON.stringify(data),
  });
}

/**
 * Create a part.
 * @param partData
 * @returns The API response for the created part.
 */
async function createPart(partData: PartCreate): Promise<ApiResponse<unknown>> {
  return apiRequest('/parts/', {
    method: 'POST',
    body: JSON.stringify(partData),
  });
}

/**
 * Look up a cached image by its source URL.
 * @param sourceUrl
 * @returns The cached file key, or an error when the image is not cached.
 */
async function getImageBySourceUrl(
  sourceUrl: string
): Promise<ApiResponse<{ fileKey: string }>> {
  const res = await apiRequest<{ file_key: string }>(
    `/images/by-source-url?source_url=${encodeURIComponent(sourceUrl)}`,
    { method: 'GET' }
  );
  if (res.success && res.data) {
    return { success: true, data: { fileKey: res.data.file_key } };
  }
  return { success: false, error: res.error ?? 'Image not in cache' };
}

/**
 * Return the file key for an image URL, having the server fetch it when it is
 * not already cached. Passing a part id lets the backend reject an upload onto
 * a full gallery.
 *
 * The bytes are deliberately not read here: in an MV3 service worker a fetch to
 * a retailer image CDN is an ordinary cross origin request, and many of those
 * CDNs send no `Access-Control-Allow-Origin`, so the read fails. The hosts are
 * whatever page the user scraped, so `host_permissions` cannot cover them.
 * @param imageUrl
 * @param entityId
 * @returns The file key of the cached or newly fetched image.
 */
async function uploadImage(
  imageUrl: string,
  entityId?: string
): Promise<ApiResponse<{ fileKey: string }>> {
  const cached = await getImageBySourceUrl(imageUrl);
  if (cached.success && cached.data?.fileKey) {
    return { success: true, data: { fileKey: cached.data.fileKey } };
  }

  const res = await apiRequest<ImageUploadResponse>('/images/fetch-from-url', {
    method: 'POST',
    body: JSON.stringify({
      source_url: getCanonicalImageUrl(imageUrl),
      entity_type: 'part',
      ...(entityId != null ? { entity_id: entityId } : {}),
    }),
  });

  if (res.success && res.data) {
    return { success: true, data: { fileKey: res.data.file_key } };
  }
  return { success: false, error: res.error ?? 'Image upload failed' };
}

/**
 * Send page HTML to the server for archival and parsing, returning the part
 * attributes it extracted for the user to review.
 * @param url
 * @param html
 * @returns The part attributes the server extracted from the page.
 */
async function scrapeAndParsePage(
  url: string,
  html: string
): Promise<
  ApiResponse<{
    name: string | null;
    description: string | null;
    price: number | null;
    image_urls: string[];
    product_url: string;
    part_manufacturer: string | null;
    part_number: string | null;
    adapter_used: string;
    inferred_category: string | null;
    archived: boolean;
    html_size_bytes: number;
    html_sha256: string;
    archive_skipped_duplicate: boolean;
  }>
> {
  const res = await apiRequest<{
    name: string | null;
    description: string | null;
    price: number | null;
    image_urls: string[];
    product_url: string;
    part_manufacturer: string | null;
    part_number: string | null;
    adapter_used: string;
    inferred_category: string | null;
    archived: boolean;
    html_size_bytes: number;
    html_sha256: string;
    archive_skipped_duplicate: boolean;
  }>('/crawled-pages/scrape', {
    method: 'POST',
    body: JSON.stringify({ url, html }),
  });
  if (res.success && res.data && res.data.html_size_bytes > 6 * 1024 * 1024) {
    console.warn(
      '[CarModPicker] Large page HTML submitted:',
      res.data.html_size_bytes,
      'bytes'
    );
  }
  return res;
}

chrome.runtime.onMessage.addListener(
  (
    request: ExtensionMessage,
    _sender,
    sendResponse: (response: unknown) => void
  ) => {
    if (request.action === 'initiateWebAuth') {
      void getAuthMode()
        .then((mode) =>
          mode === 'identity' ? initiateIdentityAuth() : initiateWebAuth()
        )
        .then(sendResponse);
      return true;
    }

    if (request.action === 'getPendingWebAuth') {
      void Promise.all([getPendingWebAuth(), getPendingIdentityAuth()]).then(
        ([legacy, identity]) => {
          sendResponse({
            success: true,
            data: { pending: !!legacy || !!identity },
          });
        }
      );
      return true;
    }

    if (request.action === 'cancelWebAuth') {
      void Promise.all([
        clearPendingWebAuth(),
        clearPendingIdentityAuth(),
      ]).then(() => sendResponse({ success: true }));
      return true;
    }

    if (request.action === 'completeIdentityAuth') {
      const code = typeof request.code === 'string' ? request.code : '';
      const state = typeof request.state === 'string' ? request.state : '';
      if (code === '') {
        sendResponse({ success: false, error: 'Sign in returned no code' });
        return true;
      }
      void completeIdentityAuth(code, state).then(sendResponse);
      return true;
    }

    if (request.action === 'getAuthMode') {
      void getAuthMode().then((mode) => {
        sendResponse({ success: true, data: { mode } });
      });
      return true;
    }

    if (request.action === 'logout') {
      void removeToken().then(() => {
        sendResponse({ success: true });
      });
      return true;
    }

    if (request.action === 'getCurrentUser') {
      void getCurrentUser().then(sendResponse);
      return true;
    }

    if (request.action === 'getCategories') {
      void getCategories().then(sendResponse);
      return true;
    }

    if (request.action === 'getCars') {
      const limit = request.limit || 1000;
      void getCars(limit).then(sendResponse);
      return true;
    }

    if (request.action === 'searchCars') {
      if (request.searchTerm) {
        void searchCars(request.searchTerm).then(sendResponse);
        return true;
      }
    }

    if (request.action === 'getPartManufacturers') {
      void getPartManufacturers().then(sendResponse);
      return true;
    }

    if (request.action === 'searchPartManufacturers') {
      if (request.searchTerm) {
        void searchPartManufacturers(request.searchTerm).then(sendResponse);
        return true;
      }
    }

    if (request.action === 'createPartManufacturer') {
      if (request.part_manufacturerName) {
        void createPartManufacturer(request.part_manufacturerName).then(
          sendResponse
        );
        return true;
      }
    }

    if (request.action === 'getRetailers') {
      void getRetailers().then(sendResponse);
      return true;
    }

    if (request.action === 'getOrCreateRetailerByDomain') {
      if (request.domain) {
        void getOrCreateRetailerByDomain(request.domain).then(sendResponse);
        return true;
      }
    }

    if (request.action === 'checkProductUrl') {
      if (request.productUrl) {
        void checkProductUrl(request.productUrl).then(sendResponse);
        return true;
      }
    }

    if (request.action === 'getPart') {
      if (request.partId != null) {
        void getPart(request.partId).then(sendResponse);
        return true;
      }
    }

    if (request.action === 'findExistingPartByPartManufacturerAndPartNumber') {
      if (
        request.part_manufacturerId != null &&
        request.partNumber != null &&
        String(request.partNumber).trim()
      ) {
        void findExistingPartByPartManufacturerAndPartNumber(
          request.part_manufacturerId,
          String(request.partNumber)
        ).then(sendResponse);
        return true;
      }
    }

    if (request.action === 'addPartListing') {
      if (request.listingData) {
        void addPartListing(request.listingData).then(sendResponse);
        return true;
      }
    }

    if (request.action === 'createPart') {
      if (request.partData) {
        void createPart(request.partData).then(sendResponse);
        return true;
      }
    }

    if (request.action === 'uploadImage') {
      if (request.imageUrl) {
        void uploadImage(request.imageUrl, request.partId).then(sendResponse);
        return true;
      }
    }

    if (request.action === 'appendImagesToPart') {
      if (request.partId != null && request.fileKeys) {
        void appendImagesToPart(request.partId, request.fileKeys).then(
          sendResponse
        );
        return true;
      }
    }

    if (request.action === 'checkUncachedImageUrls') {
      if (request.sourceUrls) {
        void checkUncachedImageUrls(request.sourceUrls).then(sendResponse);
        return true;
      }
    }

    if (request.action === 'scrapeAndParse') {
      if (request.url && request.html != null) {
        void scrapeAndParsePage(request.url, request.html).then(sendResponse);
        return true;
      }
      sendResponse({ success: false, error: 'url and html required' });
      return false;
    }

    return false;
  }
);
