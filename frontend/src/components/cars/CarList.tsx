import type React from 'react';
import { useCallback, useEffect, useMemo } from 'react';
import useApiRequest from '../../hooks/UseApiRequest';
import { carGenerationsApi } from '../../api/car_generations';
import type { CarGenerationRead } from '../../types/Api';
import { normalizeCarReadList } from '../../utils/carUtils';
import AddItemTile from '../buildLists/AddItemTile';
import { ErrorAlert } from '../ui/alert';
import { Spinner } from '@webbpulse/ui';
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

/**
 * Renders a collection of cars, with an empty state.
 *
 * @returns The car list, or the empty state.
 */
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
  const fetchCarsRequestFn = useCallback(
    async (payload?: unknown) => {
      void payload;
      if (generationId && !searchQuery) {
        const single = await carGenerationsApi.getCar(generationId);
        return { ...single, data: [single.data] };
      }
      let response: Awaited<ReturnType<typeof carGenerationsApi.listCars>>;
      if (searchQuery) {
        response = await carGenerationsApi.searchCars(searchQuery, { limit });
      } else if (make && year) {
        response = await carGenerationsApi.searchCars(`${make} ${year}`, {
          limit,
        });
      } else if (make) {
        response = await carGenerationsApi.getCarsByMake(make, { limit });
      } else if (year) {
        response = await carGenerationsApi.searchCars(String(year), { limit });
      } else {
        response = await carGenerationsApi.listCars({ limit });
      }
      return { ...response, data: response.data.items };
    },
    [searchQuery, make, year, generationId, limit]
  );

  const {
    data: fetchedApiCars,
    isLoading,
    error,
    executeRequest: fetchCars,
  } = useApiRequest<CarGenerationRead[]>(fetchCarsRequestFn);

  useEffect(() => {
    void fetchCars();
  }, [fetchCars, refreshKey]);

  const internalCars = useMemo(
    () => (fetchedApiCars != null ? normalizeCarReadList(fetchedApiCars) : []),
    [fetchedApiCars]
  );

  if (isLoading) {
    return (
      <>
        <SectionHeader title={title} />
        <Spinner className="flex justify-center" />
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
    </div>
  );
};

export default CarList;
