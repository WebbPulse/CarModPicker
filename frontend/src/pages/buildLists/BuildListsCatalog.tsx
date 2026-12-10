import type React from 'react';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import BuildListCard from '../../components/buildLists/BuildListCard';
import BuildListCatalogList from '../../components/buildLists/BuildListCatalogList';
import VehicleFilterChips, {
  filterChipClass,
} from '../../components/filters/VehicleFilterChips';
import VehicleFilterSection from '../../components/filters/VehicleFilterSection';
import PageHeader from '../../components/layout/PageHeader';
import { ErrorAlert } from '../../components/ui/alert';
import { Card } from '../../components/ui/card';
import { Input } from '../../components/ui/input';
import Pagination from '../../components/ui/pagination';
import Spinner from '../../components/ui/spinner';
import {
  BUILD_LISTS_ALL_PAGE_SIZE,
  BUILD_LISTS_CATALOG_ITEMS_PER_PAGE,
  LARGE_FETCH_LIMIT,
} from '../../constants';
import useApiRequest from '../../hooks/UseApiRequest';
import { useDocumentMeta } from '../../hooks/useDocumentMeta';
import { buildListsApi } from '../../api/build_lists';
import { carGenerationsApi } from '../../api/car_generations';
import type {
  BuildListReadWithVotes,
  CarGenerationRead,
  PaginatedResponse,
} from '../../types/Api';
import {
  carFullDisplayName,
  normalizeCarRead,
  normalizeCarReadList,
} from '../../utils/carUtils';
import { findOption } from '../../utils/options';

const CATALOG_SORTS = [
  'votes',
  'votes_asc',
  'price_asc',
  'price_desc',
] as const;

type CatalogSort = (typeof CATALOG_SORTS)[number];

/** Catalog filters read from the page URL. */
interface CatalogUrlFilters {
  search: string | null;
  costMin: string | null;
  costMax: string | null;
  page: number | null;
  sort: CatalogSort | null;
}

/**
 * Reads a non-negative price filter from a URL parameter.
 *
 * @param value - The raw parameter value.
 * @returns The value when it parses as a non-negative number, otherwise null.
 */
function readPriceParam(value: string | null): string | null {
  if (value == null || value === '') return null;
  const n = Number.parseFloat(value);
  return !Number.isNaN(n) && n >= 0 ? value : null;
}

/**
 * Reads the build list catalog filters from URL search parameters.
 *
 * @param params - The URL search parameters.
 * @returns The valid filters found; invalid or missing ones are null.
 */
function readCatalogFiltersFromUrl(params: URLSearchParams): CatalogUrlFilters {
  const pageParam = params.get('page');
  const page = pageParam ? Number.parseInt(pageParam, 10) : Number.NaN;
  const sortParam = params.get('sort');
  return {
    search: params.get('search') || null,
    costMin: readPriceParam(params.get('min_price')),
    costMax: readPriceParam(params.get('max_price')),
    page: !Number.isNaN(page) && page > 0 ? page : null,
    sort:
      sortParam === 'votes' ||
      sortParam === 'votes_asc' ||
      sortParam === 'price_asc' ||
      sortParam === 'price_desc'
        ? sortParam
        : null,
  };
}

/**
 * Public catalog of build lists, filterable by car make, model, and generation.
 *
 * @returns The build list catalog page.
 */
const BuildListsCatalog: React.FC = () => {
  useDocumentMeta({
    title: 'Build Lists',
    description:
      'Explore car builds from the CarModPicker community. See how enthusiasts modify their cars: parts used, build logs, photos, and costs.',
    canonicalPath: '/build-lists',
  });
  const [searchParams, setSearchParams] = useSearchParams();
  const [selectedMake, setSelectedMake] = useState<string>('');
  const [selectedModel, setSelectedModel] = useState<string>('');
  const [selectedGeneration, setSelectedGeneration] =
    useState<CarGenerationRead | null>(null);
  const [searchTerm, setSearchTerm] = useState('');
  const [debouncedSearchTerm, setDebouncedSearchTerm] = useState('');
  const [costMin, setCostMin] = useState('');
  const [costMax, setCostMax] = useState('');
  const [sortBy, setSortBy] = useState<CatalogSort>('votes');
  const [currentPage, setCurrentPage] = useState(1);
  const [isInitializedFromUrl, setIsInitializedFromUrl] = useState(false);
  const [initialSearchParams] = useState(
    () => new URLSearchParams(searchParams)
  );
  const itemsPerPage = BUILD_LISTS_CATALOG_ITEMS_PER_PAGE;

  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearchTerm(searchTerm);
    }, 300);
    return () => clearTimeout(timer);
  }, [searchTerm]);

  const allBuildListsParams = useMemo(() => {
    const params: {
      skip: number;
      limit: number;
      search?: string;
      min_cost_cents?: number;
      max_cost_cents?: number;
      sort?: 'votes' | 'votes_asc' | 'price_asc' | 'price_desc';
    } = {
      skip: (currentPage - 1) * BUILD_LISTS_ALL_PAGE_SIZE,
      limit: BUILD_LISTS_ALL_PAGE_SIZE,
      sort: sortBy,
    };
    if (debouncedSearchTerm.trim()) params.search = debouncedSearchTerm.trim();
    if (
      costMin.trim() !== '' &&
      !Number.isNaN(Number.parseFloat(costMin.trim())) &&
      Number.parseFloat(costMin.trim()) >= 0
    ) {
      params.min_cost_cents = Math.round(
        Number.parseFloat(costMin.trim()) * 100
      );
    }
    if (
      costMax.trim() !== '' &&
      !Number.isNaN(Number.parseFloat(costMax.trim())) &&
      Number.parseFloat(costMax.trim()) >= 0
    ) {
      params.max_cost_cents = Math.round(
        Number.parseFloat(costMax.trim()) * 100
      );
    }
    return params;
  }, [currentPage, debouncedSearchTerm, costMin, costMax, sortBy]);

  const fetchAllBuildListsFn = useCallback(
    (params: Parameters<typeof buildListsApi.getBuildListsWithVotes>[0]) =>
      buildListsApi.getBuildListsWithVotes(params),
    []
  );

  const {
    data: allBuildListsResponse,
    isLoading: isLoadingAllBuildLists,
    error: allBuildListsError,
    executeRequest: fetchAllBuildLists,
  } = useApiRequest<
    PaginatedResponse<BuildListReadWithVotes>,
    Parameters<typeof buildListsApi.getBuildListsWithVotes>[0]
  >(fetchAllBuildListsFn);

  const fetchMakeStatsFn = useCallback(
    () => carGenerationsApi.getCarMakeStats(),
    []
  );
  const {
    data: makeStats,
    isLoading: isLoadingMakes,
    executeRequest: fetchMakes,
  } = useApiRequest(fetchMakeStatsFn);

  const fetchCarsByMakeFn = useCallback(
    (make: string) =>
      carGenerationsApi.getCarsByMake(make, { limit: LARGE_FETCH_LIMIT }),
    []
  );
  const {
    data: carsByMake,
    isLoading: isLoadingCars,
    executeRequest: fetchCarsByMake,
  } = useApiRequest(fetchCarsByMakeFn);

  const fetchCarByIdFn = useCallback(
    (carId: string) => carGenerationsApi.getCar(carId),
    []
  );
  const { executeRequest: fetchCarById } = useApiRequest(fetchCarByIdFn);

  useEffect(() => {
    let cancelled = false;
    const initialize = async () => {
      const carIdParam = initialSearchParams.get('car_id');
      const [, carFromUrl] = await Promise.all([
        fetchMakes(),
        carIdParam ? fetchCarById(carIdParam) : Promise.resolve(null),
      ]);
      if (cancelled) return;
      const filters = readCatalogFiltersFromUrl(initialSearchParams);
      if (filters.search) {
        setSearchTerm(filters.search);
        setDebouncedSearchTerm(filters.search);
      }
      if (filters.costMin) setCostMin(filters.costMin);
      if (filters.costMax) setCostMax(filters.costMax);
      if (filters.page) setCurrentPage(filters.page);
      if (filters.sort) setSortBy(filters.sort);
      const car = normalizeCarRead(carFromUrl);
      if (car) {
        setSelectedMake(car.car_make_name);
        setSelectedModel(car.car_model_name);
        setSelectedGeneration(car);
      }
      setIsInitializedFromUrl(true);
    };
    void initialize();
    return () => {
      cancelled = true;
    };
  }, [fetchMakes, fetchCarById, initialSearchParams]);

  const syncFiltersToUrl = useCallback(() => {
    if (!isInitializedFromUrl) return;
    const newParams = new URLSearchParams();
    if (searchTerm) newParams.set('search', searchTerm);
    if (costMin.trim() !== '') {
      const n = Number.parseFloat(costMin.trim());
      if (!Number.isNaN(n) && n >= 0)
        newParams.set('min_price', costMin.trim());
    }
    if (costMax.trim() !== '') {
      const n = Number.parseFloat(costMax.trim());
      if (!Number.isNaN(n) && n >= 0)
        newParams.set('max_price', costMax.trim());
    }
    if (selectedGeneration)
      newParams.set('car_id', selectedGeneration.id.toString());
    if (sortBy !== 'votes') newParams.set('sort', sortBy);
    if (currentPage > 1) newParams.set('page', currentPage.toString());
    setSearchParams(newParams, { replace: true });
  }, [
    isInitializedFromUrl,
    searchTerm,
    costMin,
    costMax,
    selectedGeneration,
    sortBy,
    currentPage,
    setSearchParams,
  ]);

  useEffect(() => {
    if (isInitializedFromUrl) syncFiltersToUrl();
  }, [
    isInitializedFromUrl,
    searchTerm,
    costMin,
    costMax,
    selectedGeneration,
    sortBy,
    currentPage,
    syncFiltersToUrl,
  ]);

  useEffect(() => {
    if (!isInitializedFromUrl) return;
    const t = setTimeout(syncFiltersToUrl, 500);
    return () => clearTimeout(t);
  }, [isInitializedFromUrl, searchTerm, syncFiltersToUrl]);

  useEffect(() => {
    if (selectedMake) {
      void fetchCarsByMake(selectedMake);
    }
  }, [selectedMake, fetchCarsByMake]);

  const availableMakes = useMemo(
    () => (makeStats ? Object.keys(makeStats).sort() : []),
    [makeStats]
  );

  const availableCars = useMemo(
    () => (selectedMake ? normalizeCarReadList(carsByMake?.items) : []),
    [selectedMake, carsByMake]
  );

  /**
   * Selects a make and clears the model and generation chosen under another make.
   *
   * @param make - The selected make name, or an empty string to clear it.
   */
  const selectMake = (make: string) => {
    if (make === selectedMake) return;
    setSelectedMake(make);
    setSelectedModel('');
    setSelectedGeneration(null);
  };

  /**
   * Selects a model and clears a generation that belongs to another model.
   *
   * @param model - The selected model name, or an empty string to clear it.
   */
  const selectModel = (model: string) => {
    setSelectedModel(model);
    if (selectedGeneration && selectedGeneration.car_model_name !== model) {
      setSelectedGeneration(null);
    }
  };

  const pageResetKey = JSON.stringify([
    debouncedSearchTerm,
    selectedMake,
    selectedModel,
    costMin,
    costMax,
    sortBy,
  ]);
  const [pagedFiltersKey, setPagedFiltersKey] = useState<string | null>(null);

  if (isInitializedFromUrl && pagedFiltersKey !== pageResetKey) {
    setPagedFiltersKey(pageResetKey);
    if (pagedFiltersKey !== null) setCurrentPage(1);
  }

  const clearAllFilters = () => {
    setSearchTerm('');
    setSelectedMake('');
    setSelectedModel('');
    setSelectedGeneration(null);
    setCostMin('');
    setCostMax('');
  };

  const clearCostRange = () => {
    setCostMin('');
    setCostMax('');
  };

  const clearVehicleFilter = () => {
    setSelectedMake('');
    setSelectedModel('');
    setSelectedGeneration(null);
  };

  const hasCostRange =
    (costMin.trim() !== '' &&
      !Number.isNaN(Number.parseFloat(costMin.trim())) &&
      Number.parseFloat(costMin.trim()) >= 0) ||
    (costMax.trim() !== '' &&
      !Number.isNaN(Number.parseFloat(costMax.trim())) &&
      Number.parseFloat(costMax.trim()) >= 0);

  const hasActiveFilters =
    selectedMake !== '' || searchTerm.trim() !== '' || hasCostRange;

  const uniqueModels = Array.from(
    new Set(
      availableCars.map((car) => car.car_model_name ?? '').filter(Boolean)
    )
  ).sort();

  const generations = availableCars
    .filter(
      (car) =>
        (car.car_make_name ?? '') === selectedMake &&
        (car.car_model_name ?? '') === selectedModel
    )
    .sort((a, b) => {
      if (a.start_year !== b.start_year) return a.start_year - b.start_year;
      return (a.generation_name ?? '').localeCompare(b.generation_name ?? '');
    });

  /** Car ids for the API filter: one generation, or all for a make or make and model. */
  const effectiveCarIds = useMemo(
    () =>
      selectedGeneration
        ? [selectedGeneration.id]
        : selectedModel
          ? generations.map((c) => c.id)
          : selectedMake
            ? availableCars.map((c) => c.id)
            : [],
    [
      selectedGeneration,
      selectedModel,
      selectedMake,
      generations,
      availableCars,
    ]
  );

  const hasVehicleFilter = selectedMake !== '';

  /** Memoised list params, so a stable reference avoids a refetch each render. */
  const buildListCatalogListParams = useMemo(
    () => ({
      skip: (currentPage - 1) * itemsPerPage,
      limit: itemsPerPage,
      sort: sortBy,
      ...(debouncedSearchTerm.trim() && {
        search: debouncedSearchTerm.trim(),
      }),
      ...(costMin.trim() !== '' &&
        !Number.isNaN(Number.parseFloat(costMin.trim())) &&
        Number.parseFloat(costMin.trim()) >= 0 && {
          min_cost_cents: Math.round(Number.parseFloat(costMin.trim()) * 100),
        }),
      ...(costMax.trim() !== '' &&
        !Number.isNaN(Number.parseFloat(costMax.trim())) &&
        Number.parseFloat(costMax.trim()) >= 0 && {
          max_cost_cents: Math.round(Number.parseFloat(costMax.trim()) * 100),
        }),
    }),
    [currentPage, itemsPerPage, sortBy, debouncedSearchTerm, costMin, costMax]
  );

  useEffect(() => {
    if (!hasVehicleFilter) {
      void fetchAllBuildLists(allBuildListsParams);
    }
  }, [hasVehicleFilter, fetchAllBuildLists, allBuildListsParams]);

  return (
    <div className="container mx-auto px-4 py-6">
      <div className="mb-6">
        <PageHeader title="Build Lists Catalog" />
      </div>

      {/* Same layout as parts: sidebar + main from the start */}
      <div className="flex flex-col lg:flex-row gap-6">
        <aside className="lg:w-64 flex-shrink-0">
          <Card className="sticky top-4 overflow-hidden">
            <div className="p-4 space-y-6">
              <div className="flex items-center justify-between pb-2 border-b border-border">
                <h2 className="text-base font-semibold text-foreground">
                  Filters
                </h2>
                {hasActiveFilters && (
                  <button
                    type="button"
                    onClick={clearAllFilters}
                    className="text-sm text-info hover:text-info/90 transition-colors"
                  >
                    Clear all
                  </button>
                )}
              </div>
              <VehicleFilterSection
                showUniversalParts={false}
                setShowUniversalParts={() => {}}
                selectedMake={selectedMake}
                selectedModel={selectedModel}
                selectedGeneration={selectedGeneration}
                setSelectedMake={selectMake}
                setSelectedModel={selectModel}
                setSelectedGeneration={setSelectedGeneration}
                availableMakes={availableMakes}
                uniqueModels={uniqueModels}
                generations={generations}
                isLoadingMakes={isLoadingMakes}
                isLoadingCars={isLoadingCars}
                hideUniversalOption
              />

              {/* Total cost range filter */}
              <div>
                <h3 className="text-xs font-medium text-muted-foreground uppercase tracking-wider pb-2 mb-3 border-b border-border">
                  Total Cost ($)
                </h3>
                <div className="space-y-2">
                  <div className="flex items-center gap-2">
                    <label
                      htmlFor="cost-min"
                      className="text-sm text-muted-foreground shrink-0 w-12"
                    >
                      Min ($)
                    </label>
                    <Input
                      id="cost-min"
                      type="number"
                      min={0}
                      step={0.01}
                      placeholder="No min"
                      value={costMin}
                      onChange={(e) => setCostMin(e.target.value)}
                      className="w-full"
                    />
                  </div>
                  <div className="flex items-center gap-2">
                    <label
                      htmlFor="cost-max"
                      className="text-sm text-muted-foreground shrink-0 w-12"
                    >
                      Max ($)
                    </label>
                    <Input
                      id="cost-max"
                      type="number"
                      min={0}
                      step={0.01}
                      placeholder="No max"
                      value={costMax}
                      onChange={(e) => setCostMax(e.target.value)}
                      className="w-full"
                    />
                  </div>
                </div>
              </div>

              {/* Sort by */}
              <div>
                <h3 className="text-xs font-medium text-muted-foreground uppercase tracking-wider pb-2 mb-3 border-b border-border">
                  Sort by
                </h3>
                <select
                  id="build-lists-sort"
                  value={sortBy}
                  onChange={(e) =>
                    setSortBy(
                      findOption(CATALOG_SORTS, e.target.value) ?? 'votes'
                    )
                  }
                  className="w-full px-3 py-2 bg-background border border-input rounded-lg text-foreground text-sm focus:ring-2 focus:ring-info focus:border-info/50 transition-colors"
                >
                  <option value="votes">Most votes</option>
                  <option value="votes_asc">Least votes</option>
                  <option value="price_asc">Price: low to high</option>
                  <option value="price_desc">Price: high to low</option>
                </select>
              </div>
            </div>
          </Card>
        </aside>

        <main className="flex-1 min-w-0">
          <div className="mb-4">
            <Input
              type="text"
              placeholder="Search build lists..."
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              className="w-full max-w-md"
            />
          </div>

          <div className="flex flex-wrap gap-2 mb-4">
            <VehicleFilterChips
              selectedGeneration={selectedGeneration}
              selectedMake={selectedMake}
              selectedModel={selectedModel}
              showUniversalParts={false}
              clearVehicleFilter={clearVehicleFilter}
              searchTerm={searchTerm}
              onClearSearch={() => setSearchTerm('')}
              wrapInContainer={false}
            />
            {hasCostRange && (
              <span className={filterChipClass}>
                {costMin.trim() && costMax.trim()
                  ? `$${costMin.trim()} to $${costMax.trim()}`
                  : costMin.trim()
                    ? `Min $${costMin.trim()}`
                    : `Max $${costMax.trim()}`}
                <button
                  type="button"
                  onClick={clearCostRange}
                  className="p-0.5 rounded-full hover:bg-muted/80 hover:text-foreground transition-colors shrink-0"
                  aria-label="Clear cost range"
                >
                  ×
                </button>
              </span>
            )}
          </div>

          {hasVehicleFilter && effectiveCarIds.length > 0 ? (
            <BuildListCatalogList
              carIds={effectiveCarIds}
              params={buildListCatalogListParams}
              title={
                selectedGeneration
                  ? `${carFullDisplayName(selectedGeneration)} Build Lists`
                  : selectedModel
                    ? `${selectedMake} ${selectedModel} Build Lists`
                    : `${selectedMake} Build Lists`
              }
              emptyMessage="No build lists found for this car. Try adjusting your search or select a different vehicle."
              showVoteButtons={false}
              layout="card"
            />
          ) : (
            <>
              <div className="mb-4">
                <h3 className="text-lg font-semibold text-foreground mb-2">
                  All Build Lists
                </h3>
                <p className="text-sm text-muted-foreground">
                  Select a vehicle in the sidebar to filter by car, or browse
                  all build lists below. Search and cost filters apply.
                </p>
              </div>
              {isLoadingAllBuildLists ? (
                <div className="flex justify-center py-12">
                  <Spinner />
                </div>
              ) : allBuildListsError ? (
                <ErrorAlert
                  message={`Failed to load build lists: ${allBuildListsError}`}
                />
              ) : allBuildListsResponse?.data &&
                allBuildListsResponse.data.length > 0 ? (
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-6">
                  {allBuildListsResponse.data.map((buildList) => (
                    <BuildListCard key={buildList.id} buildList={buildList} />
                  ))}
                </div>
              ) : (
                <p className="text-muted-foreground text-center py-8">
                  No build lists found. Try adjusting your search or cost
                  filters.
                </p>
              )}
              {allBuildListsResponse?.pagination &&
                allBuildListsResponse.pagination.total_pages > 1 && (
                  <div className="mt-6">
                    <Pagination
                      currentPage={
                        allBuildListsResponse.pagination.current_page
                      }
                      totalPages={allBuildListsResponse.pagination.total_pages}
                      totalItems={allBuildListsResponse.pagination.total_items}
                      itemsPerPage={
                        allBuildListsResponse.pagination.items_per_page
                      }
                      onPageChange={setCurrentPage}
                    />
                  </div>
                )}
            </>
          )}
        </main>
      </div>
    </div>
  );
};

export default BuildListsCatalog;
