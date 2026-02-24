from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from matching import normalize_existing_contact
from models import ContactRecord
from utils import clean_str
from zoom_client import ZoomApiError, ZoomHttpClient


@dataclass
class AddressBookUnit:
    unit_id: str
    unit_name: str
    unit_description: str = ""


@dataclass
class AddressBook:
    address_book_id: str
    address_book_name: str
    unit_id: str = ""
    unit_name: str = ""
    total_contacts: int | None = None

    @property
    def display_label(self) -> str:
        unit = f"{self.unit_name} / " if self.unit_name else ""
        count = f" ({self.total_contacts})" if self.total_contacts is not None else ""
        return f"{unit}{self.address_book_name}{count} [{self.address_book_id}]"


class ZoomContactCenterApi:
    def __init__(self, http: ZoomHttpClient) -> None:
        self.http = http

    # ---------- Generic helpers ----------
    @staticmethod
    def _raise_for_error(resp, context: str) -> None:
        if resp.status_code >= 400:
            body = resp.text[:1000]
            raise ZoomApiError(f"{context} failed ({resp.status_code}): {body}")

    @staticmethod
    def _extract_list(data: dict[str, Any], preferred_keys: list[str]) -> list[dict[str, Any]]:
        for key in preferred_keys:
            value = data.get(key)
            if isinstance(value, list):
                return [v for v in value if isinstance(v, dict)]
        # Fallback: first list of dicts found.
        for _, value in data.items():
            if isinstance(value, list) and (not value or isinstance(value[0], dict)):
                return value
        return []

    def _paginate(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        list_keys: list[str],
        page_size: int = 100,
    ) -> list[dict[str, Any]]:
        all_items: list[dict[str, Any]] = []
        next_page_token = ""
        base_params = dict(params or {})
        while True:
            call_params = dict(base_params)
            call_params["page_size"] = page_size
            if next_page_token:
                call_params["next_page_token"] = next_page_token

            resp = self.http.request("GET", path, params=call_params)
            self._raise_for_error(resp, f"GET {path}")
            data = resp.json() if resp.text else {}
            items = self._extract_list(data, list_keys)
            all_items.extend(items)
            next_page_token = str(data.get("next_page_token") or "").strip()
            if not next_page_token:
                break
        return all_items

    # ---------- Address books ----------
    def list_address_book_units(self) -> list[AddressBookUnit]:
        raw_units = self._paginate(
            "/contact_center/address_books/units",
            list_keys=["units", "address_book_units", "address_book_collections"],
            page_size=100,
        )
        units: list[AddressBookUnit] = []
        for item in raw_units:
            unit_id = clean_str(item.get("unit_id") or item.get("id"))
            if not unit_id:
                continue
            units.append(
                AddressBookUnit(
                    unit_id=unit_id,
                    unit_name=clean_str(item.get("unit_name") or item.get("name")),
                    unit_description=clean_str(item.get("unit_description") or item.get("description")),
                )
            )
        return units

    def list_address_books(self) -> list[AddressBook]:
        units = self.list_address_book_units()
        books: list[AddressBook] = []
        for unit in units:
            raw_books = self._paginate(
                "/contact_center/address_books",
                params={"unit_id": unit.unit_id},
                list_keys=["address_books"],
                page_size=100,
            )
            for item in raw_books:
                book_id = clean_str(item.get("address_book_id") or item.get("id"))
                if not book_id:
                    continue
                total_contacts = item.get("total_contacts")
                try:
                    total_contacts_int = int(total_contacts) if total_contacts is not None else None
                except Exception:
                    total_contacts_int = None
                books.append(
                    AddressBook(
                        address_book_id=book_id,
                        address_book_name=clean_str(item.get("address_book_name") or item.get("name")),
                        unit_id=clean_str(item.get("unit_id") or unit.unit_id),
                        unit_name=clean_str(item.get("unit_name") or unit.unit_name),
                        total_contacts=total_contacts_int,
                    )
                )
        books.sort(key=lambda b: (b.unit_name.lower(), b.address_book_name.lower()))
        return books

    # ---------- Contacts ----------
    def list_contacts(self, address_book_id: str) -> list[ContactRecord]:
        raw_contacts = self._paginate(
            f"/contact_center/address_books/{address_book_id}/contacts",
            list_keys=["contacts"],
            page_size=100,
        )
        return [normalize_existing_contact(item, idx + 1) for idx, item in enumerate(raw_contacts)]

    def _send_contact_mutation(self, method: str, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        """
        Try with full payload first. If Zoom rejects optional fields, retry with a minimal payload.
        """
        resp = self.http.request(method, path, json_body=payload)
        if resp.status_code < 400:
            return resp.json() if resp.text else {}

        # Fallback with minimal fields only (safer across Zoom schema changes).
        minimal = {
            k: v
            for k, v in payload.items()
            if k in {"display_name", "first_name", "last_name", "email", "phone_numbers"}
        }
        if minimal != payload:
            resp2 = self.http.request(method, path, json_body=minimal)
            if resp2.status_code < 400:
                return resp2.json() if resp2.text else {}

        self._raise_for_error(resp, f"{method} {path}")
        return {}

    def create_contact(self, address_book_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._send_contact_mutation(
            "POST",
            f"/contact_center/address_books/{address_book_id}/contacts",
            payload,
        )

    def update_contact(self, address_book_id: str, contact_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._send_contact_mutation(
            "PATCH",
            f"/contact_center/address_books/{address_book_id}/contacts/{contact_id}",
            payload,
        )

    def delete_contact(self, address_book_id: str, contact_id: str) -> None:
        resp = self.http.request(
            "DELETE",
            f"/contact_center/address_books/{address_book_id}/contacts/{contact_id}",
        )
        self._raise_for_error(resp, "Delete contact")

    # ---------- Payload builders ----------
    @staticmethod
    def build_contact_payload(contact: ContactRecord) -> dict[str, Any]:
        payload: dict[str, Any] = {}

        # Always include display_name if present
        if contact.display_name:
            payload["display_name"] = contact.display_name

        # Include names if present
        if contact.first_name:
            payload["first_name"] = contact.first_name
        if contact.last_name:
            payload["last_name"] = contact.last_name

        if contact.email:
            payload["email"] = contact.email

        # MVP uses main phone only to avoid schema complexity around labels/types.
        if contact.main_phone:
            payload["phone_numbers"] = [contact.main_phone]

        # Optional standard fields (may be rejected in some tenants; fallback logic handles it)
        if contact.location:
            payload["location"] = contact.location
        if contact.account_number:
            payload["account_number"] = contact.account_number

        return payload
