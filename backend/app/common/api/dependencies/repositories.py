"""CarModPicker's repositories, served through the shared `webbpulse.dynamodb.bundle`.

The product supplies only its name-to-spec map, `REPOSITORY_SPECS`, and the typed
bundle that names each repository's class. Building, scoping, the read-only guard and
the per-application binding all come from the package.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated

from fastapi import Depends
from webbpulse.dynamodb.bundle import RepositoryBundle, RepositoryRegistry

from app.common.db.dynamo.registry import REPOSITORY_SPECS

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.common.db.dynamo.app_settings import AppSettingsRepository
    from app.common.db.dynamo.bug_reports import BugReportRepository
    from app.common.db.dynamo.build_lists import (
        BuildListLaborEstimateRepository,
        BuildListPartRepository,
        BuildListPhaseRepository,
        BuildListRepository,
    )
    from app.common.db.dynamo.build_logs import BuildLogPostRepository, BuildLogRepository
    from app.common.db.dynamo.catalog import (
        CarGenerationRepository,
        CarMakeRepository,
        CarModelRepository,
        CategoryRepository,
        PartCarRepository,
        PartListingRepository,
        PartManufacturerRepository,
        PartPriceHistoryRepository,
        PartRepository,
        RetailerRepository,
    )
    from app.common.db.dynamo.image_source_mappings import ImageSourceMappingRepository
    from app.common.db.dynamo.moderation import ReportRepository, VoteRepository
    from app.common.db.dynamo.part_price_alerts import PartPriceAlertRepository
    from app.common.db.dynamo.users import (
        OAuthAccountRepository,
        UserRepository,
        WebAuthnCredentialRepository,
    )


class Repositories(RepositoryBundle):
    """The shared bundle, annotated with the class behind each of CarModPicker's names.

    Attribute access is the whole interface: `repos.users.get(...)`.
    """

    __slots__ = ()

    if TYPE_CHECKING:  # pragma: no cover - typing only
        users: UserRepository
        oauth_accounts: OAuthAccountRepository
        webauthn_credentials: WebAuthnCredentialRepository
        car_makes: CarMakeRepository
        car_models: CarModelRepository
        car_generations: CarGenerationRepository
        categories: CategoryRepository
        part_manufacturers: PartManufacturerRepository
        retailers: RetailerRepository
        parts: PartRepository
        part_cars: PartCarRepository
        part_listings: PartListingRepository
        part_price_history: PartPriceHistoryRepository
        build_lists: BuildListRepository
        build_list_parts: BuildListPartRepository
        build_list_phases: BuildListPhaseRepository
        build_list_labor_estimates: BuildListLaborEstimateRepository
        build_logs: BuildLogRepository
        build_log_posts: BuildLogPostRepository
        votes: VoteRepository
        reports: ReportRepository
        bug_reports: BugReportRepository
        app_settings: AppSettingsRepository
        part_price_alerts: PartPriceAlertRepository
        image_source_mappings: ImageSourceMappingRepository


REPOSITORY_REGISTRY: RepositoryRegistry = RepositoryRegistry(
    REPOSITORY_SPECS,
    hint=(
        "Either the route belongs to another domain, or its domain needs the repository "
        "added to its `repositories` tuple in app/common/composition/domains.py and the "
        "matching IAM grant in Terraform."
    ),
    bundle_type=Repositories,
)


def as_repositories(bundle: RepositoryBundle) -> Repositories:
    """Narrow a bundle the registry built to CarModPicker's annotated type.

    Args:
        bundle: A bundle from `REPOSITORY_REGISTRY`.

    Returns:
        The same bundle, typed as `Repositories`.

    Raises:
        TypeError: The bundle came from a registry with another bundle type.
    """
    if not isinstance(bundle, Repositories):
        msg = f"Expected a Repositories bundle, got {type(bundle).__name__}"
        raise TypeError(msg)
    return bundle


def get_repositories() -> Repositories:
    """The process default bundle, carrying every repository and building each on first use.

    Routes take it as `RepositoriesDep`. An application built by a domain
    entrypoint overrides it through `bind_repositories(..., dependency=get_repositories)`,
    so a request resolves to that application's own scoped bundle instead.

    Returns:
        The memoised default bundle.
    """
    return as_repositories(REPOSITORY_REGISTRY.default_bundle())


RepositoriesDep = Annotated[Repositories, Depends(get_repositories)]


__all__ = [
    "REPOSITORY_REGISTRY",
    "Repositories",
    "RepositoriesDep",
    "as_repositories",
    "get_repositories",
]
