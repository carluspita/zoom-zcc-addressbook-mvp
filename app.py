from __future__ import annotations

import shutil
import queue
import threading
import traceback
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from dotenv import load_dotenv

from config_manager import ConfigManager
from excel_parser import infer_mapping_summary
from models import Counters
from service import AddressBookSyncService
from utils import parse_keywords_csv
from zoom_api import ZoomContactCenterApi
from zoom_client import ZoomHttpClient, ZoomOAuthClient


APP_TITLE = "Zoom CC Address Book MVP"


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("980x700")
        self.minsize(900, 650)

        load_dotenv()

        self.config_mgr = ConfigManager("config.json")
        self.app_config = self.config_mgr.load()

        self.ui_queue: "queue.Queue[tuple[str, object]]" = queue.Queue()
        self._worker_thread: threading.Thread | None = None
        self.last_log_path: str = ""

        self.oauth = ZoomOAuthClient()
        self.http = ZoomHttpClient(self.oauth)
        self.api = ZoomContactCenterApi(self.http)
        self.service = AddressBookSyncService(self.api)

        self.address_book_id_by_label: dict[str, str] = {}

        self._build_ui()
        self._prefill_defaults()
        self.after(150, self._drain_queue)

    def _build_ui(self) -> None:
        pad = {"padx": 8, "pady": 5}

        top = ttk.Frame(self)
        top.pack(fill="x", padx=10, pady=10)

        ttk.Label(top, text="Excel File").grid(row=0, column=0, sticky="w", **pad)
        self.excel_path_var = tk.StringVar()
        ttk.Entry(top, textvariable=self.excel_path_var, width=90).grid(row=0, column=1, sticky="ew", **pad)
        ttk.Button(top, text="Browse...", command=self.pick_excel_file).grid(row=0, column=2, **pad)

        ttk.Label(top, text="Address Book").grid(row=1, column=0, sticky="w", **pad)
        self.address_book_var = tk.StringVar()
        self.address_book_combo = ttk.Combobox(top, textvariable=self.address_book_var, width=85, state="readonly")
        self.address_book_combo.grid(row=1, column=1, sticky="ew", **pad)
        ttk.Button(top, text="Refresh Address Books", command=self.refresh_address_books).grid(row=1, column=2, **pad)

        ttk.Label(top, text="Keywords (comma-separated)").grid(row=2, column=0, sticky="w", **pad)
        self.keywords_var = tk.StringVar()
        ttk.Entry(top, textvariable=self.keywords_var, width=90).grid(row=2, column=1, sticky="ew", **pad)

        flags = ttk.Frame(top)
        flags.grid(row=2, column=2, sticky="nw", **pad)
        self.dry_run_var = tk.BooleanVar(value=bool(self.app_config.get("default_dry_run", True)))
        ttk.Checkbutton(flags, text="Dry Run", variable=self.dry_run_var).pack(anchor="w")
        ttk.Button(flags, text="Save Settings", command=self.save_settings).pack(anchor="w", pady=(4, 0))

        actions = ttk.Frame(top)
        actions.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(8, 4))
        ttk.Button(actions, text="Update Address Book", command=self.run_sync).pack(side="left", padx=4)
        ttk.Button(actions, text="Delete Contacts by Keyword", command=self.run_delete).pack(side="left", padx=4)
        ttk.Button(actions, text="Save Last Log As...", command=self.save_last_log_as).pack(side="left", padx=4)
        ttk.Button(actions, text="Show Mapping", command=self.show_mapping).pack(side="left", padx=4)

        counters_frame = ttk.LabelFrame(self, text="Summary Counters")
        counters_frame.pack(fill="x", padx=10, pady=(0, 10))
        self.counter_vars = {k: tk.StringVar(value="0") for k in ["created", "updated", "skipped", "deleted", "errors"]}

        for col, key in enumerate(self.counter_vars.keys()):
            ttk.Label(counters_frame, text=key.capitalize()).grid(row=0, column=col * 2, padx=8, pady=6, sticky="w")
            ttk.Label(counters_frame, textvariable=self.counter_vars[key], width=8).grid(
                row=0, column=col * 2 + 1, padx=4, pady=6, sticky="w"
            )

        status_frame = ttk.LabelFrame(self, text="Status / Progress")
        status_frame.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self.status_text = ScrolledText(status_frame, wrap="word", height=24)
        self.status_text.pack(fill="both", expand=True, padx=8, pady=8)
        self.status_text.configure(state="disabled")

        top.columnconfigure(1, weight=1)

    def _prefill_defaults(self) -> None:
        kw = self.app_config.get("dummy_keywords") or ["test", "duplicate"]
        self.keywords_var.set(", ".join(str(k) for k in kw))

        sample_excel = Path("/mnt/data/Patients - 01-23-26.xlsx")
        if sample_excel.exists():
            self.excel_path_var.set(str(sample_excel))
        elif self.app_config.get("last_excel_path"):
            self.excel_path_var.set(str(self.app_config.get("last_excel_path")))

        self.log_message("App started.")
        self.log_message("Reminder: rotate the Zoom client secret if it was previously exposed.")

    def pick_excel_file(self) -> None:
        path = filedialog.askopenfilename(
            title="Select Excel file",
            filetypes=[("Excel files", "*.xlsx *.xls"), ("All files", "*.*")],
        )
        if path:
            self.excel_path_var.set(path)

    def save_settings(self) -> None:
        self.app_config["dummy_keywords"] = parse_keywords_csv(self.keywords_var.get())
        self.app_config["last_excel_path"] = self.excel_path_var.get().strip()
        self.app_config["default_dry_run"] = bool(self.dry_run_var.get())
        self.config_mgr.save(self.app_config)
        self.log_message("Settings saved to config.json")

    def reset_counters(self) -> None:
        for v in self.counter_vars.values():
            v.set("0")

    def set_counters(self, counters: Counters) -> None:
        for k, val in counters.to_dict().items():
            self.counter_vars[k].set(str(val))

    def log_message(self, message: str) -> None:
        self.status_text.configure(state="normal")
        self.status_text.insert("end", f"{message}\n")
        self.status_text.see("end")
        self.status_text.configure(state="disabled")

    def show_mapping(self) -> None:
        mapping = infer_mapping_summary()
        msg = "\n".join(f"- {src} -> {dst}" for src, dst in mapping.items())
        messagebox.showinfo("Field Mapping (MVP)", msg)

    def save_last_log_as(self) -> None:
        if not self.last_log_path or not Path(self.last_log_path).exists():
            messagebox.showwarning("No log", "No log file available yet.")
            return
        target = filedialog.asksaveasfilename(
            title="Save log as",
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
            initialfile=Path(self.last_log_path).name,
        )
        if not target:
            return
        shutil.copy2(self.last_log_path, target)
        self.log_message(f"Log saved to: {target}")

    def _drain_queue(self) -> None:
        try:
            while True:
                kind, payload = self.ui_queue.get_nowait()
                if kind == "log":
                    self.log_message(str(payload))
                elif kind == "counters" and isinstance(payload, Counters):
                    self.set_counters(payload)
                elif kind == "address_books":
                    labels = list(payload) if isinstance(payload, list) else []
                    self.address_book_combo["values"] = labels
                    if labels and not self.address_book_var.get():
                        self.address_book_var.set(labels[0])
                elif kind == "done":
                    info = payload if isinstance(payload, dict) else {}
                    self.last_log_path = str(info.get("log_path", ""))
                    if self.last_log_path:
                        self.log_message(f"Report: {self.last_log_path}")
                elif kind == "error":
                    self.log_message(f"ERROR: {payload}")
                    messagebox.showerror("Error", str(payload))
        except queue.Empty:
            pass
        self.after(150, self._drain_queue)

    def _queue_log(self, msg: str) -> None:
        self.ui_queue.put(("log", msg))

    def _queue_counters(self, counters: Counters) -> None:
        self.ui_queue.put(("counters", counters))

    def _run_in_thread(self, fn) -> None:
        if self._worker_thread and self._worker_thread.is_alive():
            messagebox.showwarning("Busy", "Another operation is already running.")
            return
        self._worker_thread = threading.Thread(target=fn, daemon=True)
        self._worker_thread.start()

    def _selected_address_book_id(self) -> str:
        label = self.address_book_var.get().strip()
        return self.address_book_id_by_label.get(label, "")

    def refresh_address_books(self) -> None:
        def worker() -> None:
            try:
                self._queue_log("Loading address books from Zoom...")
                books = self.api.list_address_books()
                labels = []
                mapping = {}
                for book in books:
                    label = book.display_label
                    labels.append(label)
                    mapping[label] = book.address_book_id
                self.address_book_id_by_label = mapping
                self.ui_queue.put(("address_books", labels))
                self._queue_log(f"Loaded {len(labels)} address books.")
            except Exception as exc:
                self.ui_queue.put(("error", f"Failed to load address books: {exc}"))

        self._run_in_thread(worker)

    def run_sync(self) -> None:
        excel_path = self.excel_path_var.get().strip()
        address_book_id = self._selected_address_book_id()
        dummy_keywords = parse_keywords_csv(self.keywords_var.get())
        dry_run = bool(self.dry_run_var.get())

        if not excel_path:
            messagebox.showwarning("Missing Excel", "Please select an Excel file.")
            return
        if not address_book_id:
            messagebox.showwarning("Missing Address Book", "Please refresh and select an address book.")
            return

        self.reset_counters()
        self.save_settings()

        def worker() -> None:
            try:
                self._queue_log(f"Starting sync (Dry Run={dry_run})...")
                counters, log_path = self.service.sync_from_excel(
                    excel_path=excel_path,
                    address_book_id=address_book_id,
                    dummy_keywords=dummy_keywords,
                    dry_run=dry_run,
                    status_cb=self._queue_log,
                    counter_cb=self._queue_counters,
                )
                self.ui_queue.put(("done", {"log_path": log_path}))
                self._queue_log(f"Sync complete: {counters.to_dict()}")
            except Exception as exc:
                self.ui_queue.put(("error", f"Sync failed: {exc}\n{traceback.format_exc()}"))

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
            f"This will {'simulate' if dry_run else ''} delete contacts by keyword in the selected address book.\nContinue?",
        ):
            return

        self.reset_counters()
        self.save_settings()

        def worker() -> None:
            try:
                self._queue_log(f"Starting delete-by-keyword (Dry Run={dry_run}) with keywords: {keywords}")
                counters, log_path = self.service.delete_by_keyword(
                    address_book_id=address_book_id,
                    keywords=keywords,
                    dry_run=dry_run,
                    status_cb=self._queue_log,
                    counter_cb=self._queue_counters,
                )
                self.ui_queue.put(("done", {"log_path": log_path}))
                self._queue_log(f"Delete flow complete: {counters.to_dict()}")
            except Exception as exc:
                self.ui_queue.put(("error", f"Delete flow failed: {exc}\n{traceback.format_exc()}"))

        self._run_in_thread(worker)


def main() -> None:
    App().mainloop()


if __name__ == "__main__":
    main()
