/**
 * Loads the category and manufacturer options that back the parts filter UI.
 */

import { useCallback, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { LARGE_FETCH_LIMIT } from '../constants';
import { carGenerationsApi } from '../api/car_generations';
import { categoriesApi } from '../api/categories';
import { partManufacturersApi } from '../api/part_manufacturers';
import { partsApi } from '../api/parts';
import type {
  PartManufacturerResponse,
  CarGenerationRead,
  CategoryResponse,
  CursorPageInfo,
} from '../types/Api';
import { normalizeCarRead, normalizeCarReadList } from '../utils/carUtils';
import useApiRequest from './UseApiRequest';
import { usePolledQuery } from '@webbpulse/api-client/react';
import { queryKeys, REFERENCE_INTERVAL_MS } from '../api/queryKeys';

const PARTS_PER_PAGE = 100;

/** Scoping and URL sync options for the parts filter hook. */
export interface UsePartsFiltersOptions {
  /** When set, list and filter-options are scoped to this user (e.g. My Parts). */
  user_id?: string;
  /** When true, filter state is synced to URL and initialized from URL. */
  syncToUrl?: boolean;
}

/** Filter state, the derived query params, and the setters that change them. */
export interface UsePartsFiltersReturn {
  params: {
    cursor?: string;
    limit: number;
    category_ids?: string[];
    car_ids?: string[];
    part_manufacturer_ids?: string[];
    search?: string;
    sort?: string;
    min_price_cents?: number;
    max_price_cents?: number;
    user_id?: string;
    universal?: boolean;
  };
  currentPage: number;
  setCurrentPage: (page: number) => void;
  paginationInfo: CursorPageInfo | null;
  setPaginationInfo: (info: CursorPageInfo | null) => void;

  selectedCategoryIds: string[];
  setSelectedCategoryIds: (ids: string[]) => void;
  selectedPartManufacturerIds: string[];
  setSelectedPartManufacturerIds: (ids: string[]) => void;
  selectedMake: string;
  selectedModel: string;
  selectedGeneration: CarGenerationRead | null;
  setSelectedGeneration: (car: CarGenerationRead | null) => void;
  showUniversalParts: boolean;
  setShowUniversalParts: (v: boolean) => void;
  setSelectedMake: (make: string) => void;
  setSelectedModel: (model: string) => void;
  searchTerm: string;
  setSearchTerm: (s: string) => void;
  priceMin: string;
  priceMax: string;
  setPriceMin: (s: string) => void;
  setPriceMax: (s: string) => void;

  sortParam: string;
  setSortParam: (s?: string) => void;

  categories: CategoryResponse[];
  availableMakes: string[];
  availableCars: CarGenerationRead[];
  availablePartManufacturers: PartManufacturerResponse[];
  activeCategories: CategoryResponse[];
  uniqueModels: string[];
  generations: CarGenerationRead[];
  filterOptions: {
    category_ids: string[];
    part_manufacturer_ids: string[];
    car_ids?: string[];
    make_names?: string[];
  } | null;

  availableCategoryIds: string[];
  availablePartManufacturerIds: string[];
  hasPriceRange: boolean;
  hasActiveFilters: boolean;
  clearAllFilters: () => void;
  clearVehicleFilter: () => void;
  clearPriceRange: () => void;
  toggleCategory: (id: string) => void;
  togglePartManufacturer: (id: string) => void;

  isLoadingMakes: boolean;
  isLoadingCars: boolean;

  isInitializedFromUrl: boolean;
}

/** Filter values read from the URL when the hook first mounts. */
interface UrlFilters {
  categoryIds: string[];
  partManufacturerIds: string[];
  carId: string | null;
  universal: boolean;
  make: string;
  model: string;
  search: string;
  priceMin: string;
  priceMax: string;
  page: number;
  sort: string | null;
}

/**
 * Returns the first non-empty list of repeated values, falling back to a
 * single legacy parameter.
 *
 * @param params - The URL search params.
 * @param listKey - The repeated parameter name, such as `category_ids`.
 * @param legacyKey - The single-value parameter name, such as `category_id`.
 * @returns The ids found in the URL.
 */
function readIdList(
  params: URLSearchParams,
  listKey: string,
  legacyKey: string
): string[] {
  const list = params.getAll(listKey);
  if (list.length > 0) return list;
  const legacy = params.get(legacyKey);
  return legacy ? [legacy] : [];
}

/**
 * Returns a price string from the URL when it parses as a non-negative number.
 *
 * @param value - The raw parameter value.
 * @returns The value, or an empty string when it is missing or invalid.
 */
function readPrice(value: string | null): string {
  if (value === null || value === '') return '';
  const n = Number.parseFloat(value);
  return !Number.isNaN(n) && n >= 0 ? value : '';
}

/**
 * Reads the parts filters from the URL, keeping only ids and makes that the
 * loaded options recognise.
 *
 * @param params - The URL search params.
 * @param categoryIds - Ids of the loaded categories.
 * @param partManufacturerIds - Ids of the loaded part manufacturers.
 * @param makes - Names of the loaded car makes.
 * @returns The filters to apply.
 */
export function readFiltersFromUrl(
  params: URLSearchParams,
  categoryIds: ReadonlySet<string>,
  partManufacturerIds: ReadonlySet<string>,
  makes: ReadonlySet<string>
): UrlFilters {
  const makeParam = params.get('make') ?? '';
  const make = makes.has(makeParam) ? makeParam : '';
  const pageParam = Number.parseInt(params.get('page') ?? '', 10);
  return {
    categoryIds: readIdList(params, 'category_ids', 'category_id').filter(
      (id) => categoryIds.has(id)
    ),
    partManufacturerIds: readIdList(
      params,
      'part_manufacturer_ids',
      'part_manufacturer_id'
    ).filter((id) => partManufacturerIds.has(id)),
    carId: params.get('car_id') || null,
    universal: params.get('universal') === 'true',
    make,
    model: make ? (params.get('model') ?? '') : '',
    search: params.get('search') ?? '',
    priceMin: readPrice(params.get('min_price')),
    priceMax: readPrice(params.get('max_price')),
    page: !Number.isNaN(pageParam) && pageParam > 0 ? pageParam : 1,
    sort: params.get('sort') || null,
  };
}

type FilterOptionsParams = NonNullable<
  Parameters<typeof partsApi.getFilterOptions>[0]
>;

type FilterOptions = Awaited<
  ReturnType<typeof partsApi.getFilterOptions>
>['data'];

const EMPTY_CATEGORIES: CategoryResponse[] = [];
const EMPTY_PART_MANUFACTURERS: PartManufacturerResponse[] = [];

/**
 * Reads the car make stats.
 *
 * @returns The part counts keyed by make.
 */
async function fetchMakeStats() {
  return (await carGenerationsApi.getCarMakeStats()).data;
}

/**
 * Reads every part category.
 *
 * @returns The categories.
 */
async function fetchCategories(): Promise<CategoryResponse[]> {
  return (await categoriesApi.getCategories()).data;
}

/**
 * Reads the part manufacturers that have parts.
 *
 * @returns The manufacturers.
 */
async function fetchPartManufacturers(): Promise<PartManufacturerResponse[]> {
  return (await partManufacturersApi.getPartManufacturers(true)).data;
}

/**
 * Tells whether a read has finished, with data or with an error.
 *
 * @param query - The read's state.
 * @returns True once the read has data or has failed.
 */
function isSettled(query: {
  lastUpdatedAt: number | null;
  error: unknown;
}): boolean {
  return query.lastUpdatedAt !== null || query.error != null;
}

/**
 * Holds parts list filter state and derives the api query params from it.
 *
 * @param options - The user scope and whether to sync filters to the URL.
 * @returns The filter state, its setters, and the derived query params.
 */
export function usePartsFilters(
  options: UsePartsFiltersOptions = {}
): UsePartsFiltersReturn {
  const { user_id: userId, syncToUrl = false } = options;
  const [searchParams, setSearchParams] = useSearchParams();
  const [initialSearchParams] = useState(
    () => new URLSearchParams(searchParams)
  );

  const [selectedCategoryIds, setSelectedCategoryIds] = useState<string[]>([]);
  const [selectedMake, setSelectedMake] = useState<string>('');
  const [selectedModel, setSelectedModel] = useState<string>('');
  const [selectedGeneration, setSelectedGeneration] =
    useState<CarGenerationRead | null>(null);
  const [showUniversalParts, setShowUniversalParts] = useState(false);
  const [selectedPartManufacturerIds, setSelectedPartManufacturerIds] =
    useState<string[]>([]);
  const [searchTerm, setSearchTerm] = useState('');
  const [priceMin, setPriceMin] = useState<string>('');
  const [priceMax, setPriceMax] = useState<string>('');
  const [sortValue, setSortValue] = useState<string>('votes_desc');
  const [filterOptions, setFilterOptions] = useState<FilterOptions | null>(
    null
  );
  const [currentPage, setCurrentPage] = useState(1);
  const [pageInfo, setPageInfo] = useState<CursorPageInfo | null>(null);
  const [pageCursors, setPageCursors] = useState<Record<number, string>>({});
  const [isInitializedFromUrl, setIsInitializedFromUrl] = useState(false);

  const makesQuery = usePolledQuery(fetchMakeStats, {
    queryKey: ['cars', 'make-stats'],
    intervalMs: REFERENCE_INTERVAL_MS,
  });
  const categoriesQuery = usePolledQuery(fetchCategories, {
    queryKey: ['categories'],
    intervalMs: REFERENCE_INTERVAL_MS,
  });
  const manufacturersQuery = usePolledQuery(fetchPartManufacturers, {
    queryKey: ['part-manufacturers', 'with-parts'],
    intervalMs: REFERENCE_INTERVAL_MS,
  });
  const makeStats = makesQuery.data;
  const isLoadingMakes = makesQuery.isLoading;
  const categories = categoriesQuery.data ?? EMPTY_CATEGORIES;
  const availablePartManufacturers =
    manufacturersQuery.data ?? EMPTY_PART_MANUFACTURERS;

  const urlCarId = syncToUrl ? initialSearchParams.get('car_id') || '' : '';
  const urlCarQuery = usePolledQuery(
    async () => (await carGenerationsApi.getCar(urlCarId)).data,
    {
      queryKey: queryKeys.car(urlCarId),
      enabled: urlCarId !== '',
    }
  );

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

  const optionsSettled =
    isSettled(makesQuery) &&
    isSettled(categoriesQuery) &&
    isSettled(manufacturersQuery) &&
    (urlCarId === '' || isSettled(urlCarQuery));

  if (syncToUrl && !isInitializedFromUrl && optionsSettled) {
    const filters = readFiltersFromUrl(
      initialSearchParams,
      new Set(categories.map((c) => c.id)),
      new Set(availablePartManufacturers.map((m) => m.id)),
      new Set(Object.keys(makeStats ?? {}))
    );
    const carFromUrl = filters.carId
      ? normalizeCarRead(urlCarQuery.data)
      : null;
    setSelectedCategoryIds(filters.categoryIds);
    setSelectedPartManufacturerIds(filters.partManufacturerIds);
    if (carFromUrl) {
      setSelectedMake(carFromUrl.car_make_name);
      setSelectedModel(carFromUrl.car_model_name);
      setSelectedGeneration(carFromUrl);
    } else if (!filters.carId) {
      setShowUniversalParts(filters.universal);
      setSelectedMake(filters.make);
      setSelectedModel(filters.model);
    }
    setSearchTerm(filters.search);
    setPriceMin(filters.priceMin);
    setPriceMax(filters.priceMax);
    setCurrentPage(filters.page);
    if (filters.sort) setSortValue(filters.sort);
    setIsInitializedFromUrl(true);
  }

  useEffect(() => {
    if (selectedMake) void fetchCarsByMake(selectedMake);
  }, [selectedMake, fetchCarsByMake]);

  const availableMakes = useMemo(
    () =>
      filterOptions?.make_names?.length
        ? [...filterOptions.make_names].sort()
        : makeStats
          ? Object.keys(makeStats).sort()
          : [],
    [makeStats, filterOptions?.make_names]
  );

  if (
    filterOptions?.make_names?.length &&
    selectedMake &&
    !filterOptions.make_names.includes(selectedMake)
  ) {
    setSelectedMake('');
    setSelectedModel('');
    setSelectedGeneration(null);
  }

  const availableCars = useMemo(() => {
    if (!selectedMake) return [];
    const list = normalizeCarReadList(carsByMake?.items);
    if (!filterOptions?.car_ids?.length) return list;
    const allowed = new Set(filterOptions.car_ids);
    return list.filter((c) => c.id != null && allowed.has(c.id));
  }, [selectedMake, carsByMake, filterOptions?.car_ids]);

  const generations = useMemo(
    () =>
      availableCars
        .filter(
          (c) =>
            (c.car_make_name ?? '') === selectedMake &&
            (c.car_model_name ?? '') === selectedModel
        )
        .sort((a, b) => {
          if (a.start_year !== b.start_year) return a.start_year - b.start_year;
          return (a.generation_name ?? '').localeCompare(
            b.generation_name ?? ''
          );
        }),
    [availableCars, selectedMake, selectedModel]
  );

  /** Car IDs for API filter: single generation, or all for make, or all for make+model */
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

  const categoryKey = selectedCategoryIds.join(',');
  const partManufacturerKey = selectedPartManufacturerIds.join(',');
  const carKey = effectiveCarIds.join(',');

  const filterOptionsParams = useMemo(() => {
    const next: FilterOptionsParams = {};
    if (categoryKey) next.category_ids = categoryKey.split(',');
    if (partManufacturerKey)
      next.part_manufacturer_ids = partManufacturerKey.split(',');
    if (carKey && !showUniversalParts) next.car_ids = carKey.split(',');
    if (showUniversalParts) next.universal = true;
    if (searchTerm.trim()) next.search = searchTerm;
    if (userId !== undefined) next.user_id = userId;
    return next;
  }, [
    categoryKey,
    partManufacturerKey,
    carKey,
    showUniversalParts,
    searchTerm,
    userId,
  ]);
  const filterOptionsQuery = usePolledQuery(
    async () => (await partsApi.getFilterOptions(filterOptionsParams)).data,
    {
      queryKey: [
        'parts',
        'filter-options',
        JSON.stringify(filterOptionsParams),
      ],
      intervalMs: REFERENCE_INTERVAL_MS,
    }
  );
  const settledFilterOptions: FilterOptions | null = filterOptionsQuery.error
    ? null
    : (filterOptionsQuery.data ?? filterOptions);
  if (settledFilterOptions !== filterOptions) {
    setFilterOptions(settledFilterOptions);
  }

  const syncFiltersToUrl = useCallback(() => {
    if (!syncToUrl || !isInitializedFromUrl) return;
    const newParams = new URLSearchParams();
    selectedCategoryIds.forEach((id) =>
      newParams.append('category_ids', id.toString())
    );
    selectedPartManufacturerIds.forEach((id) =>
      newParams.append('part_manufacturer_ids', id.toString())
    );
    if (showUniversalParts) newParams.set('universal', 'true');
    else if (selectedGeneration)
      newParams.set('car_id', selectedGeneration.id.toString());
    else if (selectedMake) {
      newParams.set('make', selectedMake);
      if (selectedModel) newParams.set('model', selectedModel);
    }
    if (searchTerm) newParams.set('search', searchTerm);
    if (priceMin.trim() !== '') {
      const n = Number.parseFloat(priceMin.trim());
      if (!Number.isNaN(n) && n >= 0)
        newParams.set('min_price', priceMin.trim());
    }
    if (priceMax.trim() !== '') {
      const n = Number.parseFloat(priceMax.trim());
      if (!Number.isNaN(n) && n >= 0)
        newParams.set('max_price', priceMax.trim());
    }
    if (currentPage > 1) newParams.set('page', currentPage.toString());
    if (sortValue && sortValue !== 'votes_desc')
      newParams.set('sort', sortValue);
    const next = newParams.toString();
    if (searchParams.toString() === next) return;
    setSearchParams(newParams, { replace: true });
  }, [
    syncToUrl,
    isInitializedFromUrl,
    selectedCategoryIds,
    selectedPartManufacturerIds,
    showUniversalParts,
    selectedGeneration,
    selectedMake,
    selectedModel,
    searchTerm,
    priceMin,
    priceMax,
    currentPage,
    sortValue,
    searchParams,
    setSearchParams,
  ]);

  useEffect(() => {
    if (syncToUrl && isInitializedFromUrl) syncFiltersToUrl();
  }, [
    syncToUrl,
    isInitializedFromUrl,
    selectedCategoryIds,
    selectedPartManufacturerIds,
    showUniversalParts,
    selectedGeneration,
    selectedMake,
    selectedModel,
    searchTerm,
    priceMin,
    priceMax,
    currentPage,
    sortValue,
    syncFiltersToUrl,
  ]);

  useEffect(() => {
    if (!syncToUrl || !isInitializedFromUrl) return;
    const t = setTimeout(syncFiltersToUrl, 500);
    return () => clearTimeout(t);
  }, [syncToUrl, searchTerm, syncFiltersToUrl, isInitializedFromUrl]);

  const filtersKey = JSON.stringify([
    categoryKey,
    carKey,
    showUniversalParts,
    partManufacturerKey,
    searchTerm,
    priceMin,
    priceMax,
    sortValue,
  ]);
  const [pagedFiltersKey, setPagedFiltersKey] = useState(filtersKey);
  if (pagedFiltersKey !== filtersKey) {
    setPagedFiltersKey(filtersKey);
    setCurrentPage(1);
    setPageCursors({});
  }

  const uniqueModels = useMemo(
    () =>
      Array.from(
        new Set(
          availableCars.map((c) => c.car_model_name ?? '').filter(Boolean)
        )
      ).sort(),
    [availableCars]
  );

  const activeCategories = useMemo(
    () =>
      categories
        .filter((c) => c.is_active)
        .sort((a, b) => a.sort_order - b.sort_order),
    [categories]
  );

  const availableCategoryIds = useMemo(
    () => filterOptions?.category_ids ?? activeCategories.map((c) => c.id),
    [filterOptions?.category_ids, activeCategories]
  );

  const availablePartManufacturerIds = useMemo(
    () =>
      filterOptions?.part_manufacturer_ids ??
      availablePartManufacturers.map((b) => b.id),
    [filterOptions?.part_manufacturer_ids, availablePartManufacturers]
  );

  const hasPriceRange =
    (priceMin.trim() !== '' &&
      !Number.isNaN(Number.parseFloat(priceMin.trim())) &&
      Number.parseFloat(priceMin.trim()) >= 0) ||
    (priceMax.trim() !== '' &&
      !Number.isNaN(Number.parseFloat(priceMax.trim())) &&
      Number.parseFloat(priceMax.trim()) >= 0);

  const hasActiveFilters =
    selectedCategoryIds.length > 0 ||
    selectedPartManufacturerIds.length > 0 ||
    effectiveCarIds.length > 0 ||
    showUniversalParts ||
    hasPriceRange;

  const toggleCategory = useCallback((categoryId: string) => {
    setSelectedCategoryIds((prev) =>
      prev.includes(categoryId)
        ? prev.filter((id) => id !== categoryId)
        : [...prev, categoryId]
    );
  }, []);

  const togglePartManufacturer = useCallback((part_manufacturerId: string) => {
    setSelectedPartManufacturerIds((prev) =>
      prev.includes(part_manufacturerId)
        ? prev.filter((id) => id !== part_manufacturerId)
        : [...prev, part_manufacturerId]
    );
  }, []);

  const clearAllFilters = useCallback(() => {
    setSelectedCategoryIds([]);
    setSelectedMake('');
    setSelectedModel('');
    setSelectedGeneration(null);
    setShowUniversalParts(false);
    setSelectedPartManufacturerIds([]);
    setSearchTerm('');
    setPriceMin('');
    setPriceMax('');
    setCurrentPage(1);
  }, []);

  const clearVehicleFilter = useCallback(() => {
    setShowUniversalParts(false);
    setSelectedMake('');
    setSelectedModel('');
    setSelectedGeneration(null);
  }, []);

  const clearPriceRange = useCallback(() => {
    setPriceMin('');
    setPriceMax('');
  }, []);

  const setSortParam = useCallback((s?: string) => {
    if (s !== undefined) {
      setSortValue(s);
      setCurrentPage(1);
    }
  }, []);

  const setPaginationInfo = useCallback(
    (info: CursorPageInfo | null) => {
      setPageInfo(info);
      const nextCursor = info?.has_next ? info.next_cursor : null;
      if (nextCursor) {
        setPageCursors((prev) =>
          prev[currentPage + 1] === nextCursor
            ? prev
            : { ...prev, [currentPage + 1]: nextCursor }
        );
      }
    },
    [currentPage]
  );

  const pageCursor = currentPage > 1 ? pageCursors[currentPage] : undefined;

  if (currentPage > 1 && pageCursor === undefined) setCurrentPage(1);

  const params = useMemo(() => {
    const minCents =
      priceMin.trim() !== ''
        ? Math.round(Number.parseFloat(priceMin.trim()) * 100)
        : undefined;
    const maxCents =
      priceMax.trim() !== ''
        ? Math.round(Number.parseFloat(priceMax.trim()) * 100)
        : undefined;
    const min_price_cents =
      minCents !== undefined && !Number.isNaN(minCents) && minCents >= 0
        ? minCents
        : undefined;
    const max_price_cents =
      maxCents !== undefined && !Number.isNaN(maxCents) && maxCents >= 0
        ? maxCents
        : undefined;
    return {
      ...(pageCursor !== undefined && { cursor: pageCursor }),
      limit: PARTS_PER_PAGE,
      ...(userId !== undefined && { user_id: userId }),
      ...(selectedCategoryIds.length > 0 && {
        category_ids: selectedCategoryIds,
      }),
      ...(effectiveCarIds.length &&
        !showUniversalParts && { car_ids: effectiveCarIds }),
      ...(showUniversalParts && { universal: true }),
      ...(selectedPartManufacturerIds.length > 0 && {
        part_manufacturer_ids: selectedPartManufacturerIds,
      }),
      ...(searchTerm && { search: searchTerm }),
      ...(sortValue && { sort: sortValue }),
      ...(min_price_cents !== undefined && { min_price_cents }),
      ...(max_price_cents !== undefined && { max_price_cents }),
    };
  }, [
    pageCursor,
    userId,
    selectedCategoryIds,
    effectiveCarIds,
    showUniversalParts,
    selectedPartManufacturerIds,
    searchTerm,
    sortValue,
    priceMin,
    priceMax,
  ]);

  return {
    params,
    currentPage,
    setCurrentPage,
    paginationInfo: pageInfo,
    setPaginationInfo,
    selectedCategoryIds,
    setSelectedCategoryIds,
    selectedPartManufacturerIds,
    setSelectedPartManufacturerIds,
    selectedMake,
    selectedModel,
    selectedGeneration,
    setSelectedGeneration,
    showUniversalParts,
    setShowUniversalParts,
    setSelectedMake,
    setSelectedModel,
    searchTerm,
    setSearchTerm,
    priceMin,
    priceMax,
    setPriceMin,
    setPriceMax,
    sortParam: sortValue,
    setSortParam,
    categories,
    availableMakes,
    availableCars,
    availablePartManufacturers,
    activeCategories,
    uniqueModels,
    generations,
    filterOptions,
    availableCategoryIds,
    availablePartManufacturerIds,
    hasPriceRange,
    hasActiveFilters,
    clearAllFilters,
    clearVehicleFilter,
    clearPriceRange,
    toggleCategory,
    togglePartManufacturer,
    isLoadingMakes,
    isLoadingCars,
    isInitializedFromUrl,
  };
}

/** Page size for parts lists, shared so paging math agrees across callers. */
export const GLOBAL_PARTS_PARTS_PER_PAGE = PARTS_PER_PAGE;
