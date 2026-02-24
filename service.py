from __future__ import annotations

from typing import Callable

from excel_parser import parse_excel_contacts
from matching import MatchEngine
from models import Counters
from report_logger import CsvRunLogger
from utils import contains_any_keyword
from zoom_api import ZoomContactCenterApi


StatusCallback = Callable[[str], None]
CounterCallback = Callable[[Counters], None]


class AddressBookSyncService:
    def __init__(self, api: ZoomContactCenterApi) -> None:
        self.api = api

    @staticmethod
    def _log_status(cb: StatusCallback | None, message: str) -> None:
        if cb:
            cb(message)

    @staticmethod
    def _emit_counters(cb: CounterCallback | None, counters: Counters) -> None:
        if cb:
            cb(counters)

    def sync_from_excel(
        self,
        *,
        excel_path: str,
        address_book_id: str,
        dummy_keywords: list[str],
        dry_run: bool,
        status_cb: StatusCallback | None = None,
        counter_cb: CounterCallback | None = None,
    ) -> tuple[Counters, str]:
        counters = Counters()
        runlog = CsvRunLogger()

        self._log_status(status_cb, f"Reading Excel: {excel_path}")
        incoming_contacts = parse_excel_contacts(excel_path)
        self._log_status(status_cb, f"Loaded {len(incoming_contacts)} rows from Excel.")

        self._log_status(status_cb, "Downloading existing Zoom contacts...")
        existing_contacts = self.api.list_contacts(address_book_id)
        self._log_status(status_cb, f"Loaded {len(existing_contacts)} existing contacts from Zoom.")

        matcher = MatchEngine(existing_contacts)

        for contact in incoming_contacts:
            decision = matcher.decide(contact, dummy_keywords)
            if decision.action == "skip":
                counters.skipped += 1
                runlog.add(
                    action="skip",
                    reason=decision.reason,
                    row=contact.source_row,
                    display_name=contact.display_name,
                    email=contact.email,
                    main_phone=contact.main_phone,
                )
                self._emit_counters(counter_cb, counters)
                continue

            payload = self.api.build_contact_payload(contact)

            try:
                if decision.action == "create":
                    if dry_run:
                        counters.created += 1
                        runlog.add(
                            action="create_dry_run",
                            reason=decision.reason,
                            row=contact.source_row,
                            display_name=contact.display_name,
                            email=contact.email,
                            main_phone=contact.main_phone,
                            payload_preview=str(payload),
                        )
                    else:
                        resp = self.api.create_contact(address_book_id, payload)
                        counters.created += 1
                        runlog.add(
                            action="create",
                            reason=decision.reason,
                            row=contact.source_row,
                            display_name=contact.display_name,
                            email=contact.email,
                            main_phone=contact.main_phone,
                            zoom_contact_id=resp.get("contact_id", ""),
                        )

                elif decision.action == "update" and decision.existing:
                    if dry_run:
                        counters.updated += 1
                        runlog.add(
                            action="update_dry_run",
                            reason=decision.reason,
                            row=contact.source_row,
                            display_name=contact.display_name,
                            email=contact.email,
                            main_phone=contact.main_phone,
                            matched_contact_id=decision.existing.contact_id,
                            matched_display_name=decision.existing.display_name,
                            payload_preview=str(payload),
                        )
                    else:
                        self.api.update_contact(address_book_id, decision.existing.contact_id, payload)
                        counters.updated += 1
                        runlog.add(
                            action="update",
                            reason=decision.reason,
                            row=contact.source_row,
                            display_name=contact.display_name,
                            email=contact.email,
                            main_phone=contact.main_phone,
                            matched_contact_id=decision.existing.contact_id,
                            matched_display_name=decision.existing.display_name,
                        )
                else:
                    counters.errors += 1
                    runlog.add(
                        action="error",
                        reason=f"unexpected_decision:{decision.action}",
                        row=contact.source_row,
                        display_name=contact.display_name,
                    )
                self._emit_counters(counter_cb, counters)

            except Exception as exc:
                counters.errors += 1
                runlog.add(
                    action="error",
                    reason=decision.reason,
                    row=contact.source_row,
                    display_name=contact.display_name,
                    email=contact.email,
                    main_phone=contact.main_phone,
                    error=str(exc),
                )
                self._log_status(status_cb, f"ERROR row {contact.source_row} ({contact.display_name}): {exc}")
                self._emit_counters(counter_cb, counters)

        report_path = runlog.save(prefix="sync")
        self._log_status(status_cb, f"Done. Log saved: {report_path}")
        return counters, str(report_path)

    def delete_by_keyword(
        self,
        *,
        address_book_id: str,
        keywords: list[str],
        dry_run: bool,
        status_cb: StatusCallback | None = None,
        counter_cb: CounterCallback | None = None,
    ) -> tuple[Counters, str]:
        counters = Counters()
        runlog = CsvRunLogger()

        if not keywords:
            raise ValueError("Provide at least one keyword for delete.")

        self._log_status(status_cb, f"Downloading contacts from address book {address_book_id}...")
        contacts = self.api.list_contacts(address_book_id)
        self._log_status(status_cb, f"Loaded {len(contacts)} contacts.")

        for c in contacts:
            values = [c.display_name, c.first_name, c.last_name, c.nickname, c.email, c.main_phone]
            if not contains_any_keyword(values, keywords):
                continue

            try:
                if dry_run:
                    counters.deleted += 1
                    runlog.add(
                        action="delete_dry_run",
                        reason="keyword_match",
                        keywords=",".join(keywords),
                        contact_id=c.contact_id,
                        display_name=c.display_name,
                        email=c.email,
                        main_phone=c.main_phone,
                    )
                else:
                    self.api.delete_contact(address_book_id, c.contact_id)
                    counters.deleted += 1
                    runlog.add(
                        action="delete",
                        reason="keyword_match",
                        keywords=",".join(keywords),
                        contact_id=c.contact_id,
                        display_name=c.display_name,
                        email=c.email,
                        main_phone=c.main_phone,
                    )
                self._emit_counters(counter_cb, counters)
            except Exception as exc:
                counters.errors += 1
                runlog.add(
                    action="error",
                    reason="delete_failed",
                    contact_id=c.contact_id,
                    display_name=c.display_name,
                    error=str(exc),
                )
                self._log_status(status_cb, f"ERROR deleting {c.display_name}: {exc}")
                self._emit_counters(counter_cb, counters)

        report_path = runlog.save(prefix="delete")
        self._log_status(status_cb, f"Delete flow done. Log saved: {report_path}")
        return counters, str(report_path)
