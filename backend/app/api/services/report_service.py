import logging
from typing import Optional, Union
from uuid import UUID

from fastapi import HTTPException, status

from app.api.dependencies.repositories import Repositories, get_repositories
from app.api.schemas.pagination import CursorPage
from app.api.schemas.report import EntityType, ReportCreate, ReportRead, ReportWithDetails
from app.api.utils.cursor_pagination import paginate_in_memory
from app.db.dynamo import search
from app.db.dynamo.builds import BuildList, Report
from app.db.dynamo.catalog import Part
from app.db.dynamo.models import utc_now

ReportableEntity = Union[BuildList, Part]

PENDING = "pending"


def _newest_first(report: Report) -> str:
    return search.datetime_key(report.created_at, descending=True)


class ReportService:
    def __init__(self, repos: Optional[Repositories] = None) -> None:
        self.repos = repos or get_repositories()

    def _find_entity(self, entity_type: str, entity_id: UUID) -> Optional[ReportableEntity]:
        if entity_type == EntityType.BUILD_LIST.value:
            return self.repos.build_lists.get(str(entity_id))
        if entity_type == EntityType.PART.value:
            return self.repos.parts.get(str(entity_id))
        return None

    def _get_or_404(self, report_id: UUID) -> Report:
        report = self.repos.reports.get(str(report_id))
        if report is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")
        return report

    def _filter(self, reports: list[Report], entity_type: Optional[EntityType]) -> list[Report]:
        if entity_type is None:
            return reports
        return [report for report in reports if report.entity_type == entity_type.value]

    def _list(self, entity_type: Optional[EntityType], status_filter: Optional[str]) -> list[Report]:
        if status_filter is not None:
            reports = self.repos.reports.list_by_status(status_filter)
        else:
            reports = self.repos.reports.list_all()
        return sorted(self._filter(reports, entity_type), key=lambda report: (_newest_first(report), str(report.id)))

    def create_report(
        self,
        entity_type: EntityType,
        entity_id: UUID,
        user_id: UUID,
        report_data: ReportCreate,
        logger: logging.Logger,
    ) -> Report:
        entity = self._find_entity(entity_type.value, entity_id)
        if entity is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=f"{entity_type.value.title()} not found"
            )
        if entity.user_id == user_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=f"You cannot report your own {entity_type.value}"
            )
        existing = self.repos.reports.list_for_user_and_entity(entity_type.value, entity_id, user_id)
        if any(report.status == PENDING for report in existing):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="You have already reported this entity"
            )
        report = self.repos.reports.create(
            Report(
                user_id=user_id,
                entity_type=entity_type.value,
                entity_id=entity_id,
                reason=report_data.reason.value,
                description=report_data.description,
            )
        )
        logger.info(f"Report created: user {user_id} reported {entity_type.value} {entity_id} for {report.reason}")
        return report

    def get_reports(
        self,
        entity_type: Optional[EntityType] = None,
        status_filter: Optional[str] = None,
        logger: Optional[logging.Logger] = None,
    ) -> list[Report]:
        reports = self._list(entity_type, status_filter)
        if logger:
            logger.info(f"Retrieved {len(reports)} reports")
        return reports

    def page_reports(
        self,
        entity_type: Optional[EntityType],
        status_filter: Optional[str],
        *,
        limit: int,
        cursor: Optional[str],
    ) -> CursorPage[ReportRead]:
        return paginate_in_memory(
            self._list(entity_type, status_filter),
            limit=limit,
            cursor=cursor,
            sort_key=_newest_first,
            item_id=lambda report: str(report.id),
            transform=ReportRead.model_validate,
        )

    def page_reports_with_details(
        self,
        entity_type: Optional[EntityType],
        status_filter: Optional[str],
        *,
        limit: int,
        cursor: Optional[str],
    ) -> CursorPage[ReportWithDetails]:
        reports = self._list(entity_type, status_filter)
        page = paginate_in_memory(
            reports,
            limit=limit,
            cursor=cursor,
            sort_key=_newest_first,
            item_id=lambda report: str(report.id),
            transform=lambda report: report,
        )
        return CursorPage(
            items=self.with_details(page.items),
            next_cursor=page.next_cursor,
            has_next=page.has_next,
        )

    def get_reports_with_details(
        self,
        entity_type: Optional[EntityType] = None,
        status_filter: Optional[str] = None,
        logger: Optional[logging.Logger] = None,
    ) -> list[ReportWithDetails]:
        return self.with_details(self.get_reports(entity_type, status_filter, logger))

    def get_user_reports(
        self,
        user_id: UUID,
        status_filter: Optional[str] = None,
        logger: Optional[logging.Logger] = None,
    ) -> list[Report]:
        reports = self.repos.reports.list_by_user(user_id)
        if status_filter is not None:
            reports = [report for report in reports if report.status == status_filter]
        reports.sort(key=lambda report: (_newest_first(report), str(report.id)))
        if logger:
            logger.info(f"Retrieved {len(reports)} reports for user {user_id}")
        return reports

    def page_user_reports(
        self, user_id: UUID, status_filter: Optional[str], *, limit: int, cursor: Optional[str]
    ) -> CursorPage[ReportRead]:
        return paginate_in_memory(
            self.get_user_reports(user_id, status_filter),
            limit=limit,
            cursor=cursor,
            sort_key=_newest_first,
            item_id=lambda report: str(report.id),
            transform=ReportRead.model_validate,
        )

    def update_report(
        self,
        report_id: UUID,
        status_value: str,
        admin_notes: Optional[str] = None,
        reviewer_id: Optional[UUID] = None,
        logger: Optional[logging.Logger] = None,
    ) -> Report:
        self._get_or_404(report_id)
        report = self.repos.reports.update(
            str(report_id),
            status=status_value,
            admin_notes=admin_notes,
            reviewed_by=reviewer_id,
            reviewed_at=utc_now(),
        )
        if logger:
            logger.info(f"Report {report_id} updated to status {status_value} by {reviewer_id}")
        return report

    def delete_report(self, report_id: UUID, logger: Optional[logging.Logger] = None) -> None:
        report = self._get_or_404(report_id)
        self.repos.reports.delete(str(report.id))
        if logger:
            logger.info(f"Report {report_id} deleted")

    def get_report_by_id(
        self,
        report_id: UUID,
        current_user_id: UUID,
        is_admin: bool = False,
        logger: Optional[logging.Logger] = None,
    ) -> Optional[ReportWithDetails]:
        report = self.repos.reports.get(str(report_id))
        if report is None:
            return None
        if not is_admin and report.user_id != current_user_id:
            if logger:
                logger.warning(f"User {current_user_id} attempted to access report {report_id} they do not own")
            return None
        return self.with_details([report])[0]

    def _entity_details(self, entity_type: str, entity_id: UUID) -> dict[str, Optional[str]]:
        entity = self._find_entity(entity_type, entity_id)
        if entity is None:
            return {"name": f"Unknown {entity_type}", "description": None}
        return {"name": entity.name, "description": entity.description}

    def with_details(self, reports: list[Report]) -> list[ReportWithDetails]:
        if not reports:
            return []
        user_ids = [report.user_id for report in reports]
        user_ids.extend(report.reviewed_by for report in reports if report.reviewed_by is not None)
        users = self.repos.users.get_many(user_ids)
        detailed: list[ReportWithDetails] = []
        for report in reports:
            reporter = users.get(report.user_id)
            reviewer = users.get(report.reviewed_by) if report.reviewed_by is not None else None
            entity = self._entity_details(report.entity_type, report.entity_id)
            detailed.append(
                ReportWithDetails(
                    **ReportRead.model_validate(report).model_dump(),
                    reporter_username=reporter.username if reporter else "Unknown",
                    entity_name=entity["name"] or "",
                    entity_description=entity["description"],
                    reviewer_username=reviewer.username if reviewer else None,
                )
            )
        return detailed
