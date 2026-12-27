import type React from 'react';
import { useLoadState, usePolledQuery } from '@webbpulse/api-client/react';
import { Skeleton, SkeletonRegion } from '@webbpulse/ui';
import { Link } from 'react-router-dom';
import { carGenerationsApi } from '../../api/car_generations';
import {
  LIVE_INTERVAL_MS,
  queryKeys,
  REFERENCE_INTERVAL_MS,
} from '../../api/queryKeys';
import { buildListVotesApi } from '../../api/votes';
import type {
  BuildListRead,
  BuildListReadWithVotes,
  CarGenerationRead,
  VoteSummary,
} from '../../types/Api';
import { carFullDisplayName, normalizeCarRead } from '../../utils/carUtils';
import ImageWithPlaceholder from '../images/ImageWithPlaceholder';
import { Card } from '../ui/card';
import VoteButtons from '../parts/VoteButtons';

interface BuildListItemProps {
  buildList: BuildListRead | BuildListReadWithVotes;
  showVoteButtons?: boolean;
  onVoteUpdate?: (
    buildListId: string,
    newVote: 'upvote' | 'downvote' | null
  ) => void;
}

/**
 * A build list as a compact row, with its net vote score.
 *
 * @returns The build list row.
 */
const BuildListItem: React.FC<BuildListItemProps> = ({
  buildList,
  showVoteButtons = false,
  onVoteUpdate,
}) => {
  const hasVoteData = 'upvotes' in buildList && 'downvotes' in buildList;
  const buildListWithVotes = hasVoteData ? buildList : null;

  const voteQuery = usePolledQuery(
    async () => (await buildListVotesApi.getVoteSummary(buildList.id)).data,
    {
      queryKey: queryKeys.buildListVotes(buildList.id),
      intervalMs: LIVE_INTERVAL_MS,
      enabled: !hasVoteData,
    }
  );
  const voteSummary: VoteSummary | null = hasVoteData ? null : voteQuery.data;

  const carId = buildList.car_id;
  const carQuery = usePolledQuery(
    async () => (await carGenerationsApi.getCar(carId ?? '')).data,
    {
      queryKey: queryKeys.car(carId ?? ''),
      intervalMs: REFERENCE_INTERVAL_MS,
      enabled: Boolean(carId),
    }
  );
  const carInfo: CarGenerationRead | null =
    carId && carQuery.data ? (normalizeCarRead(carQuery.data) ?? null) : null;
  const voteState = useLoadState(voteQuery);
  const voteStatus = hasVoteData ? 'ready' : voteState.status;

  const upvotes = voteSummary?.upvotes ?? buildListWithVotes?.upvotes ?? 0;
  const downvotes =
    voteSummary?.downvotes ?? buildListWithVotes?.downvotes ?? 0;
  const userVote =
    voteSummary?.user_vote ?? buildListWithVotes?.user_vote ?? null;

  const netVoteScore = upvotes - downvotes;

  return (
    <div className="flex flex-col h-full">
      <Link
        to={`/build-lists/${buildList.id}`}
        className="block hover:no-underline flex-grow"
      >
        <Card className="flex flex-col h-full hover:border-info border-2 border-transparent transition-colors">
          {buildList.image_urls?.[0] && (
            <ImageWithPlaceholder
              srcUrl={buildList.image_urls[0]}
              altText={buildList.name}
              imageClassName="w-full h-40 object-cover rounded-md"
              containerClassName="w-full h-40 mb-4"
              fallbackText="No image"
            />
          )}
          <div className="flex-grow flex flex-col">
            <div className="flex items-start justify-between mb-2">
              <h3 className="text-lg font-semibold text-info flex-grow">
                {buildList.name}
              </h3>
              {voteStatus === 'idle-pending' && (
                <div className="ml-2 w-10 flex-shrink-0" />
              )}
              {voteStatus === 'loading' && (
                <SkeletonRegion
                  label="Loading votes"
                  busy
                  className="ml-2 w-10 flex-shrink-0"
                >
                  <Skeleton />
                </SkeletonRegion>
              )}
              {voteStatus !== 'idle-pending' && voteStatus !== 'loading' && (
                <div className="flex items-center gap-1 ml-2 flex-shrink-0">
                  <svg
                    className={`w-4 h-4 ${
                      netVoteScore > 0
                        ? 'text-green-400'
                        : netVoteScore < 0
                          ? 'text-red-400'
                          : 'text-gray-400'
                    }`}
                    fill="currentColor"
                    viewBox="0 0 20 20"
                    xmlns="http://www.w3.org/2000/svg"
                  >
                    <path
                      fillRule="evenodd"
                      d="M3.293 9.707a1 1 0 010-1.414l6-6a1 1 0 011.414 0l6 6a1 1 0 01-1.414 1.414L11 5.414V17a1 1 0 11-2 0V5.414L4.707 9.707a1 1 0 01-1.414 0z"
                      clipRule="evenodd"
                    />
                  </svg>
                  <span
                    className={`text-sm font-semibold ${
                      netVoteScore > 0
                        ? 'text-green-400'
                        : netVoteScore < 0
                          ? 'text-red-400'
                          : 'text-gray-400'
                    }`}
                  >
                    {netVoteScore > 0 ? '+' : ''}
                    {netVoteScore}
                  </span>
                </div>
              )}
            </div>
            {buildList.description && (
              <p className="text-sm text-gray-400 mb-2 flex-grow">
                {buildList.description}
              </p>
            )}
            {carInfo && (
              <p className="text-xs text-gray-300 mb-2">
                {carFullDisplayName(carInfo)}
              </p>
            )}
          </div>
        </Card>
      </Link>
      {showVoteButtons &&
        (buildListWithVotes || voteSummary) &&
        onVoteUpdate && (
          <div className="mt-2 pt-2 border-t border-gray-700">
            <VoteButtons
              entityId={buildList.id}
              upvotes={upvotes}
              downvotes={downvotes}
              userVote={userVote}
              onVoteUpdate={onVoteUpdate}
              voteApi={{
                voteOnEntity: (id, data) =>
                  buildListVotesApi.voteOnBuildList(id, data),
                removeVote: (id) => buildListVotesApi.removeVote(id),
              }}
              size="sm"
            />
          </div>
        )}
    </div>
  );
};

export default BuildListItem;
