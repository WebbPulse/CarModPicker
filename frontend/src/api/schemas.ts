/**
 * Response schemas for the CarModPicker API. Each one is typed against the
 * matching interface in `../types/Api`, so the checker proves a parsed body has
 * that shape, and each passes through fields it does not name, so a body keeps
 * whatever extra data the server sends exactly as it did before validation.
 */

import { z } from 'zod';
import type {
  BugReportRead,
  BugReportWithDetails,
  BuildListLaborEstimateRead,
  BuildListPartRead,
  BuildListPartReadWithPart,
  BuildListPhaseRead,
  BuildListRead,
  BuildListReadWithVotes,
  BuildLogPostRead,
  BuildLogReadPaginated,
  CarGenerationRead,
  CategoryResponse,
  CursorPage,
  FlaggedEntitySummary,
  OAuthAccountRead,
  PaginatedResponse,
  PaginationInfo,
  PartListingReadWithRetailer,
  PartManufacturerResponse,
  PartPriceHistoryReadWithRetailer,
  PartRead,
  PartReadWithVotes,
  PriceHistoryBatchResponse,
  PriceHistorySinglePartResponse,
  PriceHistorySummary,
  PublicUserRead,
  ReportRead,
  ReportWithDetails,
  RetailerPriceBreakdown,
  RetailerRead,
  TOTPSetupResponse,
  UserRead,
  VoteMutationResult,
  VoteRead,
  VoteSummary,
} from '../types/Api';

/**
 * A field the server may leave out or send as null.
 *
 * @param schema - The schema for a present, non-null value.
 * @returns The schema accepting null, as an exactly optional key.
 */
const maybe = <T extends z.ZodType>(schema: T) =>
  schema.nullable().exactOptional();

const stringList = z.array(z.string());
const voteDirection = z.enum(['upvote', 'downvote']);

/** A body whose content the caller ignores, such as a delete's. */
export const AnyBodySchema: z.ZodType<unknown> = z.unknown();

/** A single message, the body of most acknowledgement routes. */
export const MessageSchema: z.ZodType<{ message: string }> = z.looseObject({
  message: z.string(),
});

/** A bare count, the body of the admin delete-all and count routes. */
export const CountSchema: z.ZodType<{ count: number }> = z.looseObject({
  count: z.number(),
});

/** A string-to-string map, the body of the admin utility routes. */
export const StringRecordSchema: z.ZodType<Record<string, string>> = z.record(
  z.string(),
  z.string()
);

/** A string-to-number map, such as a count per entity type. */
export const NumberRecordSchema: z.ZodType<Record<string, number>> = z.record(
  z.string(),
  z.number()
);

/** An object of any fields, for routes whose body is shown as is. */
export const UnknownRecordSchema: z.ZodType<Record<string, unknown>> = z.record(
  z.string(),
  z.unknown()
);

/** The body of a bulk delete that reports how many rows went. */
export const DeletedCountSchema: z.ZodType<{ deleted_count: number }> =
  z.looseObject({ deleted_count: z.number() });

/** The body of the delete-all-cars route, one count per table it clears. */
export const DeletedCarsSchema: z.ZodType<{
  deleted_count: number;
  deleted_car_models_count: number;
  deleted_makes_count: number;
}> = z.looseObject({
  deleted_count: z.number(),
  deleted_car_models_count: z.number(),
  deleted_makes_count: z.number(),
});

/** A manufacturer's part count. */
export const PartsCountSchema: z.ZodType<{ parts_count: number }> =
  z.looseObject({ parts_count: z.number() });

/** A bare total. */
export const TotalSchema: z.ZodType<{ total: number }> = z.looseObject({
  total: z.number(),
});

/** Whether a retailer URL already belongs to a part, and which. */
export const ProductUrlCheckSchema: z.ZodType<{
  existing_part_id: string | null;
}> = z.looseObject({ existing_part_id: z.string().nullable() });

/** The filter values that still match a parts query. */
export const PartFilterOptionsSchema: z.ZodType<{
  category_ids: string[];
  part_manufacturer_ids: string[];
  car_ids?: string[];
  make_names?: string[];
}> = z.looseObject({
  category_ids: stringList,
  part_manufacturer_ids: stringList,
  car_ids: stringList.exactOptional(),
  make_names: stringList.exactOptional(),
});

/** Bucket keys no entity references, with the totals they came from. */
export const OrphanedBucketObjectsSchema: z.ZodType<{
  orphaned_keys: string[];
  count: number;
  total_bucket: number;
  total_referenced: number;
}> = z.looseObject({
  orphaned_keys: stringList,
  count: z.number(),
  total_bucket: z.number(),
  total_referenced: z.number(),
});

/** The bucket keys a purge removed. */
export const PurgedBucketObjectsSchema: z.ZodType<{
  deleted: number;
  deleted_keys: string[];
}> = z.looseObject({ deleted: z.number(), deleted_keys: stringList });

export const OAuthAccountReadSchema: z.ZodType<OAuthAccountRead> =
  z.looseObject({
    id: z.string(),
    provider: z.string(),
    email: maybe(z.string()),
    created_at: z.string(),
  });

const publicUserFields = {
  id: z.string(),
  username: z.string(),
  disabled: z.boolean(),
  image_urls: maybe(stringList),
  is_superuser: z.boolean(),
  is_admin: z.boolean(),
  is_service_account: z.boolean(),
  subscription_tier: z.string(),
  subscription_status: z.string(),
  subscription_expires_at: maybe(z.string()),
  instagram_url: maybe(z.string()),
  facebook_url: maybe(z.string()),
  reddit_url: maybe(z.string()),
  youtube_url: maybe(z.string()),
  tiktok_url: maybe(z.string()),
};

export const PublicUserReadSchema: z.ZodType<PublicUserRead> =
  z.looseObject(publicUserFields);

export const UserReadSchema: z.ZodType<UserRead> = z.looseObject({
  ...publicUserFields,
  email: z.string(),
  email_verified: z.boolean(),
  totp_enabled: z.boolean(),
  session_expire_minutes: maybe(z.number()),
  oauth_accounts: z.array(OAuthAccountReadSchema).exactOptional(),
});

/** A user as either read: the full record for an admin, public otherwise. */
export const AnyUserReadSchema: z.ZodType<UserRead | PublicUserRead> = z.union([
  UserReadSchema,
  PublicUserReadSchema,
]);

export const CarGenerationReadSchema: z.ZodType<CarGenerationRead> =
  z.looseObject({
    id: z.string(),
    car_make_name: z.string(),
    car_model_name: z.string(),
    car_model_display_name: maybe(z.string()),
    generation_name: z.string(),
    display_name: maybe(z.string()),
    display_label: z.string(),
    car_model_display_label: z.string(),
    start_year: z.number(),
    end_year: maybe(z.number()),
    description: maybe(z.string()),
    image_urls: maybe(stringList),
  });

const buildListReadFields = {
  id: z.string(),
  name: z.string(),
  description: maybe(z.string()),
  car_id: maybe(z.string()),
  user_id: z.string(),
  image_urls: maybe(stringList),
  base_price_cents: z.number(),
  created_at: z.string(),
  updated_at: z.string(),
};

export const BuildListReadSchema: z.ZodType<BuildListRead> =
  z.looseObject(buildListReadFields);

export const BuildListReadWithVotesSchema: z.ZodType<BuildListReadWithVotes> =
  z.looseObject({
    ...buildListReadFields,
    upvotes: z.number(),
    downvotes: z.number(),
    total_votes: z.number(),
    user_vote: maybe(voteDirection),
    total_cost_cents: maybe(z.number()),
    total_parts_cost_cents: maybe(z.number()),
    total_labor_cost_cents: maybe(z.number()),
  });

export const BuildLogPostReadSchema: z.ZodType<BuildLogPostRead> =
  z.looseObject({
    id: z.string(),
    build_log_id: z.string(),
    user_id: z.string().nullable(),
    content: z.string(),
    created_at: z.string(),
    updated_at: z.string(),
    author_username: maybe(z.string()),
    author_image_url: maybe(z.string()),
  });

export const PaginationInfoSchema: z.ZodType<PaginationInfo> = z.looseObject({
  current_page: z.number(),
  total_pages: z.number(),
  total_items: z.number(),
  items_per_page: z.number(),
  has_next: z.boolean(),
  has_previous: z.boolean(),
});

export const BuildLogReadPaginatedSchema: z.ZodType<BuildLogReadPaginated> =
  z.looseObject({
    id: z.string(),
    build_list_id: z.string(),
    title: z.string(),
    created_at: z.string(),
    updated_at: z.string(),
    posts: z.array(BuildLogPostReadSchema),
    pagination: PaginationInfoSchema,
  });

const partReadFields = {
  id: z.string(),
  name: z.string(),
  description: maybe(z.string()),
  best_price_cents: maybe(z.number()),
  image_urls: maybe(stringList),
  category_id: z.string(),
  user_id: z.string(),
  car_ids: stringList,
  is_universal: z.boolean(),
  part_manufacturer_id: maybe(z.string()),
  part_manufacturer: maybe(z.string()),
  part_number: maybe(z.string()),
  canonical_part_id: maybe(z.string()),
  edit_count: z.number(),
  created_at: z.string(),
  updated_at: z.string(),
};

export const PartReadSchema: z.ZodType<PartRead> =
  z.looseObject(partReadFields);

export const PartReadWithVotesSchema: z.ZodType<PartReadWithVotes> =
  z.looseObject({
    ...partReadFields,
    upvotes: z.number(),
    downvotes: z.number(),
    total_votes: z.number(),
    user_vote: maybe(voteDirection),
  });

export const RetailerReadSchema: z.ZodType<RetailerRead> = z.looseObject({
  id: z.string(),
  name: z.string(),
  domain: maybe(z.string()),
  base_url: maybe(z.string()),
  is_active: z.boolean(),
  created_at: z.string(),
  updated_at: z.string(),
});

export const PartListingReadWithRetailerSchema: z.ZodType<PartListingReadWithRetailer> =
  z.looseObject({
    id: z.string(),
    part_id: z.string(),
    retailer_id: z.string(),
    product_url: maybe(z.string()),
    last_known_price_cents: maybe(z.number()),
    last_price_updated_at: maybe(z.string()),
    created_at: z.string(),
    updated_at: z.string(),
    retailer: RetailerReadSchema,
  });

export const PartPriceHistoryReadWithRetailerSchema: z.ZodType<PartPriceHistoryReadWithRetailer> =
  z.looseObject({
    id: z.string(),
    part_listing_id: z.string(),
    price_cents: z.number(),
    observed_at: z.string(),
    retailer_id: z.string(),
    retailer_name: z.string(),
  });

export const PriceHistorySummarySchema: z.ZodType<PriceHistorySummary> =
  z.looseObject({
    min_cents: z.number().nullable(),
    max_cents: z.number().nullable(),
    last_cents: z.number().nullable(),
    last_observed_at: z.string().nullable(),
    trend: z.enum(['up', 'down', 'flat']),
    observation_count: z.number(),
  });

export const RetailerPriceBreakdownSchema: z.ZodType<RetailerPriceBreakdown> =
  z.looseObject({
    retailer_id: z.string(),
    retailer_name: z.string(),
    min_cents: z.number().nullable(),
    max_cents: z.number().nullable(),
    last_cents: z.number().nullable(),
    last_observed_at: z.string().nullable(),
    observation_count: z.number(),
  });

export const PriceHistorySinglePartResponseSchema: z.ZodType<PriceHistorySinglePartResponse> =
  z.looseObject({
    summary: PriceHistorySummarySchema,
    retailers: z.array(RetailerPriceBreakdownSchema),
    history: z.array(PartPriceHistoryReadWithRetailerSchema),
    pre_window_anchors: z
      .array(PartPriceHistoryReadWithRetailerSchema)
      .exactOptional(),
    window: z.string(),
  });

export const PriceHistoryBatchResponseSchema: z.ZodType<PriceHistoryBatchResponse> =
  z.looseObject({
    summaries: z.record(z.string(), PriceHistorySummarySchema),
    window: z.string(),
    requested_count: z.number(),
    found_count: z.number(),
  });

export const CategoryResponseSchema: z.ZodType<CategoryResponse> =
  z.looseObject({
    id: z.string(),
    name: z.string(),
    display_name: z.string(),
    description: maybe(z.string()),
    icon: maybe(z.string()),
    is_active: z.boolean(),
    sort_order: z.number(),
    created_at: z.string(),
    updated_at: z.string(),
  });

export const PartManufacturerResponseSchema: z.ZodType<PartManufacturerResponse> =
  z.looseObject({
    id: z.string(),
    name: z.string(),
    description: maybe(z.string()),
    is_active: z.boolean(),
    created_at: z.string(),
    updated_at: z.string(),
  });

export const VoteReadSchema: z.ZodType<VoteRead> = z.looseObject({
  id: z.string(),
  user_id: z.string(),
  vote_type: z.string(),
  entity_type: z.string(),
  entity_id: z.string(),
  created_at: z.string(),
  updated_at: z.string(),
});

export const VoteMutationResultSchema: z.ZodType<VoteMutationResult> =
  z.looseObject({
    vote: VoteReadSchema.nullable(),
    upvotes: z.number(),
    downvotes: z.number(),
    total_votes: z.number(),
    vote_score: z.number(),
  });

export const VoteSummarySchema: z.ZodType<VoteSummary> = z.looseObject({
  entity_id: z.string(),
  entity_type: z.string(),
  upvotes: z.number(),
  downvotes: z.number(),
  total_votes: z.number(),
  vote_score: z.number(),
  user_vote: maybe(voteDirection),
});

export const FlaggedEntitySummarySchema: z.ZodType<FlaggedEntitySummary> =
  z.looseObject({
    entity_id: z.string(),
    entity_type: z.string(),
    entity_name: z.string(),
    entity_description: maybe(z.string()),
    upvotes: z.number(),
    downvotes: z.number(),
    total_votes: z.number(),
    vote_score: z.number(),
    downvote_ratio: z.number(),
    recent_downvotes: z.number(),
    has_reports: z.boolean(),
    created_at: z.string(),
    flagged_at: z.string(),
  });

const reportReadFields = {
  id: z.string(),
  user_id: z.string(),
  entity_type: z.string(),
  entity_id: z.string(),
  reason: z.string(),
  description: maybe(z.string()),
  status: z.enum(['pending', 'reviewed', 'resolved', 'dismissed']),
  admin_notes: maybe(z.string()),
  reviewed_by: maybe(z.string()),
  reviewed_at: maybe(z.string()),
  created_at: z.string(),
  updated_at: z.string(),
};

export const ReportReadSchema: z.ZodType<ReportRead> =
  z.looseObject(reportReadFields);

export const ReportWithDetailsSchema: z.ZodType<ReportWithDetails> =
  z.looseObject({
    ...reportReadFields,
    reporter_username: z.string(),
    entity_name: z.string(),
    entity_description: maybe(z.string()),
    reviewer_username: maybe(z.string()),
  });

const bugReportReadFields = {
  id: z.string(),
  user_id: maybe(z.string()),
  title: z.string(),
  description: z.string(),
  steps_to_reproduce: maybe(z.string()),
  expected_behavior: maybe(z.string()),
  actual_behavior: maybe(z.string()),
  browser_info: maybe(z.string()),
  device_info: maybe(z.string()),
  screenshot_url: maybe(z.string()),
  status: z.enum(['pending', 'in_progress', 'resolved', 'dismissed']),
  priority: z.enum(['low', 'medium', 'high', 'critical']),
  admin_notes: maybe(z.string()),
  assigned_to: maybe(z.string()),
  resolved_at: maybe(z.string()),
  created_at: z.string(),
  updated_at: z.string(),
};

export const BugReportReadSchema: z.ZodType<BugReportRead> =
  z.looseObject(bugReportReadFields);

export const BugReportWithDetailsSchema: z.ZodType<BugReportWithDetails> =
  z.looseObject({
    ...bugReportReadFields,
    reporter_username: maybe(z.string()),
    assignee_username: maybe(z.string()),
  });

export const BuildListPhaseReadSchema: z.ZodType<BuildListPhaseRead> =
  z.looseObject({
    id: z.string(),
    build_list_id: z.string(),
    name: z.string(),
    sort_order: z.number(),
  });

export const BuildListLaborEstimateReadSchema: z.ZodType<BuildListLaborEstimateRead> =
  z.looseObject({
    id: z.string(),
    build_list_id: z.string(),
    build_list_phase_id: maybe(z.string()),
    name: z.string(),
    description: maybe(z.string()),
    cost_cents: z.number(),
    sort_order: z.number(),
  });

const buildListPartReadFields = {
  id: z.string(),
  build_list_id: z.string(),
  part_id: z.string(),
  added_by: z.string(),
  quantity: z.number(),
  notes: maybe(z.string()),
  purchased: z.boolean(),
  added_at: z.string(),
  build_list_phase_id: maybe(z.string()),
};

export const BuildListPartReadSchema: z.ZodType<BuildListPartRead> =
  z.looseObject(buildListPartReadFields);

export const BuildListPartReadWithPartSchema: z.ZodType<BuildListPartReadWithPart> =
  z.looseObject({
    ...buildListPartReadFields,
    phase_name: maybe(z.string()),
    part: PartReadSchema,
  });

export const TOTPSetupResponseSchema: z.ZodType<TOTPSetupResponse> =
  z.looseObject({
    secret: z.string(),
    qr_code_data: z.string(),
    manual_entry_key: z.string(),
  });

/**
 * A cursor page of items, the shape of every `limit`/`cursor` list route.
 *
 * @param item - The schema for one item.
 * @returns The schema for a page of those items.
 */
export const cursorPageSchema = <T>(
  item: z.ZodType<T>
): z.ZodType<CursorPage<T>> =>
  z.looseObject({
    items: z.array(item),
    next_cursor: z.string().nullable(),
    total: z.number().nullable().default(null),
    total_is_lower_bound: z.boolean().default(false),
  });

/**
 * A numbered page of items, the shape of the admin moderation lists.
 *
 * @param item - The schema for one item.
 * @returns The schema for a page of those items.
 */
export const paginatedSchema = <T>(
  item: z.ZodType<T>
): z.ZodType<PaginatedResponse<T>> =>
  z.looseObject({
    data: z.array(item),
    pagination: PaginationInfoSchema,
  });
