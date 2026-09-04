import React, { useCallback, useEffect, useRef, useState } from 'react';
import useApiRequest from '../../hooks/UseApiRequest';
import { carGenerationsApi } from '../../services/Api';
import type { CarGenerationRead, CursorPage } from '../../types/Api';
import { normalizeCarReadList } from '../../utils/carUtils';
import AddItemTile from '../buildLists/AddItemTile';
import { ErrorAlert } from '../ui/alert';
import { Button } from '../ui/button';
import Spinner from '../ui/spinner';
import SectionHeader from '../layout/SectionHeader';
import CarListItem from './CarListItem';

interface CarListProps {
  searchQuery?: string;
  make?: string;
  year?: number;
  generationId?: string;
  refreshKey?: number;
  title?: string;
  emptyMessage?: string;
  onAddCarClick?: () => void;
  showAddCarTile?: boolean;
  limit?: number;
}

const CarList: React.FC<CarListProps> = ({
  searchQuery,
  make,
  year,
  generationId,
  refreshKey,
  title = 'Cars',
  emptyMessage = 'No cars found.',
  onAddCarClick,
  showAddCarTile = false,
  limit = 100,
}) => {
  const [internalCars, setInternalCars] = useState<CarGenerationRead[] | null>(
    null
  );
  const [nextCursor, setNextCursor] = useState<string | null>(null);

  const fetchCarsRequestFn = useCallback(
    async (cursor?: string | null) => {
      const params = cursor ? { limit, cursor } : { limit };
      let response: Awaited<ReturnType<typeof carGenerationsApi.listCars>>;
      if (searchQuery) {
        response = await carGenerationsApi.searchCars(searchQuery, params);
      } else if (generationId) {
        const single = await carGenerationsApi.getCar(generationId);
        return {
          ...single,
          data: { items: [single.data], next_cursor: null, has_next: false },
        };
      } else if (make && year) {
        response = await carGenerationsApi.searchCars(
          `${make} ${year}`,
          params
        );
      } else if (make) {
        response = await carGenerationsApi.getCarsByMake(make, params);
      } else if (year) {
        response = await carGenerationsApi.searchCars(String(year), params);
      } else {
        response = await carGenerationsApi.listCars(params);
      }
      return response;
    },
    [searchQuery, make, year, generationId, limit]
  );

  const {
    data: fetchedPage,
    isLoading,
    error,
    executeRequest: fetchCars,
  } = useApiRequest<CursorPage<CarGenerationRead>, string | null | undefined>(
    fetchCarsRequestFn
  );
  const appendNextPageRef = useRef(false);

  useEffect(() => {
    appendNextPageRef.current = false;
    setInternalCars(null);
    setNextCursor(null);
    void fetchCars();
  }, [fetchCars, refreshKey]);

  useEffect(() => {
    if (fetchedPage != null) {
      const pageCars = normalizeCarReadList(fetchedPage.items);
      const append = appendNextPageRef.current;
      appendNextPageRef.current = false;
      setInternalCars((prev) =>
        append && prev ? [...prev, ...pageCars] : pageCars
      );
      setNextCursor(fetchedPage.next_cursor ?? null);
    } else if (!isLoading && !error) {
      setInternalCars([]);
    }
  }, [fetchedPage, isLoading, error]);

  const handleLoadMore = () => {
    if (!nextCursor) return;
    appendNextPageRef.current = true;
    void fetchCars(nextCursor);
  };

  if (isLoading && !appendNextPageRef.current) {
    return (
      <>
        <SectionHeader title={title} />
        <Spinner />
      </>
    );
  }

  if (error) {
    return (
      <>
        <SectionHeader title={title} />
        <ErrorAlert message={error} />
      </>
    );
  }

  const noCarsToShow = !internalCars || internalCars.length === 0;

  return (
    <div>
      <SectionHeader title={title} />
      <div className="tile-grid-compact mt-4">
        {showAddCarTile && onAddCarClick && (
          <AddItemTile
            title="Add a New Car"
            description="Click here to add a vehicle (Admin only)."
            onClick={onAddCarClick}
          />
        )}
        {internalCars &&
          internalCars.map((car) => <CarListItem key={car.id} car={car} />)}
      </div>
      {noCarsToShow && !showAddCarTile && (
        <p className="text-gray-400 mt-4">{emptyMessage}</p>
      )}
      {noCarsToShow && showAddCarTile && (
        <p className="text-gray-400 mt-4">
          No cars found. Click the tile above to add one (Admin only)!
        </p>
      )}
      {nextCursor && (
        <div className="flex justify-center mt-4">
          <Button
            variant="outline"
            onClick={handleLoadMore}
            disabled={isLoading}
            loading={isLoading}
          >
            Load More
          </Button>
        </div>
      )}
    </div>
  );
};

export default CarList;
