from __future__ import annotations

import queue
import threading
import traceback
from pathlib import Path
from tkinter import BOTH, END, LEFT, RIGHT, W, X, Y, filedialog, messagebox, ttk
import tkinter as tk

from dotenv import load_dotenv

from config_manager import ConfigManager
from models import Counters, PreviewRow, SyncPreview
from service import AddressBookSyncService
from utils import parse_keywords_csv
from zoom_api import ZoomContactCenterApi
from zoom_client import ZoomHttpClient, ZoomOAuthClient


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Zoom ZCC Address Book MVP")
        self.geometry("1500x920")

        load_dotenv()

        self.config_manager = ConfigManager()
        self.config_data = self.config_manager.load()

        oauth = ZoomOAuthClient()
        http = ZoomHttpClient(oauth)
        api = ZoomContactCenterApi(http)
        self.service = AddressBookSyncService(api)

        self.ui_queue: queue.Queue = queue.Queue()
        self.worker_thread: threading.Thread | None = None
        self.is_busy = False
        self.address_books_by_label: dict[str, str] = {}

        self.current_preview: SyncPreview | None = None
        self.preview_chunk_size = 500
        self.preview_rendered_count = 0
        self.preview_candidate_index: list[str] = []
        self.progress_indeterminate_running = False

        self._init_vars()
        self._build_ui()
        self._load_saved_settings()
        self.after(150, self._process_ui_queue)

    def _init_vars(self) -> None:
        self.excel_path_var = tk.StringVar()
        self.address_book_var = tk.StringVar()
        self.keywords_var = tk.StringVar()
        self.dry_run_var = tk.BooleanVar(value=True)
        self.preview_filter_var = tk.StringVar(value="All")
        self.preview_search_var = tk.StringVar(value="")
        self.progress_label_var = tk.StringVar(value="Idle")

        self.counter_vars = {
            "created": tk.StringVar(value="0"),
            "updated": tk.StringVar(value="0"),
            "skipped": tk.StringVar(value="0"),
            "deleted": tk.StringVar(value="0"),
            "errors": tk.StringVar(value="0"),
            "conflicts": tk.StringVar(value="0"),
        }

    def _build_ui(self) -> None:
        main = ttk.Frame(self, padding=10)
        main.pack(fill=BOTH, expand=True)

        # File + address book
        top = ttk.LabelFrame(main, text="Input", padding=8)
        top.pack(fill=X, pady=(0, 8))

        ttk.Label(top, text="Excel File").grid(row=0, column=0, sticky=W, padx=(0, 6), pady=4)
        ttk.Entry(top, textvariable=self.excel_path_var, width=110).grid(row=0, column=1, sticky="ew", pady=4)
        ttk.Button(top, text="Browse", command=self.browse_excel).grid(row=0, column=2, padx=6, pady=4)

        ttk.Label(top, text="Address Book").grid(row=1, column=0, sticky=W, padx=(0, 6), pady=4)
        self.address_book_combo = ttk.Combobox(top, textvariable=self.address_book_var, state="readonly", width=120)
        self.address_book_combo.grid(row=1, column=1, sticky="ew", pady=4)
        ttk.Button(top, text="Refresh Address Books", command=self.refresh_address_books).grid(row=1, column=2, padx=6, pady=4)
        top.columnconfigure(1, weight=1)

        # Controls
        controls = ttk.LabelFrame(main, text="Controls", padding=8)
        controls.pack(fill=X, pady=(0, 8))

        ttk.Label(controls, text="Dummy/Test Keywords (comma-separated)").grid(row=0, column=0, sticky=W)
        ttk.Entry(controls, textvariable=self.keywords_var, width=70).grid(row=0, column=1, sticky="ew", padx=6)
        ttk.Checkbutton(controls, text="Dry Run", variable=self.dry_run_var).grid(row=0, column=2, padx=8)

        self.preview_btn = ttk.Button(controls, text="Update Address Book (Build Preview)", command=self.run_build_preview)
        self.preview_btn.grid(row=1, column=0, pady=(8, 0), sticky=W)
        self.apply_btn = ttk.Button(controls, text="Apply Preview", command=self.run_apply_preview)
        self.apply_btn.grid(row=1, column=1, pady=(8, 0), sticky=W)
        self.delete_btn = ttk.Button(controls, text="Delete Contacts by Keyword", command=self.run_delete)
        self.delete_btn.grid(row=1, column=2, pady=(8, 0), sticky=W)
        self.clear_preview_btn = ttk.Button(controls, text="Clear Preview", command=self.clear_preview)
        self.clear_preview_btn.grid(row=1, column=3, pady=(8, 0), sticky=W)
        controls.columnconfigure(1, weight=1)

        # Progress
        progress_frame = ttk.LabelFrame(main, text="Progress", padding=8)
        progress_frame.pack(fill=X, pady=(0, 8))
        self.progress_bar = ttk.Progressbar(progress_frame, mode="determinate", maximum=100, value=0)
        self.progress_bar.pack(fill=X, expand=True)
        ttk.Label(progress_frame, textvariable=self.progress_label_var).pack(anchor=W, pady=(4, 0))

        # Counters
        counters_frame = ttk.LabelFrame(main, text="Summary Counters", padding=8)
        counters_frame.pack(fill=X, pady=(0, 8))
        for idx, key in enumerate(["created", "updated", "skipped", "conflicts", "deleted", "errors"]):
            col = idx * 2
            ttk.Label(counters_frame, text=f"{key.capitalize()}:").grid(row=0, column=col, sticky=W, padx=(0, 4))
            ttk.Label(counters_frame, textvariable=self.counter_vars[key], width=6).grid(row=0, column=col + 1, sticky=W, padx=(0, 14))

        # Preview controls
        preview_controls = ttk.LabelFrame(main, text="Preview Filters / Conflict Actions", padding=8)
        preview_controls.pack(fill=X, pady=(0, 8))
        ttk.Label(preview_controls, text="View").grid(row=0, column=0, sticky=W)
        self.preview_filter_combo = ttk.Combobox(
            preview_controls,
            textvariable=self.preview_filter_var,
            values=["All", "Creates", "Updates", "Conflicts", "Skips"],
            state="readonly",
            width=12,
        )
        self.preview_filter_combo.grid(row=0, column=1, padx=6)
        self.preview_filter_combo.bind("<<ComboboxSelected>>", lambda _e: self.refresh_preview_grid(reset=True))

        ttk.Label(preview_controls, text="Search").grid(row=0, column=2, sticky=W, padx=(10, 0))
        search_entry = ttk.Entry(preview_controls, textvariable=self.preview_search_var, width=40)
        search_entry.grid(row=0, column=3, padx=6, sticky="ew")
        search_entry.bind("<KeyRelease>", lambda _e: self.refresh_preview_grid(reset=True))

        ttk.Button(preview_controls, text="Load More", command=self.load_more_preview_rows).grid(row=0, column=4, padx=4)
        ttk.Button(preview_controls, text="Resolve Conflict → Update", command=self.resolve_selected_conflict_update).grid(row=0, column=5, padx=4)
        ttk.Button(preview_controls, text="Resolve Conflict → Skip", command=self.resolve_selected_conflict_skip).grid(row=0, column=6, padx=4)
        ttk.Button(preview_controls, text="Skip All Remaining Conflicts", command=self.skip_all_conflicts).grid(row=0, column=7, padx=4)
        preview_controls.columnconfigure(3, weight=1)

        # Preview grid + right panel
        center = ttk.Panedwindow(main, orient=tk.HORIZONTAL)
        center.pack(fill=BOTH, expand=True, pady=(0, 8))

        grid_frame = ttk.Frame(center)
        center.add(grid_frame, weight=4)
        details_frame = ttk.Frame(center)
        center.add(details_frame, weight=2)

        columns = (
            "action",
            "account",
            "existing_name",
            "new_name",
            "existing_email",
            "new_email",
            "existing_phone",
            "new_phone",
            "second_phone",
            "notes",
        )
        self.preview_tree = ttk.Treeview(grid_frame, columns=columns, show="headings", height=22)
        headings = {
            "action": "Action",
            "account": "Account Number",
            "existing_name": "Existing Display Name",
            "new_name": "New Display Name",
            "existing_email": "Existing Email",
            "new_email": "New Email",
            "existing_phone": "Existing Main Phone",
            "new_phone": "New Main Phone",
            "second_phone": "Second Phone + Label",
            "notes": "Notes / Reason",
        }
        widths = {
            "action": 120,
            "account": 140,
            "existing_name": 180,
            "new_name": 180,
            "existing_email": 170,
            "new_email": 170,
            "existing_phone": 130,
            "new_phone": 130,
            "second_phone": 160,
            "notes": 280,
        }
        for col in columns:
            self.preview_tree.heading(col, text=headings[col])
            self.preview_tree.column(col, width=widths[col], anchor=W, stretch=(col in {"notes", "existing_name", "new_name"}))

        yscroll = ttk.Scrollbar(grid_frame, orient="vertical", command=self.preview_tree.yview)
        xscroll = ttk.Scrollbar(grid_frame, orient="horizontal", command=self.preview_tree.xview)
        self.preview_tree.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
        self.preview_tree.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        xscroll.grid(row=1, column=0, sticky="ew")
        grid_frame.rowconfigure(0, weight=1)
        grid_frame.columnconfigure(0, weight=1)
        self.preview_tree.bind("<<TreeviewSelect>>", self.on_preview_selection_changed)

        # Conflict details panel
        conflict_box = ttk.LabelFrame(details_frame, text="Conflict Review", padding=8)
        conflict_box.pack(fill=BOTH, expand=True)
        self.conflict_info_var = tk.StringVar(value="Select a Conflict row to review candidates.")
        ttk.Label(conflict_box, textvariable=self.conflict_info_var, wraplength=420, justify=LEFT).pack(fill=X)

        ttk.Label(conflict_box, text="Candidates (select one to resolve as Update)").pack(anchor=W, pady=(8, 4))
        self.candidate_listbox = tk.Listbox(conflict_box, height=12)
        self.candidate_listbox.pack(fill=BOTH, expand=True)

        ttk.Label(conflict_box, text="Tip: unresolved conflicts block Apply Preview.", foreground="#666").pack(anchor=W, pady=(6, 0))

        # Status log
        status_frame = ttk.LabelFrame(main, text="Status / Logs", padding=8)
        status_frame.pack(fill=BOTH, expand=False)
        self.status_text = tk.Text(status_frame, height=10, wrap="word")
        self.status_text.pack(side=LEFT, fill=BOTH, expand=True)
        status_scroll = ttk.Scrollbar(status_frame, orient="vertical", command=self.status_text.yview)
        status_scroll.pack(side=RIGHT, fill=Y)
        self.status_text.configure(yscrollcommand=status_scroll.set)

    def _load_saved_settings(self) -> None:
        self.keywords_var.set(", ".join(self.config_data.get("dummy_keywords", ["test", "duplicate"])))
        self.excel_path_var.set(self.config_data.get("last_excel_path", ""))
        self.dry_run_var.set(bool(self.config_data.get("default_dry_run", True)))

    def save_settings(self) -> None:
        self.config_data["dummy_keywords"] = parse_keywords_csv(self.keywords_var.get()) or ["test", "duplicate"]
        self.config_data["last_excel_path"] = self.excel_path_var.get().strip()
        self.config_data["default_dry_run"] = bool(self.dry_run_var.get())
        self.config_manager.save(self.config_data)

    def _selected_address_book_id(self) -> str:
        return self.address_books_by_label.get(self.address_book_var.get().strip(), "")

    def _append_status(self, text: str) -> None:
        self.status_text.insert(END, text.rstrip() + "\n")
        self.status_text.see(END)

    def _queue_log(self, message: str) -> None:
        self.ui_queue.put(("log", message))

    def _queue_counters(self, counters: Counters) -> None:
        self.ui_queue.put(("counters", counters.to_dict()))

    def _queue_progress(self, payload: dict) -> None:
        self.ui_queue.put(("progress", payload))

    def _set_busy(self, busy: bool) -> None:
        self.is_busy = busy
        state = "disabled" if busy else "normal"
        for btn in [self.preview_btn, self.apply_btn, self.delete_btn, self.clear_preview_btn]:
            btn.configure(state=state)

    def _run_in_thread(self, func) -> None:
        if self.is_busy:
            messagebox.showinfo("Busy", "An operation is already running.")
            return
        self._set_busy(True)
        self.worker_thread = threading.Thread(target=func, daemon=True)
        self.worker_thread.start()

    def _reset_progress(self) -> None:
        if self.progress_indeterminate_running:
            self.progress_bar.stop()
            self.progress_indeterminate_running = False
        self.progress_bar.configure(mode="determinate", maximum=100, value=0)
        self.progress_label_var.set("Idle")

    def _update_progress_ui(self, payload: dict) -> None:
        indeterminate = bool(payload.get("indeterminate"))
        message = str(payload.get("message") or payload.get("phase") or "")
        current = int(payload.get("current") or 0)
        total = int(payload.get("total") or 0)

        if indeterminate:
            if not self.progress_indeterminate_running:
                self.progress_bar.configure(mode="indeterminate")
                self.progress_bar.start(12)
                self.progress_indeterminate_running = True
        else:
            if self.progress_indeterminate_running:
                self.progress_bar.stop()
                self.progress_indeterminate_running = False
            self.progress_bar.configure(mode="determinate")
            if total > 0:
                self.progress_bar.configure(maximum=max(total, 1), value=min(current, total))
            else:
                self.progress_bar.configure(maximum=100, value=min(current, 100))

        if total > 0 and current >= 0:
            self.progress_label_var.set(f"{message} ({current}/{total})")
        else:
            self.progress_label_var.set(message or "Working...")

    def _process_ui_queue(self) -> None:
        try:
            while True:
                kind, payload = self.ui_queue.get_nowait()
                if kind == "log":
                    self._append_status(str(payload))
                elif kind == "counters":
                    for k, v in payload.items():
                        if k in self.counter_vars:
                            self.counter_vars[k].set(str(v))
                elif kind == "progress":
                    self._update_progress_ui(payload)
                elif kind == "address_books":
                    books = payload
                    self.address_books_by_label.clear()
                    labels = []
                    for book in books:
                        label = book.display_label
                        labels.append(label)
                        self.address_books_by_label[label] = book.address_book_id
                    self.address_book_combo["values"] = labels
                    if labels:
                        self.address_book_var.set(labels[0])
                    self._append_status(f"Loaded {len(labels)} address books.")
                elif kind == "preview_ready":
                    preview, counters, preview_log_path = payload
                    self.current_preview = preview
                    self._queue_counters(counters)
                    self.refresh_preview_grid(reset=True)
                    self._append_status(f"Preview built with {len(preview.rows)} rows. Preview log: {preview_log_path}")
                    unresolved = len(preview.unresolved_conflicts())
                    if unresolved:
                        self._append_status(f"{unresolved} conflicts require review before apply.")
                elif kind == "done":
                    log_path = payload.get("log_path", "")
                    if log_path:
                        self._append_status(f"Log/report saved: {log_path}")
                    self._set_busy(False)
                elif kind == "error":
                    self._append_status(str(payload))
                    self._set_busy(False)
                    messagebox.showerror("Error", str(payload).splitlines()[0])
        except queue.Empty:
            pass
        self.after(150, self._process_ui_queue)

    def reset_counters(self) -> None:
        for var in self.counter_vars.values():
            var.set("0")

    def browse_excel(self) -> None:
        path = filedialog.askopenfilename(
            title="Select Excel file",
            filetypes=[("Excel Files", "*.xlsx *.xlsm *.xls")],
        )
        if path:
            self.excel_path_var.set(path)

    def refresh_address_books(self) -> None:
        def worker() -> None:
            try:
                self._queue_progress({"phase": "addr_books", "indeterminate": True, "message": "Loading address books..."})
                books = self.service.api.list_address_books()
                self.ui_queue.put(("address_books", books))
                self.ui_queue.put(("done", {"log_path": ""}))
            except Exception as exc:
                self.ui_queue.put(("error", f"Failed to load address books: {exc}\n{traceback.format_exc()}"))

        self._run_in_thread(worker)

    def clear_preview(self) -> None:
        self.current_preview = None
        self.preview_tree.delete(*self.preview_tree.get_children())
        self.candidate_listbox.delete(0, END)
        self.conflict_info_var.set("Select a Conflict row to review candidates.")
        self.preview_rendered_count = 0
        self._append_status("Preview cleared.")

    def _validate_sync_inputs(self) -> tuple[str, str, list[str]] | None:
        excel_path = self.excel_path_var.get().strip()
        address_book_id = self._selected_address_book_id()
        dummy_keywords = parse_keywords_csv(self.keywords_var.get())

        if not excel_path:
            messagebox.showwarning("Missing Excel", "Please select an Excel file.")
            return None
        if not Path(excel_path).exists():
            messagebox.showwarning("Missing Excel", f"File not found:\n{excel_path}")
            return None
        if not address_book_id:
            messagebox.showwarning("Missing Address Book", "Please refresh and select an address book.")
            return None

        return excel_path, address_book_id, dummy_keywords

    def run_build_preview(self) -> None:
        validated = self._validate_sync_inputs()
        if not validated:
            return
        excel_path, address_book_id, dummy_keywords = validated

        self.reset_counters()
        self.save_settings()
        self._reset_progress()
        self.clear_preview()

        def worker() -> None:
            try:
                self._queue_log("Building preview (no changes applied yet)...")
                preview, counters, preview_log = self.service.build_sync_preview(
                    excel_path=excel_path,
                    address_book_id=address_book_id,
                    dummy_keywords=dummy_keywords,
                    status_cb=self._queue_log,
                    counter_cb=self._queue_counters,
                    progress_cb=self._queue_progress,
                )
                self.ui_queue.put(("preview_ready", (preview, counters, preview_log)))
                self.ui_queue.put(("done", {"log_path": preview_log}))
            except Exception as exc:
                self.ui_queue.put(("error", f"Preview build failed: {exc}\n{traceback.format_exc()}"))

        self._run_in_thread(worker)

    def run_apply_preview(self) -> None:
        if not self.current_preview:
            messagebox.showwarning("No Preview", "Build a preview first.")
            return

        unresolved = self.current_preview.unresolved_conflicts()
        if unresolved:
            messagebox.showwarning(
                "Unresolved Conflicts",
                f"There are {len(unresolved)} unresolved conflicts. Resolve or skip them before applying.",
            )
            return

        dry_run = bool(self.dry_run_var.get())
        if not messagebox.askyesno(
            "Confirm Apply Preview",
            f"This will {'simulate' if dry_run else 'apply'} the previewed changes to Zoom.\nContinue?",
        ):
            return

        self.reset_counters()
        self.save_settings()
        self._reset_progress()

        def worker() -> None:
            try:
                self._queue_log(f"Applying preview (Dry Run={dry_run})...")
                counters, log_path = self.service.apply_sync_preview(
                    preview=self.current_preview,
                    dry_run=dry_run,
                    preserve_existing_second_phone_on_update=bool(self.config_data.get("preserve_existing_second_phone_on_update", True)),
                    status_cb=self._queue_log,
                    counter_cb=self._queue_counters,
                    progress_cb=self._queue_progress,
                )
                self.ui_queue.put(("done", {"log_path": log_path}))
                self._queue_log(f"Apply finished: {counters.to_dict()}")
            except Exception as exc:
                self.ui_queue.put(("error", f"Apply preview failed: {exc}\n{traceback.format_exc()}"))

        self._run_in_thread(worker)

    def run_delete(self) -> None:
        address_book_id = self._selected_address_book_id()
        keywords = parse_keywords_csv(self.keywords_var.get())
        dry_run = bool(self.dry_run_var.get())

        if not address_book_id:
            messagebox.showwarning("Missing Address Book", "Please refresh and select an address book.")
            return
        if not keywords:
            messagebox.showwarning("Missing Keywords", "Provide one or more keywords.")
            return

        if not messagebox.askyesno(
            "Confirm delete-by-keyword",
            f"This will {'simulate ' if dry_run else ''}delete contacts by keyword in the selected address book.\nContinue?",
        ):
            return

        self.reset_counters()
        self.save_settings()
        self._reset_progress()

        def worker() -> None:
            try:
                self._queue_log(f"Starting delete-by-keyword (Dry Run={dry_run}) with keywords: {keywords}")
                counters, log_path = self.service.delete_by_keyword(
                    address_book_id=address_book_id,
                    keywords=keywords,
                    dry_run=dry_run,
                    status_cb=self._queue_log,
                    counter_cb=self._queue_counters,
                    progress_cb=self._queue_progress,
                )
                self.ui_queue.put(("done", {"log_path": log_path}))
                self._queue_log(f"Delete flow complete: {counters.to_dict()}")
            except Exception as exc:
                self.ui_queue.put(("error", f"Delete flow failed: {exc}\n{traceback.format_exc()}"))

        self._run_in_thread(worker)

    # ---------- Preview grid + conflict helpers ----------
    def _preview_rows_filtered(self) -> list[PreviewRow]:
        if not self.current_preview:
            return []
        rows = self.current_preview.rows

        selected_view = self.preview_filter_var.get().strip().lower()
        if selected_view == "creates":
            rows = [r for r in rows if r.effective_action == "create"]
        elif selected_view == "updates":
            rows = [r for r in rows if r.effective_action == "update"]
        elif selected_view == "conflicts":
            rows = [r for r in rows if r.action == "conflict"]
        elif selected_view == "skips":
            rows = [r for r in rows if r.effective_action == "skip"]

        q = self.preview_search_var.get().strip().lower()
        if q:
            def matches(row: PreviewRow) -> bool:
                existing = row.existing or (row.candidates[0] if len(row.candidates) == 1 else None)
                text_parts = [
                    row.incoming.account_number,
                    row.incoming.display_name,
                    row.incoming.email,
                    row.incoming.main_phone,
                    row.incoming.second_phone,
                    row.notes,
                    row.reason,
                    existing.display_name if existing else "",
                    existing.email if existing else "",
                ]
                hay = " | ".join(p for p in text_parts if p).lower()
                return q in hay
            rows = [r for r in rows if matches(r)]
        return rows

    def refresh_preview_grid(self, reset: bool = False) -> None:
        if reset:
            self.preview_rendered_count = 0
            self.preview_tree.delete(*self.preview_tree.get_children())
        rows = self._preview_rows_filtered()
        if self.preview_rendered_count >= len(rows):
            return

        next_count = min(len(rows), self.preview_rendered_count + self.preview_chunk_size)
        for row in rows[self.preview_rendered_count:next_count]:
            existing = row.existing or (row.candidates[0] if len(row.candidates) == 1 else None)
            second_phone_text = ""
            if row.incoming.second_phone:
                lbl = row.incoming.second_phone_label or "other"
                second_phone_text = f"{row.incoming.second_phone} ({lbl})"
            values = (
                row.display_action,
                row.incoming.account_number,
                existing.display_name if existing else "",
                row.incoming.display_name,
                existing.email if existing else "",
                row.incoming.email,
                existing.main_phone if existing else "",
                row.incoming.main_phone,
                second_phone_text,
                row.notes,
            )
            self.preview_tree.insert("", END, iid=row.preview_id, values=values)
        self.preview_rendered_count = next_count

        total_rows = len(rows)
        unresolved = len(self.current_preview.unresolved_conflicts()) if self.current_preview else 0
        self._append_status(f"Preview grid rendered {self.preview_rendered_count}/{total_rows} rows (unresolved conflicts: {unresolved}).")

    def load_more_preview_rows(self) -> None:
        self.refresh_preview_grid(reset=False)

    def on_preview_selection_changed(self, _event=None) -> None:
        if not self.current_preview:
            return
        sel = self.preview_tree.selection()
        self.candidate_listbox.delete(0, END)
        self.preview_candidate_index = []
        if not sel:
            self.conflict_info_var.set("Select a Conflict row to review candidates.")
            return
        row = self.current_preview.get_row(sel[0])
        if not row:
            return

        base = (
            f"Row {row.source_row} | {row.display_action}\n"
            f"Account: {row.incoming.account_number or '(missing)'}\n"
            f"Reason: {row.reason}\n"
            f"Current resolution: {row.resolved_action or 'none'}"
        )
        self.conflict_info_var.set(base)

        if row.action != "conflict":
            self.candidate_listbox.insert(END, "Selected row is not a conflict.")
            return

        if not row.candidates:
            self.candidate_listbox.insert(END, "No candidate contacts found. Use Resolve → Skip.")
            return

        for cand in row.candidates:
            label = (
                f"{cand.display_name} | acct={cand.account_number or '-'} | "
                f"email={cand.email or '-'} | phone={cand.main_phone or '-'} | id={cand.contact_id}"
            )
            self.candidate_listbox.insert(END, label)
            self.preview_candidate_index.append(cand.contact_id)

        if row.resolved_contact_id and row.resolved_contact_id in self.preview_candidate_index:
            idx = self.preview_candidate_index.index(row.resolved_contact_id)
            self.candidate_listbox.selection_set(idx)

    def _selected_preview_row(self) -> PreviewRow | None:
        if not self.current_preview:
            return None
        sel = self.preview_tree.selection()
        if not sel:
            return None
        return self.current_preview.get_row(sel[0])

    def resolve_selected_conflict_update(self) -> None:
        row = self._selected_preview_row()
        if not row:
            messagebox.showinfo("No selection", "Select a preview row first.")
            return
        if row.action != "conflict":
            messagebox.showinfo("Not a conflict", "Selected row is not a conflict.")
            return
        lb_sel = self.candidate_listbox.curselection()
        if not lb_sel or not self.preview_candidate_index:
            messagebox.showwarning("No candidate", "Select a candidate contact in the Conflict Review panel.")
            return
        contact_id = self.preview_candidate_index[lb_sel[0]]
        try:
            self.service.resolve_conflict(self.current_preview, row.preview_id, action="update", selected_contact_id=contact_id)
            self._refresh_single_tree_row(row)
            self.on_preview_selection_changed()
        except Exception as exc:
            messagebox.showerror("Resolve conflict", str(exc))

    def resolve_selected_conflict_skip(self) -> None:
        row = self._selected_preview_row()
        if not row:
            messagebox.showinfo("No selection", "Select a preview row first.")
            return
        if row.action != "conflict":
            messagebox.showinfo("Not a conflict", "Selected row is not a conflict.")
            return
        try:
            self.service.resolve_conflict(self.current_preview, row.preview_id, action="skip")
            self._refresh_single_tree_row(row)
            self.on_preview_selection_changed()
        except Exception as exc:
            messagebox.showerror("Resolve conflict", str(exc))

    def skip_all_conflicts(self) -> None:
        if not self.current_preview:
            return
        count = self.service.skip_all_conflicts(self.current_preview)
        if count <= 0:
            messagebox.showinfo("Conflicts", "No unresolved conflicts found.")
            return
        for row in self.current_preview.rows:
            if self.preview_tree.exists(row.preview_id):
                self._refresh_single_tree_row(row)
        self._append_status(f"Marked {count} conflicts as Skip.")
        self.on_preview_selection_changed()

    def _refresh_single_tree_row(self, row: PreviewRow) -> None:
        if not self.preview_tree.exists(row.preview_id):
            return
        existing = row.existing or row.get_resolved_existing() or (row.candidates[0] if len(row.candidates) == 1 else None)
        second_phone_text = f"{row.incoming.second_phone} ({row.incoming.second_phone_label or 'other'})" if row.incoming.second_phone else ""
        values = (
            row.display_action,
            row.incoming.account_number,
            existing.display_name if existing else "",
            row.incoming.display_name,
            existing.email if existing else "",
            row.incoming.email,
            existing.main_phone if existing else "",
            row.incoming.main_phone,
            second_phone_text,
            row.notes,
        )
        self.preview_tree.item(row.preview_id, values=values)


def main() -> None:
    App().mainloop()


if __name__ == "__main__":
    main()
