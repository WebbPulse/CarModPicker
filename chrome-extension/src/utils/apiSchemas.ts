/**
 * Schemas for every API response body the background worker reads. A body is
 * untrusted until it parses here: a field the extension reads is declared with
 * the type `api-contract.json` gives it, a field the backend fills from a
 * default parses with that default, and undeclared fields are dropped.
 *
 * @packageDocumentation
 */

import { z } from 'zod';

import type { ApiResponse } from '../types';

/** The error a well formed request reports when its body fails its schema. */
export const UNEXPECTED_RESPONSE_ERROR =
  'The CarModPicker API sent a response the extension does not understand.';

/** A user account as `GET /users/me` returns it to its owner. */
export const userSchema = z.object({
  id: z.string(),
  username: z.string(),
  email: z.string(),
  image_urls: z.array(z.string()).nullish(),
  email_verified: z.boolean(),
  disabled: z.boolean(),
  is_superuser: z.boolean(),
  is_admin: z.boolean(),
  subscription_tier: z.string(),
  subscription_expires_at: z.string().nullish(),
  subscription_status: z.string(),
});

/** A part category as `GET /categories` lists it. */
export const categorySchema = z.object({
  id: z.string(),
  name: z.string(),
  display_name: z.string().nullish(),
  description: z.string().nullish(),
  icon: z.string().nullish(),
  is_active: z.boolean().default(true),
  sort_order: z.number().default(0),
  created_at: z.string(),
  updated_at: z.string(),
});

/** A car generation as the car generation routes return it. */
export const carSchema = z.object({
  id: z.string(),
  car_make_name: z.string(),
  car_model_name: z.string(),
  generation_name: z.string(),
  start_year: z.number(),
  end_year: z.number().nullish(),
});

/** A part manufacturer as the part manufacturer routes return it. */
export const partManufacturerSchema = z.object({
  id: z.string(),
  name: z.string(),
  description: z.string().nullish(),
  is_active: z.boolean().default(true),
  created_at: z.string(),
  updated_at: z.string(),
});

/** A retailer as the retailer routes return it. */
export const retailerSchema = z.object({
  id: z.string(),
  name: z.string(),
  domain: z.string().nullish(),
  base_url: z.string().nullish(),
  is_active: z.boolean().default(true),
  created_at: z.string(),
  updated_at: z.string(),
});

/** A catalog part as the part routes return it. */
export const partReadSchema = z.object({
  id: z.string(),
  name: z.string(),
  description: z.string().nullish(),
  image_urls: z.array(z.string()).nullish(),
  category_id: z.string(),
  user_id: z.string(),
  car_ids: z.array(z.string()).default([]),
  is_universal: z.boolean().default(false),
  part_manufacturer_id: z.string().nullish(),
  part_number: z.string().nullish(),
  edit_count: z.number(),
  created_at: z.string(),
  updated_at: z.string(),
});

/** A part listing as `POST /parts/{part_id}/listings` returns it. */
export const partListingSchema = z.object({
  id: z.string(),
  part_id: z.string(),
  retailer_id: z.string(),
  product_url: z.string().nullish(),
  last_known_price_cents: z.number().nullish(),
  created_at: z.string(),
  updated_at: z.string(),
});

/** The answer to `GET /parts/check-url`. */
export const productUrlCheckSchema = z.object({
  existing_part_id: z.string().nullable(),
});

/** The answer to `GET /images/by-source-url`. */
export const cachedImageSchema = z.object({
  file_key: z.string(),
});

/** The answer to `POST /images/fetch-from-url`. */
export const imageUploadResponseSchema = z.object({
  file_key: z.string(),
  presigned_url: z.string().optional(),
  message: z.string().optional(),
});

/** The part attributes `POST /crawled-pages/scrape` extracted from a page. */
export const scrapeResponseSchema = z.object({
  name: z.string().nullable().default(null),
  description: z.string().nullable().default(null),
  price: z.number().nullable().default(null),
  image_urls: z.array(z.string()).default([]),
  product_url: z.string(),
  part_manufacturer: z.string().nullable().default(null),
  part_number: z.string().nullable().default(null),
  adapter_used: z.string(),
  inferred_category: z.string().nullable().default(null),
  html_size_bytes: z.number().default(0),
  html_sha256: z.string().default(''),
});

/**
 * One page of a cursor paged list route.
 *
 * @param item - The schema of one listed item.
 * @returns The schema of a page of those items.
 */
export function cursorPageSchema<T>(item: z.ZodType<T>) {
  return z.object({
    items: z.array(item),
    next_cursor: z.string().nullish(),
    total: z.number().nullish(),
    total_is_lower_bound: z.boolean().default(false),
  });
}

/** A signed in user. */
export type User = z.infer<typeof userSchema>;
/** A part category. */
export type Category = z.infer<typeof categorySchema>;
/** A car generation. */
export type Car = z.infer<typeof carSchema>;
/** A part manufacturer. */
export type PartManufacturer = z.infer<typeof partManufacturerSchema>;
/** A retailer. */
export type Retailer = z.infer<typeof retailerSchema>;
/** A catalog part. */
export type PartRead = z.infer<typeof partReadSchema>;
/** A part listing. */
export type PartListing = z.infer<typeof partListingSchema>;
/** A stored image and a link to read it. */
export type ImageUploadResponse = z.infer<typeof imageUploadResponseSchema>;
/** What the server extracted from a scraped page. */
export type ScrapeResponse = z.infer<typeof scrapeResponseSchema>;

/**
 * Checks a successful response body against the schema its route promises.
 *
 * @param schema - The schema the body must satisfy.
 * @param body - The parsed JSON body, untrusted.
 * @returns The parsed body as data, or a failure naming an unexpected
 *   response when the body does not match.
 */
export function parseApiBody<T>(
  schema: z.ZodType<T>,
  body: unknown
): ApiResponse<T> {
  const parsed = schema.safeParse(body);
  if (parsed.success) return { success: true, data: parsed.data };
  console.warn(
    '[CarModPicker] API response failed validation:',
    parsed.error.issues.map((issue) => issue.path.join('.') || '(root)')
  );
  return { success: false, error: UNEXPECTED_RESPONSE_ERROR };
}
