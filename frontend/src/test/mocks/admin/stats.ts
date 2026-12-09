// Phase 8 D-06: admin stats fixture factories for Stats / Dashboard tab tests.
//
// Factory pattern per research §Pitfall 6 — every call returns a fresh object
// so parallel Vitest workers do not leak fixture state across files.
import type { AdminTableCountsResponse } from '../../../api/admin';

export const makeSystemStats = (
  overrides: Partial<AdminTableCountsResponse> = {}
): AdminTableCountsResponse => ({
  build_list_phases: 0,
  part_listings: 0,
  part_price_histories: 0,
  image_source_mappings: 0,
  build_logs: 0,
  part_cars: 0,
  oauth_accounts: 0,
  webauthn_credentials: 0,
  votes_by_entity_type: {},
  reports_by_entity_type: {},
  ...overrides,
});
