/** Type definitions for the CarModPicker API. */

import type { User } from '../utils/apiSchemas';

export type {
  Car,
  Category,
  ImageUploadResponse,
  PartListing,
  PartManufacturer,
  PartRead,
  Retailer,
  ScrapeResponse,
  User,
} from '../utils/apiSchemas';

export interface PartCreate {
  name: string;
  description?: string | null;
  price?: number | null;
  image_urls?: string[] | null;
  product_url?: string | null;
  category_id: string;
  car_ids?: string[] | null;
  is_universal?: boolean;
  part_manufacturer_id: string;
  part_number?: string | null;
  retailer_id?: string | null;
  price_cents?: number | null;
}

export interface ScrapedProductData {
  name: string | null;
  description: string | null;
  price: number | null;
  image_urls: string[];
  product_url: string;
  part_manufacturer: string | null;
  part_number: string | null;
  inferred_category: string | null;
}

export interface LoginResponse {
  access_token: string;
  token_type: string;
  user: User;
  requires_2fa?: boolean;
}

export interface ApiResponse<T> {
  success: boolean;
  data?: T;
  error?: string;
  status?: number;
  errorData?: Record<string, unknown>;
  requires2FA?: boolean;
}

export interface PartListingCreate {
  part_id: string;
  retailer_id: string;
  product_url?: string | null;
  price_cents?: number | null;
}

/** A request from an extension page to the background service worker. */
export interface ExtensionMessage {
  action: string;
  partData?: PartCreate;
  imageUrl?: string;
  partId?: string;
  fileKeys?: string[];
  sourceUrls?: string[];
  limit?: number;
  searchTerm?: string;
  part_manufacturerName?: string;
  productUrl?: string;
  part_manufacturerId?: string;
  partNumber?: string;
  domain?: string;
  listingData?: PartListingCreate;
  url?: string;
  html?: string;
  code?: string;
  state?: string;
}

/** Sends one message to the background worker and resolves with its reply. */
export type SendMessage = <T>(
  message: ExtensionMessage
) => Promise<ApiResponse<T>>;
