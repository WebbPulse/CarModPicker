/**
 * Query keys and poll intervals for the shared `usePolledQuery` cache. One URL
 * has one key, so two components that read it share one entry and one poll.
 */

/** Poll interval for reference data that rarely changes: five minutes. */
export const REFERENCE_INTERVAL_MS = 300_000;

/** Poll interval for data other users change, such as votes: one minute. */
export const LIVE_INTERVAL_MS = 60_000;

/** The keys every polled read in the app uses. */
export const queryKeys = {
  /**
   * The global app settings.
   *
   * @returns The key.
   */
  appSettings: () => ['app-settings'] as const,
  /**
   * One car generation by id.
   *
   * @param carId - The car generation id.
   * @returns The key.
   */
  car: (carId: string) => ['cars', carId] as const,
  /**
   * The vote summary of one build list.
   *
   * @param buildListId - The build list id.
   * @returns The key.
   */
  buildListVotes: (buildListId: string) =>
    ['build-lists', buildListId, 'votes'] as const,
  /**
   * The build lists one user owns.
   *
   * @param userId - The owner's id.
   * @returns The key.
   */
  userBuildLists: (userId: string) => ['users', userId, 'build-lists'] as const,
  /**
   * The phases of one build list.
   *
   * @param buildListId - The build list id.
   * @returns The key.
   */
  buildListPhases: (buildListId: string) =>
    ['build-lists', buildListId, 'phases'] as const,
  /**
   * Price history summaries for a sorted set of parts over a window.
   *
   * @param sortedPartIds - The part ids, sorted and comma joined.
   * @param window - The summary window.
   * @returns The key.
   */
  partPriceSummaries: (sortedPartIds: string, window: string) =>
    ['parts', 'price-summaries', sortedPartIds, window] as const,
  /**
   * A batch of car generations read by id.
   *
   * @param sortedCarIds - The car ids, sorted.
   * @returns The key.
   */
  carsByIds: (sortedCarIds: readonly string[]) =>
    ['cars', 'by-ids', sortedCarIds.join(',')] as const,
  /**
   * The admin system statistics.
   *
   * @returns The key.
   */
  systemStatistics: () => ['admin', 'statistics'] as const,
};
