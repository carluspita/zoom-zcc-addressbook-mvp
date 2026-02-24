from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from matching import normalize_existing_contact
from models import ContactRecord
from utils import clean_str, format_phone_for_zoom, normalize_phone_label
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
        page_progress_cb: Callable[[int, int], None] | None = None,
    ) -> list[dict[str, Any]]:
        all_items: list[dict[str, Any]] = []
        next_page_token = ""
        base_params = dict(params or {})
        page_num = 0
        while True:
            page_num += 1
            call_params = dict(base_params)
            call_params["page_size"] = page_size
            if next_page_token:
                call_params["next_page_token"] = next_page_token

            resp = self.http.request("GET", path, params=call_params)
            self._raise_for_error(resp, f"GET {path}")
            data = resp.json() if resp.text else {}
            items = self._extract_list(data, list_keys)
            all_items.extend(items)
            if page_progress_cb:
                page_progress_cb(page_num, len(all_items))
            next_page_token = str(data.get("next_page_token") or "").strip()
            if not next_page_token:
                break
        return all_items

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

    def list_contacts(
        self,
        address_book_id: str,
        *,
        page_progress_cb: Callable[[int, int], None] | None = None,
    ) -> list[ContactRecord]:
        raw_contacts = self._paginate(
            f"/contact_center/address_books/{address_book_id}/contacts",
            list_keys=["contacts"],
            page_size=100,
            page_progress_cb=page_progress_cb,
        )
        return [normalize_existing_contact(item, idx + 1) for idx, item in enumerate(raw_contacts)]

    def _send_contact_mutation(self, method: str, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        resp = self.http.request(method, path, json_body=payload)
        if resp.status_code < 400:
            return resp.json() if resp.text else {}

        minimal = {k: v for k, v in payload.items() if k in {"display_name", "first_name", "last_name", "email", "phone_numbers"}}
        if minimal != payload:
            resp2 = self.http.request(method, path, json_body=minimal)
            if resp2.status_code < 400:
                return resp2.json() if resp2.text else {}

        self._raise_for_error(resp, f"{method} {path}")
        return {}

    def create_contact(self, address_book_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._send_contact_mutation("POST", f"/contact_center/address_books/{address_book_id}/contacts", payload)

    def update_contact(self, address_book_id: str, contact_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._send_contact_mutation("PATCH", f"/contact_center/address_books/{address_book_id}/contacts/{contact_id}", payload)

    def delete_contact(self, address_book_id: str, contact_id: str) -> None:
        resp = self.http.request("DELETE", f"/contact_center/address_books/{address_book_id}/contacts/{contact_id}")
        self._raise_for_error(resp, "Delete contact")

    @staticmethod
    def build_contact_payload(
        contact: ContactRecord,
        existing: ContactRecord | None = None,
        *,
        preserve_existing_second_phone_on_update: bool = True,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {}

        if contact.display_name:
            payload["display_name"] = contact.display_name
        if contact.first_name:
            payload["first_name"] = contact.first_name
        if contact.last_name:
            payload["last_name"] = contact.last_name
        if contact.email:
            payload["email"] = contact.email

        main = format_phone_for_zoom(contact.main_phone)
        second = format_phone_for_zoom(contact.second_phone)
        second_label = normalize_phone_label(contact.second_phone_label or "other")

        if existing and preserve_existing_second_phone_on_update and not second and existing.second_phone:
            second = format_phone_for_zoom(existing.second_phone)
            second_label = normalize_phone_label(existing.second_phone_label or "other")

        phone_numbers: list[str] = []
        phones: list[dict[str, str]] = []
        seen_numbers: set[str] = set()

        if main:
            phone_numbers.append(main)
            phones.append({"number": main, "type": "main"})
            seen_numbers.add(main)
        if second and second not in seen_numbers:
            phone_numbers.append(second)
            phones.append({"number": second, "type": second_label or "other"})
            seen_numbers.add(second)

        if phone_numbers:
            payload["phone_numbers"] = phone_numbers
            # Keep phones typed entries for tenants that support labeled phone structures.
            payload["phones"] = phones

        if contact.location:
            payload["location"] = contact.location
        if contact.account_number:
            payload["account_number"] = contact.account_number

        return payload
