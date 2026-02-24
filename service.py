from __future__ import annotations

from collections import Counter
from typing import Callable

from excel_parser import parse_excel_contacts
from matching import MatchEngine
from models import Counters, PreviewRow, SyncPreview
from report_logger import CsvRunLogger
from utils import contains_any_keyword
from zoom_api import ZoomContactCenterApi


StatusCallback = Callable[[str], None]
CounterCallback = Callable[[Counters], None]
ProgressCallback = Callable[[dict], None]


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

    @staticmethod
    def _emit_progress(
        cb: ProgressCallback | None,
        *,
        phase: str,
        current: int = 0,
        total: int = 0,
        message: str = "",
        indeterminate: bool = False,
    ) -> None:
        if cb:
            cb(
                {
                    "phase": phase,
                    "current": current,
                    "total": total,
                    "message": message,
                    "indeterminate": indeterminate,
                }
            )

    @staticmethod
    def _preview_row_dict(row: PreviewRow) -> dict[str, str | int]:
        existing = row.existing
        if row.action == "conflict" and not existing and len(row.candidates) == 1:
            existing = row.candidates[0]
        return {
            "preview_id": row.preview_id,
            "source_row": row.source_row,
            "action": row.action,
            "display_action": row.display_action,
            "effective_action": row.effective_action,
            "reason": row.reason,
            "notes": row.notes,
            "account_number": row.incoming.account_number,
            "existing_display_name": existing.display_name if existing else "",
            "new_display_name": row.incoming.display_name,
            "existing_email": existing.email if existing else "",
            "new_email": row.incoming.email,
            "existing_main_phone": existing.main_phone if existing else "",
            "new_main_phone": row.incoming.main_phone,
            "existing_second_phone": existing.second_phone if existing else "",
            "new_second_phone": row.incoming.second_phone,
            "new_second_phone_label": row.incoming.second_phone_label,
            "candidate_count": len(row.candidates),
            "resolved_action": row.resolved_action,
            "resolved_contact_id": row.resolved_contact_id,
        }

    def _build_duplicate_excel_account_set(self, incoming_contacts) -> set[str]:
        counts = Counter(c.norm_account_number for c in incoming_contacts if c.norm_account_number)
        return {acct for acct, cnt in counts.items() if cnt > 1}

    def build_sync_preview(
        self,
        *,
        excel_path: str,
        address_book_id: str,
        dummy_keywords: list[str],
        status_cb: StatusCallback | None = None,
        counter_cb: CounterCallback | None = None,
        progress_cb: ProgressCallback | None = None,
    ) -> tuple[SyncPreview, Counters, str]:
        counters = Counters()
        runlog = CsvRunLogger()

        self._emit_progress(progress_cb, phase="excel", current=0, total=0, indeterminate=True, message="Reading Excel...")
        self._log_status(status_cb, f"Reading Excel: {excel_path}")
        incoming_contacts = parse_excel_contacts(excel_path)
        self._log_status(status_cb, f"Loaded {len(incoming_contacts)} rows from Excel.")
        self._emit_progress(progress_cb, phase="excel", current=len(incoming_contacts), total=len(incoming_contacts), message="Excel parsed")

        duplicate_excel_accounts = self._build_duplicate_excel_account_set(incoming_contacts)
        if duplicate_excel_accounts:
            self._log_status(status_cb, f"Detected {len(duplicate_excel_accounts)} duplicate account numbers in Excel (will be conflicts).")

        self._log_status(status_cb, "Downloading existing Zoom contacts...")
        self._emit_progress(progress_cb, phase="export", current=0, total=0, indeterminate=True, message="Downloading existing contacts...")

        def on_export_page(page_num: int, loaded_count: int) -> None:
            msg = f"Exporting existing contacts... page {page_num}, loaded {loaded_count}"
            self._emit_progress(progress_cb, phase="export", current=loaded_count, total=0, indeterminate=True, message=msg)
            self._log_status(status_cb, msg)

        existing_contacts = self.api.list_contacts(address_book_id, page_progress_cb=on_export_page)
        self._log_status(status_cb, f"Loaded {len(existing_contacts)} existing contacts from Zoom.")

        matcher = MatchEngine(existing_contacts)
        preview_rows: list[PreviewRow] = []

        total = len(incoming_contacts)
        self._emit_progress(progress_cb, phase="compare", current=0, total=total, message="Comparing contacts...")
        for i, contact in enumerate(incoming_contacts, start=1):
            decision = matcher.decide(contact, dummy_keywords, duplicate_excel_accounts)
            preview_id = f"r{i}"
            notes = decision.reason.replace("_", " ")
            row = PreviewRow(
                preview_id=preview_id,
                source_row=contact.source_row,
                action=decision.action,
                reason=decision.reason,
                incoming=contact,
                existing=decision.existing,
                candidates=list(decision.candidates),
                notes=notes,
            )
            preview_rows.append(row)

            if row.action == "create":
                counters.created += 1
            elif row.action == "update":
                counters.updated += 1
            elif row.action == "skip":
                counters.skipped += 1
            elif row.action == "conflict":
                counters.conflicts += 1
            else:
                counters.errors += 1

            runlog.add(**self._preview_row_dict(row))
            if i % 25 == 0 or i == total:
                self._emit_counters(counter_cb, counters)
                self._emit_progress(
                    progress_cb,
                    phase="compare",
                    current=i,
                    total=total,
                    message=f"Processed {i} of {total} contacts",
                )

        preview_path = runlog.save(prefix="preview")
        preview = SyncPreview(
            address_book_id=address_book_id,
            rows=preview_rows,
            source_excel_path=excel_path,
            preview_log_path=str(preview_path),
        )
        self._log_status(status_cb, f"Preview ready. Preview log saved: {preview_path}")
        self._emit_progress(progress_cb, phase="done", current=1, total=1, message="Preview ready")
        return preview, counters, str(preview_path)

    def resolve_conflict(
        self,
        preview: SyncPreview,
        preview_id: str,
        *,
        action: str,
        selected_contact_id: str = "",
    ) -> None:
        row = preview.get_row(preview_id)
        if not row:
            raise ValueError(f"Preview row not found: {preview_id}")
        if row.action != "conflict":
            raise ValueError("Selected row is not a conflict")

        if action == "skip":
            row.resolved_action = "skip"
            row.resolved_contact_id = ""
            row.notes = f"{row.reason.replace('_', ' ')} | manually set to skip"
            return

        if action != "update":
            raise ValueError("Unsupported conflict resolution action")

        if not selected_contact_id:
            raise ValueError("Select a target contact to resolve conflict as update")

        valid_ids = {c.contact_id for c in row.candidates if c.contact_id}
        if selected_contact_id not in valid_ids:
            raise ValueError("Selected target contact is not a valid conflict candidate")

        chosen = next(c for c in row.candidates if c.contact_id == selected_contact_id)
        row.resolved_action = "update"
        row.resolved_contact_id = selected_contact_id
        row.notes = (
            f"{row.reason.replace('_', ' ')} | manually resolved to update "
            f"{chosen.display_name} [{chosen.contact_id}]"
        )

    def skip_all_conflicts(self, preview: SyncPreview) -> int:
        count = 0
        for row in preview.rows:
            if row.action == "conflict" and not row.resolved_action:
                row.resolved_action = "skip"
                row.resolved_contact_id = ""
                row.notes = f"{row.reason.replace('_', ' ')} | bulk skip"
                count += 1
        return count

    def apply_sync_preview(
        self,
        *,
        preview: SyncPreview,
        dry_run: bool,
        preserve_existing_second_phone_on_update: bool = True,
        status_cb: StatusCallback | None = None,
        counter_cb: CounterCallback | None = None,
        progress_cb: ProgressCallback | None = None,
    ) -> tuple[Counters, str]:
        unresolved = preview.unresolved_conflicts()
        if unresolved:
            raise ValueError(f"There are {len(unresolved)} unresolved conflicts. Resolve or skip them before apply.")

        counters = Counters()
        runlog = CsvRunLogger()

        rows_to_apply = preview.rows
        total = len(rows_to_apply)
        self._emit_progress(progress_cb, phase="apply", current=0, total=total, message="Applying preview...")

        for i, row in enumerate(rows_to_apply, start=1):
            action = row.effective_action
            incoming = row.incoming
            target_existing = row.existing
            if row.action == "conflict" and row.resolved_action == "update":
                target_existing = row.get_resolved_existing()

            try:
                if action == "skip":
                    counters.skipped += 1
                    runlog.add(action="skip", reason=row.notes or row.reason, **self._preview_row_dict(row))
                elif action == "create":
                    payload = self.api.build_contact_payload(incoming)
                    if dry_run:
                        counters.created += 1
                        runlog.add(
                            action="create_dry_run",
                            reason=row.reason,
                            payload_preview=str(payload),
                            **self._preview_row_dict(row),
                        )
                    else:
                        resp = self.api.create_contact(preview.address_book_id, payload)
                        counters.created += 1
                        runlog.add(
                            action="create",
                            reason=row.reason,
                            zoom_contact_id=resp.get("contact_id", ""),
                            **self._preview_row_dict(row),
                        )
                elif action == "update" and target_existing:
                    payload = self.api.build_contact_payload(
                        incoming,
                        existing=target_existing,
                        preserve_existing_second_phone_on_update=preserve_existing_second_phone_on_update,
                    )
                    if dry_run:
                        counters.updated += 1
                        runlog.add(
                            action="update_dry_run",
                            reason=row.reason,
                            matched_contact_id=target_existing.contact_id,
                            payload_preview=str(payload),
                            **self._preview_row_dict(row),
                        )
                    else:
                        self.api.update_contact(preview.address_book_id, target_existing.contact_id, payload)
                        counters.updated += 1
                        runlog.add(
                            action="update",
                            reason=row.reason,
                            matched_contact_id=target_existing.contact_id,
                            **self._preview_row_dict(row),
                        )
                else:
                    counters.errors += 1
                    runlog.add(action="error", reason=f"unexpected_action:{action}", **self._preview_row_dict(row))

            except Exception as exc:
                counters.errors += 1
                runlog.add(action="error", reason=row.reason, error=str(exc), **self._preview_row_dict(row))
                self._log_status(status_cb, f"ERROR row {row.source_row} ({incoming.display_name}): {exc}")

            if i % 20 == 0 or i == total:
                self._emit_counters(counter_cb, counters)
                self._emit_progress(
                    progress_cb,
                    phase="apply",
                    current=i,
                    total=total,
                    message=f"Applied {i} of {total} preview rows",
                )

        report_path = runlog.save(prefix="sync")
        self._log_status(status_cb, f"Apply complete. Log saved: {report_path}")
        self._emit_progress(progress_cb, phase="done", current=1, total=1, message="Apply complete")
        return counters, str(report_path)

    def delete_by_keyword(
        self,
        *,
        address_book_id: str,
        keywords: list[str],
        dry_run: bool,
        status_cb: StatusCallback | None = None,
        counter_cb: CounterCallback | None = None,
        progress_cb: ProgressCallback | None = None,
    ) -> tuple[Counters, str]:
        counters = Counters()
        runlog = CsvRunLogger()

        if not keywords:
            raise ValueError("Provide at least one keyword for delete.")

        self._log_status(status_cb, f"Downloading contacts from address book {address_book_id}...")
        self._emit_progress(progress_cb, phase="delete_export", current=0, total=0, indeterminate=True, message="Loading contacts for delete...")

        def on_export_page(page_num: int, loaded_count: int) -> None:
            msg = f"Loading contacts for delete... page {page_num}, loaded {loaded_count}"
            self._emit_progress(progress_cb, phase="delete_export", current=loaded_count, total=0, indeterminate=True, message=msg)

        contacts = self.api.list_contacts(address_book_id, page_progress_cb=on_export_page)
        total = len(contacts)
        self._log_status(status_cb, f"Loaded {total} contacts.")
        self._emit_progress(progress_cb, phase="delete_scan", current=0, total=total, message="Scanning for delete keyword matches...")

        for idx, c in enumerate(contacts, start=1):
            values = [c.display_name, c.first_name, c.last_name, c.nickname, c.email, c.main_phone, c.second_phone]
            if contains_any_keyword(values, keywords):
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

            if idx % 25 == 0 or idx == total:
                self._emit_counters(counter_cb, counters)
                self._emit_progress(
                    progress_cb,
                    phase="delete_scan",
                    current=idx,
                    total=total,
                    message=f"Processed {idx} of {total} contacts",
                )

        report_path = runlog.save(prefix="delete")
        self._log_status(status_cb, f"Delete flow done. Log saved: {report_path}")
        self._emit_progress(progress_cb, phase="done", current=1, total=1, message="Delete flow complete")
        return counters, str(report_path)
