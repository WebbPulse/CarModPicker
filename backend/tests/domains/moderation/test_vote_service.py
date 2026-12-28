"""Tests for vote service."""

import logging
import os
from typing import Any

import pytest

from app.common.api.schemas.vote import EntityType, VoteCreate, VoteType
from app.common.api.services.vote_service import VoteService
from app.common.db.dynamo.build_lists import BuildList, BuildListRepository
from app.common.db.dynamo.catalog import Part, PartRepository
from app.common.db.dynamo.moderation import Vote, VoteRepository
from app.common.db.dynamo.repository import Page
from app.common.db.dynamo.users import User, UserRepository
from tests.conftest import save_catalog


def get_unique_name(base_name: str) -> str:
    """Generate a unique name for parallel testing."""
    worker_id = os.environ.get("PYTEST_XDIST_WORKER", "main")
    pid = os.getpid()
    return f"{base_name}_{worker_id}_{pid}"


def _create_build_list(user: User, name: str) -> BuildList:
    """Store a build list to vote on.

    Args:
        user: The owner.
        name: A base name, made unique per worker.

    Returns:
        The stored build list.
    """
    return BuildListRepository().create(BuildList(name=get_unique_name(name), description="Test", user_id=user.id))


def _freeze_index(monkeypatch: pytest.MonkeyPatch, votes: list[Vote]) -> None:
    """Make every index read answer `votes`, as an index that has not caught up would.

    Args:
        monkeypatch: Restores the real reads after the test.
        votes: The rows the lagging index still shows.
    """

    def query(*_args: object, **_kwargs: object) -> Page[Vote]:
        """Answer one page of the lagging index."""
        return Page(items=list(votes), next_cursor=None)

    def query_all(*_args: object, **_kwargs: object) -> list[Vote]:
        """Answer the whole lagging index."""
        return list(votes)

    monkeypatch.setattr(VoteRepository, "query", query)
    monkeypatch.setattr(VoteRepository, "query_all", query_all)


class TestVoteUniqueness:
    """One user holds at most one vote per entity, whatever the index shows."""

    def test_repeat_vote_while_the_index_misses_the_row_keeps_one_vote(
        self, db_session: Any, test_user: User, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A repeat vote the index has not caught up with updates the first vote."""
        build_list = _create_build_list(test_user, "lagging_repeat")
        service = VoteService()
        logger = logging.getLogger(__name__)
        _freeze_index(monkeypatch, [])

        first = service.vote_on_entity(
            EntityType.BUILD_LIST, build_list.id, test_user.id, VoteCreate(vote_type=VoteType.UPVOTE), logger
        )
        second = service.vote_on_entity(
            EntityType.BUILD_LIST, build_list.id, test_user.id, VoteCreate(vote_type=VoteType.DOWNVOTE), logger
        )

        assert first.vote is not None
        assert second.vote is not None
        assert second.vote.id == first.vote.id
        stored = [vote for vote in VoteRepository().all_of_type("build_list") if vote.entity_id == build_list.id]
        assert [vote.vote_type for vote in stored] == ["downvote"]

    def test_concurrent_vote_turns_the_losing_create_into_an_update(
        self, db_session: Any, test_user: User, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Two requests that both saw no vote leave one vote with the later choice."""
        build_list = _create_build_list(test_user, "concurrent")
        service = VoteService()
        logger = logging.getLogger(__name__)

        def sees_nothing(*_args: object) -> None:
            """Answer as a request that looked before the other one wrote."""

        monkeypatch.setattr(VoteRepository, "get_user_vote", sees_nothing)
        service.vote_on_entity(
            EntityType.BUILD_LIST, build_list.id, test_user.id, VoteCreate(vote_type=VoteType.UPVOTE), logger
        )
        second = service.vote_on_entity(
            EntityType.BUILD_LIST, build_list.id, test_user.id, VoteCreate(vote_type=VoteType.DOWNVOTE), logger
        )

        assert (second.upvotes, second.downvotes, second.total_votes) == (0, 1, 1)

    def test_remove_right_after_voting_while_the_index_misses_the_row(
        self, db_session: Any, test_user: User, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A vote the index has not caught up with can still be removed."""
        build_list = _create_build_list(test_user, "lagging_remove")
        service = VoteService()
        logger = logging.getLogger(__name__)
        _freeze_index(monkeypatch, [])
        created = service.vote_on_entity(
            EntityType.BUILD_LIST, build_list.id, test_user.id, VoteCreate(vote_type=VoteType.UPVOTE), logger
        )
        assert created.vote is not None

        assert service.remove_vote(EntityType.BUILD_LIST, build_list.id, test_user.id, logger) is not None
        assert VoteRepository().get(created.vote.id) is None

    def test_vote_stored_under_a_random_id_is_updated_and_removed(self, db_session: Any, test_user: User) -> None:
        """A vote written before ids were derived is still found through the index."""
        build_list = _create_build_list(test_user, "legacy")
        service = VoteService()
        logger = logging.getLogger(__name__)
        legacy = VoteRepository().create(
            Vote(user_id=test_user.id, entity_type="build_list", entity_id=build_list.id, vote_type="upvote")
        )

        updated = service.vote_on_entity(
            EntityType.BUILD_LIST, build_list.id, test_user.id, VoteCreate(vote_type=VoteType.DOWNVOTE), logger
        )

        assert updated.vote is not None
        assert updated.vote.id == legacy.id
        assert (updated.upvotes, updated.downvotes) == (0, 1)
        removed = service.remove_vote(EntityType.BUILD_LIST, build_list.id, test_user.id, logger)
        assert removed is not None
        assert removed.total_votes == 0

    def test_vote_ignores_removed_votes_the_index_still_lists(
        self, db_session: Any, test_user: User, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Rows the index has not dropped yet do not stop the user voting again."""
        build_list = _create_build_list(test_user, "ghost")
        service = VoteService()
        logger = logging.getLogger(__name__)
        votes = VoteRepository()
        upvote = VoteCreate(vote_type=VoteType.UPVOTE)
        legacy = votes.create(
            Vote(user_id=test_user.id, entity_type="build_list", entity_id=build_list.id, vote_type="upvote")
        )
        votes.delete(legacy.id)
        service.vote_on_entity(EntityType.BUILD_LIST, build_list.id, test_user.id, upvote, logger)
        derived = votes.get_user_vote("build_list", build_list.id, test_user.id)
        assert derived is not None
        votes.delete(derived.id)
        _freeze_index(monkeypatch, [derived, legacy])

        again = service.vote_on_entity(EntityType.BUILD_LIST, build_list.id, test_user.id, upvote, logger)

        assert again.vote is not None
        assert votes.get(again.vote.id) is not None


class TestVoteService:
    """Test cases for vote service."""

    def test_vote_on_car(self, db_session: Any, test_user: User) -> None:
        """Test voting on a car."""
        from tests.conftest import create_car_orm_in_db

        car = create_car_orm_in_db(
            db_session,
            make="Honda",
            model="Civic",
            generation_name="10th Gen",
            start_year=2016,
            end_year=2021,
        )

        service = VoteService()
        logger = logging.getLogger(__name__)
        vote_data = VoteCreate(vote_type=VoteType.UPVOTE)
        result = service.vote_on_entity(EntityType.CAR_GENERATION, car.id, test_user.id, vote_data, logger)

        assert result.vote is not None
        vote = result.vote
        assert vote.entity_type == "car_generation"
        assert vote.entity_id == car.id
        assert vote.user_id == test_user.id
        assert vote.vote_type == "upvote"
        assert (result.upvotes, result.downvotes, result.total_votes, result.vote_score) == (1, 0, 1, 1)

    def test_vote_on_build_list(self, db_session: Any, test_user: User) -> None:
        """Test voting on a build list."""
        build_list = BuildListRepository().create(
            BuildList(
                name=get_unique_name("test_build_list"),
                description="Test",
                user_id=test_user.id,
            )
        )

        service = VoteService()
        logger = logging.getLogger(__name__)
        vote_data = VoteCreate(vote_type=VoteType.UPVOTE)
        result = service.vote_on_entity(EntityType.BUILD_LIST, build_list.id, test_user.id, vote_data, logger)

        assert result.vote is not None
        vote = result.vote
        assert vote.entity_type == "build_list"
        assert vote.entity_id == build_list.id
        assert vote.user_id == test_user.id
        assert vote.vote_type == "upvote"
        assert (result.upvotes, result.downvotes, result.total_votes, result.vote_score) == (1, 0, 1, 1)

    def test_vote_on_part(self, db_session: Any, test_user: User) -> None:
        """Test voting on a global part."""
        from app.common.db.dynamo.catalog import Category, CategoryRepository

        category = next(iter(CategoryRepository().list_all()), None)
        if not category:
            category = Category(
                name="test_category",
                display_name="Test Category",
                description="A test category",
                is_active=True,
                sort_order=1,
            )
            category = save_catalog(category)

        part = Part(
            name=get_unique_name("test_part"),
            description="Test part",
            user_id=test_user.id,
            category_id=category.id,
        )
        part = save_catalog(part)

        service = VoteService()
        logger = logging.getLogger(__name__)
        vote_data = VoteCreate(vote_type=VoteType.DOWNVOTE)
        result = service.vote_on_entity(EntityType.PART, part.id, test_user.id, vote_data, logger)

        assert result.vote is not None
        vote = result.vote
        assert vote.entity_type == "part"
        assert vote.entity_id == part.id
        assert vote.user_id == test_user.id
        assert vote.vote_type == "downvote"
        assert (result.upvotes, result.downvotes, result.total_votes, result.vote_score) == (0, 1, 1, -1)

        stored = PartRepository().get(part.id)
        assert stored is not None
        assert stored.net_votes == 0

    def test_vote_update_existing(self, db_session: Any, test_user: User) -> None:
        """Test updating an existing vote."""
        build_list = BuildListRepository().create(
            BuildList(
                name=get_unique_name("test_build_list2"),
                description="Test",
                user_id=test_user.id,
            )
        )

        service = VoteService()
        logger = logging.getLogger(__name__)
        vote_data1 = VoteCreate(vote_type=VoteType.UPVOTE)
        first = service.vote_on_entity(EntityType.BUILD_LIST, build_list.id, test_user.id, vote_data1, logger)

        vote_data2 = VoteCreate(vote_type=VoteType.DOWNVOTE)
        second = service.vote_on_entity(EntityType.BUILD_LIST, build_list.id, test_user.id, vote_data2, logger)

        assert first.vote is not None
        assert second.vote is not None
        assert second.vote.id == first.vote.id
        assert second.vote.vote_type == "downvote"
        assert (second.upvotes, second.downvotes, second.total_votes, second.vote_score) == (0, 1, 1, -1)

    def test_remove_vote(self, db_session: Any, test_user: User) -> None:
        """Test removing a vote."""
        build_list = BuildListRepository().create(
            BuildList(
                name=get_unique_name("test_build_list3"),
                description="Test",
                user_id=test_user.id,
            )
        )

        service = VoteService()
        logger = logging.getLogger(__name__)
        vote_data = VoteCreate(vote_type=VoteType.UPVOTE)
        created = service.vote_on_entity(EntityType.BUILD_LIST, build_list.id, test_user.id, vote_data, logger)
        assert created.vote is not None

        result = service.remove_vote(EntityType.BUILD_LIST, build_list.id, test_user.id, logger)

        assert result is not None
        assert result.vote is None
        assert (result.upvotes, result.downvotes, result.total_votes, result.vote_score) == (0, 0, 0, 0)

        db_vote = VoteRepository().get(created.vote.id)
        assert db_vote is None

    def test_remove_vote_not_exists(self, db_session: Any, test_user: User) -> None:
        """Test removing a vote that doesn't exist."""
        build_list = BuildListRepository().create(
            BuildList(
                name=get_unique_name("test_build_list4"),
                description="Test",
                user_id=test_user.id,
            )
        )

        service = VoteService()
        logger = logging.getLogger(__name__)
        result = service.remove_vote(EntityType.BUILD_LIST, build_list.id, test_user.id, logger)

        assert result is None

    def test_get_vote_summary(self, db_session: Any, test_user: User) -> None:
        """Test getting vote summary."""
        build_list = BuildListRepository().create(
            BuildList(
                name=get_unique_name("test_build_list5"),
                description="Test",
                user_id=test_user.id,
            )
        )

        user2 = User(
            username=get_unique_name("user2"),
            email=f"{get_unique_name('user2')}@example.com",
            email_verified=True,
            disabled=False,
        )
        user3 = User(
            username=get_unique_name("user3"),
            email=f"{get_unique_name('user3')}@example.com",
            email_verified=True,
            disabled=False,
        )
        user2 = UserRepository().create_user(user2)
        user3 = UserRepository().create_user(user3)

        service = VoteService()
        logger = logging.getLogger(__name__)

        vote_data_up = VoteCreate(vote_type=VoteType.UPVOTE)
        service.vote_on_entity(EntityType.BUILD_LIST, build_list.id, test_user.id, vote_data_up, logger)
        service.vote_on_entity(EntityType.BUILD_LIST, build_list.id, user2.id, vote_data_up, logger)

        vote_data_down = VoteCreate(vote_type=VoteType.DOWNVOTE)
        service.vote_on_entity(EntityType.BUILD_LIST, build_list.id, user3.id, vote_data_down, logger)

        summary = service.get_vote_summary(EntityType.BUILD_LIST, build_list.id)

        assert summary.entity_id == build_list.id
        assert summary.entity_type == "build_list"
        assert summary.upvotes == 2
        assert summary.downvotes == 1
        assert summary.total_votes == 3
        assert summary.vote_score == 1

    def test_get_vote_summary_with_user_vote(self, db_session: Any, test_user: User) -> None:
        """Test getting vote summary with user's vote."""
        build_list = BuildListRepository().create(
            BuildList(
                name=get_unique_name("test_build_list6"),
                description="Test",
                user_id=test_user.id,
            )
        )

        service = VoteService()
        logger = logging.getLogger(__name__)
        vote_data = VoteCreate(vote_type=VoteType.UPVOTE)
        service.vote_on_entity(EntityType.BUILD_LIST, build_list.id, test_user.id, vote_data, logger)

        summary = service.get_vote_summary(EntityType.BUILD_LIST, build_list.id, user_id=test_user.id)

        assert summary.user_vote == "upvote"

    def test_get_vote_summary_no_user_vote(self, db_session: Any, test_user: User) -> None:
        """Test getting vote summary when user hasn't voted."""
        build_list = BuildListRepository().create(
            BuildList(
                name=get_unique_name("test_build_list7"),
                description="Test",
                user_id=test_user.id,
            )
        )

        service = VoteService()
        summary = service.get_vote_summary(EntityType.BUILD_LIST, build_list.id)

        assert summary.user_vote is None

    def test_get_flagged_entities(self, db_session: Any, test_user: User) -> None:
        """Test getting flagged entities."""

        UserRepository().create_user(
            User(
                username=get_unique_name("user4"),
                email=f"{get_unique_name('user4')}@example.com",
                email_verified=True,
                disabled=False,
            )
        )

        build_list = BuildListRepository().create(
            BuildList(
                name=get_unique_name("flagged_build_list"),
                description="Test",
                user_id=test_user.id,
            )
        )

        service = VoteService()
        logger = logging.getLogger(__name__)

        vote_data_down = VoteCreate(vote_type=VoteType.DOWNVOTE)
        vote_data_up = VoteCreate(vote_type=VoteType.UPVOTE)

        users = []
        for i in range(7):
            user = User(
                username=get_unique_name(f"voter{i}"),
                email=f"{get_unique_name(f'voter{i}')}@example.com",
                email_verified=True,
                disabled=False,
            )
            users.append(UserRepository().create_user(user))

        for i in range(5):
            service.vote_on_entity(EntityType.BUILD_LIST, build_list.id, users[i].id, vote_data_down, logger)

        for i in range(5, 7):
            service.vote_on_entity(EntityType.BUILD_LIST, build_list.id, users[i].id, vote_data_up, logger)

        flagged = service.get_flagged_entities(EntityType.BUILD_LIST, limit=10)

        assert isinstance(flagged, list)
        flagged_ids = [f.entity_id for f in flagged]
        assert build_list.id in flagged_ids
