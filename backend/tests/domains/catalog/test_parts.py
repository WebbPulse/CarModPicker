"""Covers the part endpoints and the part listing routes hanging off them."""

import os
import uuid
from functools import partial
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.common.core.config import settings
from app.common.db.dynamo import search as dynamo_search
from app.common.db.dynamo.catalog import Category, PartManufacturer, Retailer
from app.common.db.dynamo.users import User, UserRepository
from tests.conftest import INVALID_UUID_STR, auth_headers, auth_headers_for, login_user, save_catalog


def get_unique_name(base_name: str) -> str:
    """Generate a unique name for parallel testing."""
    worker_id = os.environ.get("PYTEST_XDIST_WORKER", "main")
    pid = os.getpid()
    return f"{base_name}_{worker_id}_{pid}"


def get_auth_token_and_headers(client: TestClient, username: str, password: str = "testpassword") -> dict[str, str]:
    """Login and return Authorization headers with Bearer token."""
    token = login_user(client, username)
    return auth_headers(token)


class TestParts:
    """Test cases for global parts endpoints."""

    def test_create_part_success(
        self, client: TestClient, test_user: User, test_category: Category, test_part_manufacturer: PartManufacturer
    ) -> None:
        """Test successful creation of a global part."""
        token = login_user(client, test_user.username)
        headers = auth_headers(token)

        part_data = {
            "name": get_unique_name("test_part"),
            "description": "A test part description",
            "category_id": str(test_category.id),
            "part_manufacturer_id": str(test_part_manufacturer.id),
            "image_urls": ["https://example.com/image.jpg"],
        }
        response = client.post(f"{settings.API_STR}/parts/", json=part_data, headers=headers)
        assert response.status_code == 200

        data = response.json()
        assert data["name"] == part_data["name"]
        assert data["description"] == part_data["description"]
        assert data["category_id"] == str(test_category.id)
        assert data["user_id"] == str(test_user.id)
        assert "id" in data
        assert "created_at" in data
        assert "updated_at" in data

    def test_create_part_unauthorized(
        self, client: TestClient, test_category: Category, test_part_manufacturer: PartManufacturer
    ) -> None:
        """Test creating a global part without authentication."""
        part_data = {
            "name": get_unique_name("test_part"),
            "description": "A test part description",
            "category_id": str(test_category.id),
            "part_manufacturer_id": str(test_part_manufacturer.id),
        }
        response = client.post(f"{settings.API_STR}/parts/", json=part_data)
        assert response.status_code == 401

    def test_get_parts_list(
        self, client: TestClient, test_user: User, test_category: Category, test_part_manufacturer: PartManufacturer
    ) -> None:
        """Test retrieving list of global parts."""
        token = login_user(client, test_user.username)
        headers = auth_headers(token)

        part_data = {
            "name": get_unique_name("test_part"),
            "description": "A test part description",
            "category_id": str(test_category.id),
            "part_manufacturer_id": str(test_part_manufacturer.id),
        }
        response = client.post(f"{settings.API_STR}/parts/", json=part_data, headers=headers)
        assert response.status_code == 200

        response = client.get(f"{settings.API_STR}/parts/", headers=headers)
        assert response.status_code == 200

        data: list[Any] = response.json()["items"]
        assert isinstance(data, list)
        assert len(data) >= 1

    def test_get_parts_with_pagination(
        self, client: TestClient, test_user: User, test_category: Category, test_part_manufacturer: PartManufacturer
    ) -> None:
        """Test pagination for global parts list."""
        headers = get_auth_token_and_headers(client, test_user.username)

        for i in range(3):
            part_data = {
                "name": get_unique_name(f"test_part_{i}"),
                "description": f"Test part {i}",
                "category_id": str(test_category.id),
                "part_manufacturer_id": str(test_part_manufacturer.id),
            }
            response = client.post(f"{settings.API_STR}/parts/", json=part_data, headers=headers)
            assert response.status_code == 200

        response = client.get(f"{settings.API_STR}/parts/?limit=2", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert len(data["items"]) == 2
        assert data["has_next"] is True
        assert data["next_cursor"]
        assert data["total"] >= 3
        assert data["total_is_lower_bound"] is False

    def test_my_parts_total_counts_every_match(
        self, client: TestClient, test_user: User, test_category: Category, test_part_manufacturer: PartManufacturer
    ) -> None:
        """The first page of a user's parts totals all of them, and later pages leave the total out."""
        headers = get_auth_token_and_headers(client, test_user.username)
        for i in range(3):
            body = {
                "name": get_unique_name(f"mine_{i}"),
                "description": "A part",
                "category_id": str(test_category.id),
                "part_manufacturer_id": str(test_part_manufacturer.id),
            }
            assert client.post(f"{settings.API_STR}/parts/", json=body, headers=headers).status_code == 200

        url = f"{settings.API_STR}/parts/with-votes?user_id={test_user.id}&limit=2"
        first = client.get(url, headers=headers).json()
        second = client.get(f"{url}&cursor={first['next_cursor']}", headers=headers).json()

        assert (len(first["items"]), first["total"], first["total_is_lower_bound"]) == (2, 3, False)
        assert (len(second["items"]), second["total"], second["next_cursor"]) == (1, None, None)

    def test_parts_total_is_a_lower_bound_when_the_scan_is_cut_short(
        self,
        client: TestClient,
        test_user: User,
        test_category: Category,
        test_part_manufacturer: PartManufacturer,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """An unindexed parts list whose scan stops at its page limit answers a floor."""
        headers = get_auth_token_and_headers(client, test_user.username)
        for i in range(3):
            body = {
                "name": get_unique_name(f"floor_{i}"),
                "description": "A part",
                "category_id": str(test_category.id),
                "part_manufacturer_id": str(test_part_manufacturer.id),
            }
            assert client.post(f"{settings.API_STR}/parts/", json=body, headers=headers).status_code == 200
        monkeypatch.setattr(
            dynamo_search, "scan_matching", partial(dynamo_search.scan_matching, page_limit=1, page_size=2)
        )

        for path in ("/parts/", "/parts/with-votes"):
            data = client.get(f"{settings.API_STR}{path}", headers=headers).json()
            assert data["total_is_lower_bound"] is True
            assert data["total"] == len(data["items"])

    def test_get_parts_with_category_filter(
        self, client: TestClient, test_user: User, test_category: Category, test_part_manufacturer: PartManufacturer
    ) -> None:
        """Test filtering global parts by category."""
        headers = get_auth_token_and_headers(client, test_user.username)

        part_data = {
            "name": get_unique_name("test_part"),
            "description": "A test part description",
            "category_id": str(test_category.id),
            "part_manufacturer_id": str(test_part_manufacturer.id),
        }
        response = client.post(f"{settings.API_STR}/parts/", json=part_data, headers=headers)
        assert response.status_code == 200

        response = client.get(f"{settings.API_STR}/parts/?category_id={test_category.id}", headers=headers)
        assert response.status_code == 200
        data: list[Any] = response.json()["items"]
        assert isinstance(data, list)
        part: Any
        for part in data:
            assert part["category_id"] == str(test_category.id)

    def test_get_parts_with_search(
        self, client: TestClient, test_user: User, test_category: Category, test_part_manufacturer: PartManufacturer
    ) -> None:
        """Test searching global parts."""
        headers = get_auth_token_and_headers(client, test_user.username)

        unique_name = get_unique_name("searchable_part")
        part_data = {
            "name": unique_name,
            "description": "A searchable part description",
            "category_id": str(test_category.id),
            "part_manufacturer_id": str(test_part_manufacturer.id),
        }
        response = client.post(f"{settings.API_STR}/parts/", json=part_data, headers=headers)
        assert response.status_code == 200

        response = client.get(f"{settings.API_STR}/parts/?search={unique_name}", headers=headers)
        assert response.status_code == 200
        data: list[Any] = response.json()["items"]
        assert isinstance(data, list)
        assert len(data) >= 1
        assert any(unique_name in part["name"] for part in data)  # type: ignore[misc]

    def test_get_part_by_id(
        self, client: TestClient, test_user: User, test_category: Category, test_part_manufacturer: PartManufacturer
    ) -> None:
        """Test retrieving a specific global part by ID."""
        headers = get_auth_token_and_headers(client, test_user.username)

        part_data = {
            "name": get_unique_name("test_part"),
            "description": "A test part description",
            "category_id": str(test_category.id),
            "part_manufacturer_id": str(test_part_manufacturer.id),
        }
        response = client.post(f"{settings.API_STR}/parts/", json=part_data, headers=headers)
        assert response.status_code == 200
        created_part = response.json()

        response = client.get(f"{settings.API_STR}/parts/{created_part['id']}", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["id"] == created_part["id"]
        assert data["name"] == created_part["name"]

    def test_get_part_not_found(self, client: TestClient) -> None:
        """Test retrieving a non-existent global part."""
        response = client.get(f"{settings.API_STR}/parts/{INVALID_UUID_STR}")
        assert response.status_code == 404

    def test_update_part_success(
        self, client: TestClient, test_user: User, test_category: Category, test_part_manufacturer: PartManufacturer
    ) -> None:
        """Test successful update of a global part."""
        headers = get_auth_token_and_headers(client, test_user.username)

        part_data = {
            "name": get_unique_name("test_part"),
            "description": "A test part description",
            "category_id": str(test_category.id),
            "part_manufacturer_id": str(test_part_manufacturer.id),
        }
        response = client.post(f"{settings.API_STR}/parts/", json=part_data, headers=headers)
        assert response.status_code == 200
        created_part = response.json()

        update_data = {
            "name": get_unique_name("updated_part"),
            "description": "Updated description",
            "part_manufacturer_id": str(test_part_manufacturer.id),
        }
        response = client.put(f"{settings.API_STR}/parts/{created_part['id']}", json=update_data, headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["name"] == update_data["name"]
        assert data["description"] == update_data["description"]

    def test_update_part_unauthorized(
        self, client: TestClient, test_user: User, test_category: Category, test_part_manufacturer: PartManufacturer
    ) -> None:
        """Test updating a global part without proper authorization."""
        headers = get_auth_token_and_headers(client, test_user.username)

        part_data = {
            "name": get_unique_name("test_part"),
            "description": "A test part description",
            "category_id": str(test_category.id),
            "part_manufacturer_id": str(test_part_manufacturer.id),
        }
        response = client.post(f"{settings.API_STR}/parts/", json=part_data, headers=headers)
        assert response.status_code == 200
        created_part = response.json()

        update_data = {"name": "unauthorized_update"}
        response = client.put(f"{settings.API_STR}/parts/{created_part['id']}", json=update_data)
        assert response.status_code == 401

    def test_delete_part_success(
        self, client: TestClient, test_user: User, test_category: Category, test_part_manufacturer: PartManufacturer
    ) -> None:
        """Test successful deletion of a global part."""
        headers = get_auth_token_and_headers(client, test_user.username)

        part_data = {
            "name": get_unique_name("test_part"),
            "description": "A test part description",
            "category_id": str(test_category.id),
            "part_manufacturer_id": str(test_part_manufacturer.id),
        }
        response = client.post(f"{settings.API_STR}/parts/", json=part_data, headers=headers)
        assert response.status_code == 200
        created_part = response.json()

        response = client.delete(f"{settings.API_STR}/parts/{created_part['id']}", headers=headers)
        assert response.status_code == 200

        response = client.get(f"{settings.API_STR}/parts/{created_part['id']}", headers=headers)
        assert response.status_code == 404

    def test_delete_part_unauthorized(
        self, client: TestClient, test_user: User, test_category: Category, test_part_manufacturer: PartManufacturer
    ) -> None:
        """Test deleting a global part without proper authorization."""
        headers = get_auth_token_and_headers(client, test_user.username)

        part_data = {
            "name": get_unique_name("test_part"),
            "description": "A test part description",
            "category_id": str(test_category.id),
            "part_manufacturer_id": str(test_part_manufacturer.id),
        }
        response = client.post(f"{settings.API_STR}/parts/", json=part_data, headers=headers)
        assert response.status_code == 200
        created_part = response.json()

        response = client.delete(f"{settings.API_STR}/parts/{created_part['id']}")
        assert response.status_code == 401

    def test_get_parts_with_votes(
        self, client: TestClient, test_user: User, test_category: Category, test_part_manufacturer: PartManufacturer
    ) -> None:
        """Test retrieving global parts with vote data."""
        headers = get_auth_token_and_headers(client, test_user.username)

        part_data = {
            "name": get_unique_name("test_part"),
            "description": "A test part description",
            "category_id": str(test_category.id),
            "part_manufacturer_id": str(test_part_manufacturer.id),
        }
        response = client.post(f"{settings.API_STR}/parts/", json=part_data, headers=headers)
        assert response.status_code == 200

        response = client.get(f"{settings.API_STR}/parts/with-votes", headers=headers)
        assert response.status_code == 200
        result: dict[str, Any] = response.json()
        assert isinstance(result, dict)
        assert "items" in result
        assert "has_next" in result
        data: list[Any] = result["items"]
        assert isinstance(data, list)
        if len(data) > 0:
            part: Any = data[0]
            assert "upvotes" in part
            assert "downvotes" in part
            assert "user_vote" in part

    def test_get_parts_with_votes_universal_filter(
        self, client: TestClient, test_user: User, test_category: Category, test_part_manufacturer: PartManufacturer
    ) -> None:
        """Test that universal=true returns only parts with is_universal=True."""
        headers = get_auth_token_and_headers(client, test_user.username)

        universal_data = {
            "name": get_unique_name("universal_part"),
            "description": "Universal part",
            "category_id": str(test_category.id),
            "part_manufacturer_id": str(test_part_manufacturer.id),
            "is_universal": True,
        }
        r1 = client.post(f"{settings.API_STR}/parts/", json=universal_data, headers=headers)
        assert r1.status_code == 200
        universal_id = r1.json()["id"]

        non_universal_data = {
            "name": get_unique_name("car_specific_part"),
            "description": "Car-specific part",
            "category_id": str(test_category.id),
            "part_manufacturer_id": str(test_part_manufacturer.id),
            "is_universal": False,
        }
        r2 = client.post(f"{settings.API_STR}/parts/", json=non_universal_data, headers=headers)
        assert r2.status_code == 200
        non_universal_id = r2.json()["id"]

        response = client.get(f"{settings.API_STR}/parts/with-votes", headers=headers)
        assert response.status_code == 200
        all_data = response.json()["items"]
        all_ids = {p["id"] for p in all_data}
        assert universal_id in all_ids
        assert non_universal_id in all_ids

        response = client.get(f"{settings.API_STR}/parts/with-votes?universal=true", headers=headers)
        assert response.status_code == 200
        result = response.json()
        universal_only = result["items"]
        universal_only_ids = {p["id"] for p in universal_only}
        assert universal_id in universal_only_ids
        assert non_universal_id not in universal_only_ids
        assert all(p["is_universal"] for p in universal_only)

    def test_create_part_with_invalid_price_cents(
        self, client: TestClient, test_user: Any, test_category: Any, test_part_manufacturer: PartManufacturer
    ) -> None:
        """Test that creating a global part with invalid price_cents (for retailer listing) fails validation."""
        headers = get_auth_token_and_headers(client, test_user.username)

        part_data = {
            "name": "Test Part with Invalid Price Cents",
            "description": "A test part",
            "category_id": str(test_category.id),
            "part_manufacturer_id": str(test_part_manufacturer.id),
            "price_cents": 2147483648,
        }
        response = client.post(f"{settings.API_STR}/parts/", json=part_data, headers=headers)
        assert response.status_code == 422
        error_detail = response.json()["details"][0]
        assert error_detail["type"] == "less_than_equal"
        assert "price_cents" in error_detail["field"]

        part_data["price_cents"] = -1
        response = client.post(f"{settings.API_STR}/parts/", json=part_data, headers=headers)
        assert response.status_code == 422
        error_detail = response.json()["details"][0]
        assert error_detail["type"] == "greater_than_equal"
        assert "price_cents" in error_detail["field"]

    def test_get_parts_by_category_success(
        self, client: TestClient, test_user: User, test_category: Category, test_part_manufacturer: PartManufacturer
    ) -> None:
        """Test retrieving global parts by category."""
        headers = get_auth_token_and_headers(client, test_user.username)

        part_names = [get_unique_name(f"test_part_{i}") for i in range(3)]
        created_parts = []
        for part_name in part_names:
            part_data = {
                "name": part_name,
                "description": "A test part description",
                "category_id": str(test_category.id),
                "part_manufacturer_id": str(test_part_manufacturer.id),
            }
            response = client.post(f"{settings.API_STR}/parts/", json=part_data, headers=headers)
            assert response.status_code == 200
            created_parts.append(response.json())

        response = client.get(f"{settings.API_STR}/parts/category/{test_category.id}")
        assert response.status_code == 200

        data = response.json()["items"]
        assert isinstance(data, list)
        assert len(data) >= len(created_parts)

        for part in data:
            assert part["category_id"] == str(test_category.id)

        part_ids = {part["id"] for part in data}
        created_part_ids = {part["id"] for part in created_parts}
        assert created_part_ids.issubset(part_ids)

    def test_get_parts_by_category_with_pagination(
        self, client: TestClient, test_user: User, test_category: Category, test_part_manufacturer: PartManufacturer
    ) -> None:
        """Test pagination for global parts by category."""
        headers = get_auth_token_and_headers(client, test_user.username)

        for i in range(5):
            part_data = {
                "name": get_unique_name(f"test_part_{i}"),
                "description": "A test part description",
                "category_id": str(test_category.id),
                "part_manufacturer_id": str(test_part_manufacturer.id),
            }
            response = client.post(f"{settings.API_STR}/parts/", json=part_data, headers=headers)
            assert response.status_code == 200

        response = client.get(f"{settings.API_STR}/parts/category/{test_category.id}?limit=2")
        assert response.status_code == 200
        first_body = response.json()
        first_page = first_body["items"]
        assert isinstance(first_page, list)
        assert len(first_page) == 2
        assert first_body["has_next"] is True

        response = client.get(
            f"{settings.API_STR}/parts/category/{test_category.id}?limit=2&cursor={first_body['next_cursor']}"
        )
        assert response.status_code == 200
        second_page = response.json()["items"]
        assert isinstance(second_page, list)
        assert len(second_page) == 2

        first_page_ids = {part["id"] for part in first_page}
        second_page_ids = {part["id"] for part in second_page}
        assert first_page_ids.isdisjoint(second_page_ids)

    def test_get_parts_by_category_not_found(self, client: TestClient) -> None:
        """Test retrieving global parts for a non-existent category."""
        response = client.get(f"{settings.API_STR}/parts/category/{INVALID_UUID_STR}")
        assert response.status_code == 200
        data = response.json()["items"]
        assert isinstance(data, list)
        assert len(data) == 0

    def test_get_parts_by_category_public_endpoint(
        self, client: TestClient, test_user: User, test_category: Category, test_part_manufacturer: PartManufacturer
    ) -> None:
        """Test that getting global parts by category works without authentication."""
        headers = get_auth_token_and_headers(client, test_user.username)

        part_data = {
            "name": get_unique_name("test_part"),
            "description": "A test part description",
            "category_id": str(test_category.id),
            "part_manufacturer_id": str(test_part_manufacturer.id),
        }
        response = client.post(f"{settings.API_STR}/parts/", json=part_data, headers=headers)
        assert response.status_code == 200

        response = client.get(f"{settings.API_STR}/parts/category/{test_category.id}")
        assert response.status_code == 200
        data = response.json()["items"]
        assert isinstance(data, list)

    def test_count_parts_by_user_success(
        self, client: TestClient, test_user: User, test_category: Category, test_part_manufacturer: PartManufacturer
    ) -> None:
        """Test counting global parts created by a specific user."""
        headers = get_auth_token_and_headers(client, test_user.username)

        response = client.get(f"{settings.API_STR}/parts/user/{test_user.id}/count")
        assert response.status_code == 200
        initial_data = response.json()
        assert "count" in initial_data
        initial_count = initial_data["count"]
        assert isinstance(initial_count, int)
        assert initial_count >= 0

        part_data = {
            "name": get_unique_name("test_part"),
            "description": "A test part description",
            "category_id": str(test_category.id),
            "part_manufacturer_id": str(test_part_manufacturer.id),
        }
        response = client.post(f"{settings.API_STR}/parts/", json=part_data, headers=headers)
        assert response.status_code == 200

        response = client.get(f"{settings.API_STR}/parts/user/{test_user.id}/count")
        assert response.status_code == 200
        updated_data = response.json()
        assert "count" in updated_data
        assert updated_data["count"] == initial_count + 1

    def test_count_parts_by_user_zero(self, client: TestClient, db_session: Any) -> None:
        """Test counting global parts for a user with no parts."""
        from app.common.db.dynamo.users import User as DBUser

        new_user = UserRepository().create_user(
            DBUser(
                username=f"new_user_{os.getpid()}_{id(db_session)}",
                email=f"new_user_{os.getpid()}_{id(db_session)}@example.com",
                email_verified=True,
                disabled=False,
                is_admin=False,
                is_superuser=False,
            )
        )

        response = client.get(f"{settings.API_STR}/parts/user/{new_user.id}/count")
        assert response.status_code == 200
        data = response.json()
        assert "count" in data
        assert data["count"] == 0

    def test_count_parts_by_user_public_endpoint(
        self, client: TestClient, test_user: User, test_category: Category, test_part_manufacturer: PartManufacturer
    ) -> None:
        """Test that counting global parts by user works without authentication."""
        headers = get_auth_token_and_headers(client, test_user.username)

        part_data = {
            "name": get_unique_name("test_part"),
            "description": "A test part description",
            "category_id": str(test_category.id),
            "part_manufacturer_id": str(test_part_manufacturer.id),
        }
        response = client.post(f"{settings.API_STR}/parts/", json=part_data, headers=headers)
        assert response.status_code == 200

        response = client.get(f"{settings.API_STR}/parts/user/{test_user.id}/count")
        assert response.status_code == 200
        data = response.json()
        assert "count" in data
        assert isinstance(data["count"], int)
        assert data["count"] >= 0

    def test_get_parts_filter_options(
        self, client: TestClient, test_user: User, test_category: Category, test_part_manufacturer: PartManufacturer
    ) -> None:
        """Test getting filter options for cascading filters."""
        headers = get_auth_token_and_headers(client, test_user.username)
        part_data = {
            "name": get_unique_name("filter_options_part"),
            "description": "Test part for filter options",
            "category_id": str(test_category.id),
            "part_manufacturer_id": str(test_part_manufacturer.id),
        }
        response = client.post(f"{settings.API_STR}/parts/", json=part_data, headers=headers)
        assert response.status_code == 200

        response = client.get(f"{settings.API_STR}/parts/filter-options")
        assert response.status_code == 200
        data = response.json()
        assert "category_ids" in data
        assert "part_manufacturer_ids" in data
        assert isinstance(data["category_ids"], list)
        assert isinstance(data["part_manufacturer_ids"], list)
        assert str(test_category.id) in data["category_ids"]
        assert str(test_part_manufacturer.id) in data["part_manufacturer_ids"]

    def test_get_parts_filter_options_with_filters(
        self, client: TestClient, test_user: User, test_category: Category, test_part_manufacturer: PartManufacturer
    ) -> None:
        """Test filter options with category/part_manufacturer filters."""
        response = client.get(
            f"{settings.API_STR}/parts/filter-options"
            f"?category_ids={test_category.id}&part_manufacturer_ids={test_part_manufacturer.id}"
        )
        assert response.status_code == 200
        data = response.json()
        assert "category_ids" in data
        assert "part_manufacturer_ids" in data

    def test_check_product_url_exists_empty(
        self, client: TestClient, test_user: User, test_category: Category, test_part_manufacturer: PartManufacturer
    ) -> None:
        """Test check-url with no or empty product_url returns null."""
        response = client.get(f"{settings.API_STR}/parts/check-url")
        assert response.status_code == 200
        data = response.json()
        assert data["existing_part_id"] is None

        response = client.get(f"{settings.API_STR}/parts/check-url?product_url=")
        assert response.status_code == 200
        data = response.json()
        assert data["existing_part_id"] is None

    def test_check_product_url_exists_nonexistent(
        self, client: TestClient, test_user: User, test_category: Category, test_part_manufacturer: PartManufacturer
    ) -> None:
        """Test check-url with non-existent URL returns null."""
        response = client.get(f"{settings.API_STR}/parts/check-url?product_url=https://example.com/nonexistent/product")
        assert response.status_code == 200
        data = response.json()
        assert data["existing_part_id"] is None

    def test_count_parts(
        self, client: TestClient, test_user: User, test_category: Category, test_part_manufacturer: PartManufacturer
    ) -> None:
        """Test counting total global parts (public endpoint)."""
        response = client.get(f"{settings.API_STR}/parts/count")
        assert response.status_code == 200
        data = response.json()
        assert "count" in data
        assert isinstance(data["count"], int)
        assert data["count"] >= 0


class TestPartListingsAuth:
    """`POST /api/parts/{part_id}/listings` requires an authenticated user.

    It was public until it was brought in line with every other mutating route and put behind
    `get_current_user`.
    """

    def _make_retailer(self) -> Retailer:
        """Create and persist a retailer with a unique name and domain."""
        retailer = Retailer(
            name=get_unique_name(f"retailer_{uuid.uuid4().hex[:8]}"),
            domain=f"{uuid.uuid4().hex[:8]}.example.com",
            base_url="https://retailer.example.com",
            is_active=True,
        )
        return save_catalog(retailer)

    def _make_part(
        self,
        client: TestClient,
        test_user: User,
        test_category: Category,
        test_part_manufacturer: PartManufacturer,
    ) -> dict[str, Any]:
        """Create a part through the API as the given user and return the response body."""
        headers = get_auth_token_and_headers(client, test_user.username)
        part_data = {
            "name": get_unique_name(f"listing_part_{uuid.uuid4().hex[:8]}"),
            "description": "Part used for listing auth coverage",
            "category_id": str(test_category.id),
            "part_manufacturer_id": str(test_part_manufacturer.id),
        }
        response = client.post(f"{settings.API_STR}/parts/", json=part_data, headers=headers)
        assert response.status_code == 200, response.text
        created: dict[str, Any] = response.json()
        return created

    def test_create_listing_anonymous_returns_401(
        self, client: TestClient, test_user: User, test_category: Category, test_part_manufacturer: PartManufacturer
    ) -> None:
        """No Authorization header -> 401, same as every other authed route."""
        part = self._make_part(client, test_user, test_category, test_part_manufacturer)
        retailer = self._make_retailer()

        response = client.post(
            f"{settings.API_STR}/parts/{part['id']}/listings",
            json={
                "part_id": part["id"],
                "retailer_id": str(retailer.id),
                "product_url": f"https://{retailer.domain}/p/anon",
                "price_cents": 4999,
            },
        )
        assert response.status_code == 401, response.text

    def test_create_listing_authenticated_succeeds(
        self, client: TestClient, test_user: User, test_category: Category, test_part_manufacturer: PartManufacturer
    ) -> None:
        """A valid Bearer token still gets the unchanged 200 response shape."""
        part = self._make_part(client, test_user, test_category, test_part_manufacturer)
        retailer = self._make_retailer()
        headers = get_auth_token_and_headers(client, test_user.username)

        response = client.post(
            f"{settings.API_STR}/parts/{part['id']}/listings",
            json={
                "part_id": part["id"],
                "retailer_id": str(retailer.id),
                "product_url": f"https://{retailer.domain}/p/authed",
                "price_cents": 4999,
            },
            headers=headers,
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["part_id"] == part["id"]
        assert data["retailer_id"] == str(retailer.id)
        assert data["last_known_price_cents"] == 4999
        assert data["retailer"]["id"] == str(retailer.id)

    def test_create_listing_still_404s_for_unknown_part_when_authenticated(
        self, client: TestClient, test_user: User
    ) -> None:
        """Auth runs before the handler, but a valid token still reaches the 404 path."""
        retailer = self._make_retailer()
        headers = get_auth_token_and_headers(client, test_user.username)

        response = client.post(
            f"{settings.API_STR}/parts/{INVALID_UUID_STR}/listings",
            json={
                "part_id": INVALID_UUID_STR,
                "retailer_id": str(retailer.id),
                "product_url": f"https://{retailer.domain}/p/missing",
            },
            headers=headers,
        )
        assert response.status_code == 404, response.text


class TestPartListingOwnership:
    """Only a part's creator or an admin may write its retailer listings (CAR-132).

    The listing URL is rendered as the retailer's "View at retailer" link and its
    price becomes the part's best price and fires price-drop mail, so a stranger
    writing either is a phishing and spoofed-mail vector.
    """

    def _make_retailer(self) -> Retailer:
        """Create and persist a retailer on its own unique domain."""
        retailer = Retailer(
            name=get_unique_name(f"retailer_{uuid.uuid4().hex[:8]}"),
            domain=f"shop{uuid.uuid4().hex[:8]}.example.com",
            base_url="https://retailer.example.com",
            is_active=True,
        )
        return save_catalog(retailer)

    def _make_other_user(self) -> User:
        """Create a second ordinary, verified user."""
        suffix = uuid.uuid4().hex[:10]
        return UserRepository().create_user(
            User(
                username=f"other_user_{suffix}",
                email=f"other_user_{suffix}@example.com",
                email_verified=True,
                disabled=False,
                is_admin=False,
                is_superuser=False,
            )
        )

    def _make_part(self, client: TestClient, owner: User, category: Category) -> dict[str, Any]:
        """Create a part owned by `owner` through the API and return its body."""
        response = client.post(
            f"{settings.API_STR}/parts/",
            json={"name": get_unique_name(f"owned_part_{uuid.uuid4().hex[:8]}"), "category_id": str(category.id)},
            headers=auth_headers_for(owner.id),
        )
        assert response.status_code == 200, response.text
        created: dict[str, Any] = response.json()
        return created

    def _post_listing(
        self,
        client: TestClient,
        user: User,
        part_id: str,
        retailer: Retailer,
        product_url: str | None,
        price_cents: int | None = None,
    ) -> Any:
        """Post a listing for a part as `user`."""
        body: dict[str, Any] = {"part_id": part_id, "retailer_id": str(retailer.id)}
        if product_url is not None:
            body["product_url"] = product_url
        if price_cents is not None:
            body["price_cents"] = price_cents
        return client.post(
            f"{settings.API_STR}/parts/{part_id}/listings",
            json=body,
            headers=auth_headers_for(user.id),
        )

    def _listing(self, client: TestClient, part_id: str, retailer: Retailer) -> dict[str, Any]:
        """Read the part's one listing at this retailer."""
        response = client.get(f"{settings.API_STR}/parts/{part_id}/listings")
        assert response.status_code == 200, response.text
        matches = [item for item in response.json() if item["retailer_id"] == str(retailer.id)]
        assert len(matches) == 1
        found: dict[str, Any] = matches[0]
        return found

    def test_a_stranger_cannot_rewrite_an_existing_listing(
        self, client: TestClient, test_user: User, test_category: Category
    ) -> None:
        """A non-owner gets 403 and the listing's URL and price stay as the owner set them."""
        part = self._make_part(client, test_user, test_category)
        retailer = self._make_retailer()
        genuine_url = f"https://{retailer.domain}/p/genuine"
        created = self._post_listing(client, test_user, part["id"], retailer, genuine_url, 5000)
        assert created.status_code == 200, created.text

        attacker = self._make_other_user()
        response = self._post_listing(client, attacker, part["id"], retailer, f"https://{retailer.domain}/p/phish", 0)

        assert response.status_code == 403, response.text
        listing = self._listing(client, part["id"], retailer)
        assert listing["product_url"] == genuine_url
        assert listing["last_known_price_cents"] == 5000

    def test_a_stranger_cannot_add_a_listing_to_someone_elses_part(
        self, client: TestClient, test_user: User, test_category: Category
    ) -> None:
        """A non-owner cannot create a first listing or price on another user's part either."""
        part = self._make_part(client, test_user, test_category)
        retailer = self._make_retailer()
        attacker = self._make_other_user()

        response = self._post_listing(client, attacker, part["id"], retailer, f"https://{retailer.domain}/p/x", 1)

        assert response.status_code == 403, response.text
        listings = client.get(f"{settings.API_STR}/parts/{part['id']}/listings").json()
        assert listings == []

    def test_the_owner_can_update_their_listing(
        self, client: TestClient, test_user: User, test_category: Category
    ) -> None:
        """The part's creator can still change its URL and record a new price."""
        part = self._make_part(client, test_user, test_category)
        retailer = self._make_retailer()
        assert self._post_listing(
            client, test_user, part["id"], retailer, f"https://{retailer.domain}/a", 5000
        ).is_success

        new_url = f"https://www.{retailer.domain}/b"
        response = self._post_listing(client, test_user, part["id"], retailer, new_url, 4500)

        assert response.status_code == 200, response.text
        listing = self._listing(client, part["id"], retailer)
        assert listing["product_url"] == new_url
        assert listing["last_known_price_cents"] == 4500

    def test_an_admin_can_update_any_listing(
        self, client: TestClient, test_user: User, test_admin_user: User, test_category: Category
    ) -> None:
        """An admin may correct another user's listing."""
        part = self._make_part(client, test_user, test_category)
        retailer = self._make_retailer()
        assert self._post_listing(
            client, test_user, part["id"], retailer, f"https://{retailer.domain}/a", 5000
        ).is_success

        fixed_url = f"https://{retailer.domain}/fixed"
        response = self._post_listing(client, test_admin_user, part["id"], retailer, fixed_url, 4900)

        assert response.status_code == 200, response.text
        assert self._listing(client, part["id"], retailer)["product_url"] == fixed_url

    @pytest.mark.parametrize(
        "bad_url",
        [
            "javascript:alert(1)",
            "data:text/html,<script>alert(1)</script>",
            "http://{domain}/p/plain-http",
            "https://evil.example.net/p/phish",
            "https://{domain}.evil.example.net/p/suffix-trick",
            "https://{domain}@evil.example.net/p/userinfo-trick",
            "https:///no-host",
        ],
    )
    def test_an_unsafe_or_off_domain_url_is_rejected(
        self, client: TestClient, test_user: User, test_category: Category, bad_url: str
    ) -> None:
        """Even the owner cannot store a URL that is not https on the retailer's domain."""
        part = self._make_part(client, test_user, test_category)
        retailer = self._make_retailer()

        response = self._post_listing(
            client, test_user, part["id"], retailer, bad_url.format(domain=retailer.domain), 5000
        )

        assert response.status_code == 422, response.text
        assert client.get(f"{settings.API_STR}/parts/{part['id']}/listings").json() == []

    def test_a_retailer_without_a_domain_still_requires_https(
        self, client: TestClient, test_user: User, test_category: Category
    ) -> None:
        """With no domain to bind to, any https host is accepted and http is not."""
        part = self._make_part(client, test_user, test_category)
        retailer = save_catalog(
            Retailer(name=get_unique_name(f"nodomain_{uuid.uuid4().hex[:8]}"), domain=None, is_active=True)
        )

        assert (
            self._post_listing(client, test_user, part["id"], retailer, "http://shop.example.org/p").status_code == 422
        )
        assert self._post_listing(client, test_user, part["id"], retailer, "https://shop.example.org/p").is_success

    def test_creating_a_part_with_an_off_domain_listing_url_is_rejected(
        self, client: TestClient, test_user: User, test_category: Category
    ) -> None:
        """The create-part path writes a listing too, so it applies the same URL rule before creating anything."""
        retailer = self._make_retailer()
        name = get_unique_name(f"phish_part_{uuid.uuid4().hex[:8]}")

        response = client.post(
            f"{settings.API_STR}/parts/",
            json={
                "name": name,
                "category_id": str(test_category.id),
                "retailer_id": str(retailer.id),
                "product_url": "https://evil.example.net/p/phish",
                "price_cents": 100,
            },
            headers=auth_headers_for(test_user.id),
        )

        assert response.status_code == 422, response.text
        lookup = client.get(f"{settings.API_STR}/parts/check-url?product_url=https://evil.example.net/p/phish")
        assert lookup.json()["existing_part_id"] is None
