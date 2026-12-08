"""CustomTkinter desktop GUI for Yodeck Photo Prep."""

from __future__ import annotations

import os
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Optional

import customtkinter as ctk

from src.config import (
    BATCH_SIZE_OPTIONS,
    BG_COLOR_OPTIONS,
    FORMAT_OPTIONS,
    QUALITY_OPTIONS,
    RESOLUTION_OPTIONS,
    ProcessingConfig,
    load_config,
    save_config,
)
from src.processor import (
    BatchProcessor,
    ProcessingResult,
    clear_existing_batches,
    has_existing_output,
    scan_images,
)


def _format_mb(num_bytes: int) -> str:
    mb = num_bytes / (1024 * 1024)
    return f"{mb:,.1f} MB"


class ExistingOutputDialog(ctk.CTkToplevel):
    """Modal dialog asking how to handle existing files/batches in the output folder."""

    def __init__(self, parent: ctk.CTk, output_folder: str) -> None:
        super().__init__(parent)
        self.title("Output Folder Not Empty")
        self.geometry("460x190")
        self.resizable(False, False)
        self.choice: str = "cancel"

        self.transient(parent)
        self.grab_set()

        msg = (
            "The selected Output Folder already contains existing batch folders or files.\n\n"
            f"{output_folder}\n\n"
            "How would you like to proceed?"
        )
        label = ctk.CTkLabel(
            self,
            text=msg,
            wraplength=420,
            justify="left",
        )
        label.pack(padx=20, pady=(18, 16), fill="x")

        btn_frame = ctk.CTkFrame(self, fg_color="transparent")
        btn_frame.pack(padx=20, pady=(0, 16), fill="x")

        clear_btn = ctk.CTkButton(
            btn_frame,
            text="Clear existing batches",
            fg_color="#C62828",
            hover_color="#9E1F1F",
            command=lambda: self._select("clear"),
        )
        clear_btn.pack(side="left", padx=(0, 8), expand=True, fill="x")

        add_btn = ctk.CTkButton(
            btn_frame,
            text="Add alongside",
            command=lambda: self._select("add"),
        )
        add_btn.pack(side="left", padx=(0, 8), expand=True, fill="x")

        cancel_btn = ctk.CTkButton(
            btn_frame,
            text="Cancel",
            fg_color="gray50",
            hover_color="gray40",
            command=lambda: self._select("cancel"),
        )
        cancel_btn.pack(side="left", expand=True, fill="x")

        self.protocol("WM_DELETE_WINDOW", lambda: self._select("cancel"))
        self.wait_window()

    def _select(self, choice: str) -> None:
        self.choice = choice
        self.destroy()


class ErrorLogDialog(ctk.CTkToplevel):
    """Modal window displaying per-file errors from the last run."""

    def __init__(self, parent: ctk.CTk, errors: list[tuple[str, str]]) -> None:
        super().__init__(parent)
        self.title("Skipped / Failed Files")
        self.geometry("560x340")
        self.transient(parent)
        self.grab_set()

        header = ctk.CTkLabel(
            self,
            text=f"{len(errors)} file(s) could not be processed:",
            font=ctk.CTkFont(size=13, weight="bold"),
        )
        header.pack(anchor="w", padx=16, pady=(14, 6))

        textbox = ctk.CTkTextbox(self, wrap="word")
        textbox.pack(padx=16, pady=(0, 12), fill="both", expand=True)
        for filename, reason in errors:
            textbox.insert("end", f"• {filename}\n  {reason}\n\n")
        textbox.configure(state="disabled")

        close_btn = ctk.CTkButton(self, text="Close", width=100, command=self.destroy)
        close_btn.pack(pady=(0, 14))


class YodeckPhotoPrepApp(ctk.CTk):
    """Main application window for Yodeck Photo Prep."""

    def __init__(self) -> None:
        super().__init__()
        self.title("Yodeck Photo Prep")
        self.geometry("720x680")
        self.minsize(680, 620)

        self.config_data: ProcessingConfig = load_config()
        self.processor = BatchProcessor()
        self._cancel_event: Optional[threading.Event] = None
        self._worker_thread: Optional[threading.Thread] = None
        self._is_running: bool = False
        self._advanced_open: bool = False
        self._last_result: Optional[ProcessingResult] = None
        self._found_count: int = 0

        self._init_vars()
        self._build_ui()
        self._refresh_source_count()

        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _init_vars(self) -> None:
        c = self.config_data
        self.source_var = tk.StringVar(value=c.source_folder)
        self.output_var = tk.StringVar(value=c.output_folder)
        self.include_subfolders_var = tk.BooleanVar(value=c.include_subfolders)

        self.resolution_var = tk.StringVar(value=c.resolution_label)
        self.batch_size_var = tk.StringVar(value=c.batch_size_label)
        self.quality_var = tk.StringVar(value=c.quality_label)
        self.format_var = tk.StringVar(value=c.format_label)
        self.bg_color_var = tk.StringVar(value=c.bg_color_label)

        self.batch_prefix_var = tk.StringVar(value=c.batch_prefix)
        self.auto_rotate_var = tk.BooleanVar(value=c.auto_rotate)
        self.convert_srgb_var = tk.BooleanVar(value=c.convert_srgb)
        self.strip_metadata_var = tk.BooleanVar(value=c.strip_metadata)
        self.never_upscale_var = tk.BooleanVar(value=c.never_upscale)

    def _build_ui(self) -> None:
        self.container = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.container.pack(fill="both", expand=True, padx=14, pady=10)
        self.container.grid_columnconfigure(0, weight=1)

        # Header
        header_frame = ctk.CTkFrame(self.container, fg_color="transparent")
        header_frame.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ctk.CTkLabel(
            header_frame,
            text="Yodeck Photo Prep",
            font=ctk.CTkFont(size=20, weight="bold"),
        ).pack(anchor="w")
        ctk.CTkLabel(
            header_frame,
            text="Resize photos for digital signage and split into upload-ready batch folders.",
            font=ctk.CTkFont(size=12),
            text_color=("gray35", "gray70"),
        ).pack(anchor="w")

        # 1. Folder Selection Section
        self._build_folder_section(row=1)

        # 2. Settings Section
        self._build_settings_section(row=2)

        # 3. Execution & Results Section
        self._build_execution_section(row=3)

    def _build_folder_section(self, row: int) -> None:
        card = ctk.CTkFrame(self.container)
        card.grid(row=row, column=0, sticky="ew", pady=(0, 10))
        card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            card,
            text="1. Folders",
            font=ctk.CTkFont(size=14, weight="bold"),
        ).grid(row=0, column=0, columnspan=3, sticky="w", padx=14, pady=(10, 6))

        # Original Photos Folder
        ctk.CTkLabel(card, text="Original Photos Folder:").grid(
            row=1, column=0, sticky="w", padx=(14, 8), pady=4
        )
        self.source_entry = ctk.CTkEntry(
            card, textvariable=self.source_var, state="readonly"
        )
        self.source_entry.grid(row=1, column=1, sticky="ew", pady=4)
        self.source_browse_btn = ctk.CTkButton(
            card, text="Browse...", width=96, command=self._browse_source
        )
        self.source_browse_btn.grid(row=1, column=2, padx=(8, 14), pady=4)

        # Subfolders checkbox + live count label
        sub_row = ctk.CTkFrame(card, fg_color="transparent")
        sub_row.grid(row=2, column=1, columnspan=2, sticky="ew", padx=(0, 14), pady=(0, 4))
        self.subfolders_cb = ctk.CTkCheckBox(
            sub_row,
            text="Include subfolders",
            variable=self.include_subfolders_var,
            command=self._refresh_source_count,
        )
        self.subfolders_cb.pack(side="left")

        self.count_label = ctk.CTkLabel(
            sub_row,
            text="No folder selected",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=("#1F6AA5", "#5BA8E6"),
        )
        self.count_label.pack(side="right")

        # Output Folder
        ctk.CTkLabel(card, text="Output Folder (Batches):").grid(
            row=3, column=0, sticky="w", padx=(14, 8), pady=(4, 12)
        )
        self.output_entry = ctk.CTkEntry(
            card, textvariable=self.output_var, state="readonly"
        )
        self.output_entry.grid(row=3, column=1, sticky="ew", pady=(4, 12))
        self.output_browse_btn = ctk.CTkButton(
            card, text="Browse...", width=96, command=self._browse_output
        )
        self.output_browse_btn.grid(row=3, column=2, padx=(8, 14), pady=(4, 12))

    def _build_settings_section(self, row: int) -> None:
        card = ctk.CTkFrame(self.container)
        card.grid(row=row, column=0, sticky="ew", pady=(0, 10))
        card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            card,
            text="2. Settings",
            font=ctk.CTkFont(size=14, weight="bold"),
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=14, pady=(10, 6))

        dropdown_specs = [
            ("Screen Size (Max Resolution):", self.resolution_var, list(RESOLUTION_OPTIONS.keys())),
            ("Batch Size (Files per Folder):", self.batch_size_var, list(BATCH_SIZE_OPTIONS.keys())),
            ("Image Quality:", self.quality_var, list(QUALITY_OPTIONS.keys())),
            ("Output Format:", self.format_var, list(FORMAT_OPTIONS.keys())),
            ("Transparency Background:", self.bg_color_var, list(BG_COLOR_OPTIONS.keys())),
        ]

        self._setting_widgets: list[ctk.CTkBaseClass] = []
        for idx, (label_text, var, values) in enumerate(dropdown_specs, start=1):
            ctk.CTkLabel(card, text=label_text).grid(
                row=idx, column=0, sticky="w", padx=(14, 12), pady=4
            )
            menu = ctk.CTkOptionMenu(card, variable=var, values=values)
            menu.grid(row=idx, column=1, sticky="ew", padx=(0, 14), pady=4)
            self._setting_widgets.append(menu)

        # Collapsible Advanced Options toggle
        self.adv_toggle_btn = ctk.CTkButton(
            card,
            text="▸ Advanced Options",
            anchor="w",
            fg_color="transparent",
            text_color=("gray20", "gray85"),
            hover_color=("gray85", "gray25"),
            height=28,
            command=self._toggle_advanced,
        )
        self.adv_toggle_btn.grid(
            row=6, column=0, columnspan=2, sticky="ew", padx=10, pady=(6, 8)
        )

        # Collapsible Advanced Options body (hidden by default)
        self.adv_frame = ctk.CTkFrame(card, fg_color=("gray90", "gray18"))
        self.adv_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(self.adv_frame, text="Batch Folder Prefix:").grid(
            row=0, column=0, sticky="w", padx=(12, 8), pady=(10, 6)
        )
        self.prefix_entry = ctk.CTkEntry(
            self.adv_frame, textvariable=self.batch_prefix_var, width=160
        )
        self.prefix_entry.grid(row=0, column=1, sticky="w", padx=(0, 12), pady=(10, 6))
        self._setting_widgets.append(self.prefix_entry)

        cb_specs = [
            ("Auto-rotate photos (fix sideways phone photos)", self.auto_rotate_var),
            ("Convert colors to sRGB", self.convert_srgb_var),
            ("Strip camera/GPS metadata", self.strip_metadata_var),
            ("Never upscale smaller images", self.never_upscale_var),
        ]
        for idx, (text, var) in enumerate(cb_specs, start=1):
            cb = ctk.CTkCheckBox(self.adv_frame, text=text, variable=var)
            cb.grid(row=idx, column=0, columnspan=2, sticky="w", padx=12, pady=3)
            self._setting_widgets.append(cb)

        self.reset_btn = ctk.CTkButton(
            self.adv_frame,
            text="Reset to Defaults",
            width=140,
            fg_color="gray50",
            hover_color="gray40",
            command=self._reset_defaults,
        )
        self.reset_btn.grid(
            row=len(cb_specs) + 1, column=0, columnspan=2, sticky="w", padx=12, pady=(8, 10)
        )
        self._setting_widgets.append(self.reset_btn)

    def _build_execution_section(self, row: int) -> None:
        card = ctk.CTkFrame(self.container)
        card.grid(row=row, column=0, sticky="ew", pady=(0, 6))
        card.grid_columnconfigure(0, weight=1)

        # Action buttons row
        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 8))

        self.process_btn = ctk.CTkButton(
            btn_row,
            text="Process Photos",
            height=40,
            font=ctk.CTkFont(size=14, weight="bold"),
            command=self._start_processing,
        )
        self.process_btn.pack(side="left", expand=True, fill="x", padx=(0, 8))

        self.cancel_btn = ctk.CTkButton(
            btn_row,
            text="Cancel",
            height=40,
            width=110,
            fg_color="gray50",
            hover_color="gray40",
            state="disabled",
            command=self._cancel_processing,
        )
        self.cancel_btn.pack(side="left")

        # Progress bar & status line
        self.progress_bar = ctk.CTkProgressBar(card)
        self.progress_bar.grid(row=1, column=0, sticky="ew", padx=14, pady=(2, 4))
        self.progress_bar.set(0)

        self.status_label = ctk.CTkLabel(
            card,
            text="Ready to process photos.",
            font=ctk.CTkFont(size=12),
            text_color=("gray30", "gray75"),
        )
        self.status_label.grid(row=2, column=0, sticky="w", padx=14, pady=(0, 10))

        # Results summary panel (hidden until a run completes)
        self.results_frame = ctk.CTkFrame(card, fg_color=("gray90", "gray18"))
        self.results_frame.grid_columnconfigure(0, weight=1)

        self.results_summary_label = ctk.CTkLabel(
            self.results_frame,
            text="",
            justify="left",
            font=ctk.CTkFont(size=12),
        )
        self.results_summary_label.grid(
            row=0, column=0, sticky="w", padx=12, pady=(10, 8)
        )

        res_btn_row = ctk.CTkFrame(self.results_frame, fg_color="transparent")
        res_btn_row.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 10))

        self.open_output_btn = ctk.CTkButton(
            res_btn_row,
            text="Open Output Folder",
            command=self._open_output_folder,
        )
        self.open_output_btn.pack(side="left", padx=(0, 8))

        self.error_log_btn = ctk.CTkButton(
            res_btn_row,
            text="View Error Log",
            fg_color="#C62828",
            hover_color="#9E1F1F",
            command=self._view_error_log,
        )
        # Packed only when errors exist

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------

    def _toggle_advanced(self) -> None:
        self._advanced_open = not self._advanced_open
        if self._advanced_open:
            self.adv_toggle_btn.configure(text="▾ Advanced Options")
            self.adv_frame.grid(
                row=7, column=0, columnspan=2, sticky="ew", padx=14, pady=(0, 12)
            )
        else:
            self.adv_toggle_btn.configure(text="▸ Advanced Options")
            self.adv_frame.grid_forget()

    def _browse_source(self) -> None:
        initial = self.source_var.get() or str(Path.home())
        selected = filedialog.askdirectory(
            title="Select Original Photos Folder", initialdir=initial
        )
        if selected:
            self.source_var.set(selected)
            self._refresh_source_count()

    def _browse_output(self) -> None:
        initial = self.output_var.get() or self.source_var.get() or str(Path.home())
        selected = filedialog.askdirectory(
            title="Select Output Folder (Batches)", initialdir=initial
        )
        if selected:
            self.output_var.set(selected)

    def _refresh_source_count(self) -> None:
        src = self.source_var.get().strip()
        if not src or not Path(src).is_dir():
            self._found_count = 0
            self.count_label.configure(text="No folder selected")
            return

        files = scan_images(src, self.include_subfolders_var.get())
        self._found_count = len(files)
        noun = "image" if self._found_count == 1 else "images"
        self.count_label.configure(text=f"{self._found_count:,} {noun} found")

    def _reset_defaults(self) -> None:
        defaults = ProcessingConfig(
            source_folder=self.source_var.get(),
            output_folder=self.output_var.get(),
        )
        self.include_subfolders_var.set(defaults.include_subfolders)
        self.resolution_var.set(defaults.resolution_label)
        self.batch_size_var.set(defaults.batch_size_label)
        self.quality_var.set(defaults.quality_label)
        self.format_var.set(defaults.format_label)
        self.bg_color_var.set(defaults.bg_color_label)
        self.batch_prefix_var.set(defaults.batch_prefix)
        self.auto_rotate_var.set(defaults.auto_rotate)
        self.convert_srgb_var.set(defaults.convert_srgb)
        self.strip_metadata_var.set(defaults.strip_metadata)
        self.never_upscale_var.set(defaults.never_upscale)
        self._refresh_source_count()

    def _collect_config(self) -> ProcessingConfig:
        return ProcessingConfig(
            source_folder=self.source_var.get().strip(),
            output_folder=self.output_var.get().strip(),
            include_subfolders=self.include_subfolders_var.get(),
            resolution_label=self.resolution_var.get(),
            batch_size_label=self.batch_size_var.get(),
            quality_label=self.quality_var.get(),
            format_label=self.format_var.get(),
            bg_color_label=self.bg_color_var.get(),
            batch_prefix=self.batch_prefix_var.get(),
            auto_rotate=self.auto_rotate_var.get(),
            convert_srgb=self.convert_srgb_var.get(),
            strip_metadata=self.strip_metadata_var.get(),
            never_upscale=self.never_upscale_var.get(),
        )

    def _set_controls_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        self.source_browse_btn.configure(state=state)
        self.output_browse_btn.configure(state=state)
        self.subfolders_cb.configure(state=state)
        for widget in self._setting_widgets:
            widget.configure(state=state)
        self.process_btn.configure(state=state)
        self.cancel_btn.configure(state="disabled" if enabled else "normal")

    def _start_processing(self) -> None:
        if self._is_running:
            return

        cfg = self._collect_config()
        if not cfg.source_folder or not Path(cfg.source_folder).is_dir():
            messagebox.showwarning(
                "Select Source Folder",
                "Please select a valid Original Photos Folder first.",
            )
            return
        if not cfg.output_folder:
            messagebox.showwarning(
                "Select Output Folder",
                "Please select an Output Folder (Batches) first.",
            )
            return

        # Prevent Source and Output from being the exact same folder
        try:
            if Path(cfg.source_folder).resolve() == Path(cfg.output_folder).resolve():
                messagebox.showerror(
                    "Invalid Folder Selection",
                    "Original Photos Folder and Output Folder cannot be the same folder.\n\n"
                    "Please choose a separate Output Folder so original photos stay untouched.",
                )
                return
        except OSError:
            pass

        self._refresh_source_count()
        if self._found_count == 0:
            messagebox.showinfo(
                "No Images Found",
                "No supported image files were found in the selected folder.",
            )
            return

        # Check if output folder already has Batch_* folders or files
        if has_existing_output(cfg.output_folder, cfg.sanitized_batch_prefix):
            dialog = ExistingOutputDialog(self, cfg.output_folder)
            if dialog.choice == "cancel":
                return
            if dialog.choice == "clear":
                try:
                    clear_existing_batches(cfg.output_folder, cfg.sanitized_batch_prefix)
                except Exception as exc:
                    messagebox.showerror(
                        "Could Not Clear Output Folder",
                        f"Failed to clear existing batches:\n{exc}",
                    )
                    return

        # Save preferences
        save_config(cfg)

        # Prepare UI for background run
        self._is_running = True
        self._cancel_event = threading.Event()
        self.results_frame.grid_forget()
        self.progress_bar.set(0)
        self.status_label.configure(text=f"Starting... (0 of {self._found_count:,})")
        self._set_controls_enabled(False)

        self._worker_thread = threading.Thread(
            target=self._run_worker, args=(cfg,), daemon=True
        )
        self._worker_thread.start()

    def _run_worker(self, cfg: ProcessingConfig) -> None:
        def on_progress(completed: int, total: int, filename: str) -> None:
            self.after(0, self._update_progress, completed, total, filename)

        result = self.processor.run(
            cfg,
            progress_callback=on_progress,
            cancel_event=self._cancel_event,
        )
        self.after(0, self._on_processing_done, result)

    def _update_progress(self, completed: int, total: int, filename: str) -> None:
        if total > 0:
            self.progress_bar.set(completed / total)
        self.status_label.configure(
            text=f"Processing {completed:,} of {total:,}: {filename}..."
        )

    def _cancel_processing(self) -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()
            self.status_label.configure(text="Cancelling...")
            self.cancel_btn.configure(state="disabled")

    def _on_processing_done(self, result: ProcessingResult) -> None:
        self._is_running = False
        self._last_result = result
        self._set_controls_enabled(True)

        if result.cancelled:
            self.status_label.configure(
                text=f"Cancelled after processing {result.processed_count:,} of {result.total_files:,} photos."
            )
        else:
            self.progress_bar.set(1.0)
            self.status_label.configure(
                text=f"Done! Processed {result.processed_count:,} of {result.total_files:,} photos."
            )

        # Build results summary text
        lines: list[str] = []
        if result.failed_count > 0:
            lines.append(
                f"Files: {result.processed_count:,} processed, {result.failed_count:,} skipped/failed"
            )
        else:
            lines.append(f"Files: {result.processed_count:,} processed (0 errors)")

        if result.processed_count > 0:
            orig_str = _format_mb(result.total_original_bytes)
            out_str = _format_mb(result.total_output_bytes)
            pct = result.reduction_percent
            if pct >= 0:
                lines.append(f"Size: Original: {orig_str} → Resized: {out_str} ({pct:.1f}% smaller)")
            else:
                lines.append(f"Size: Original: {orig_str} → Resized: {out_str} ({abs(pct):.1f}% larger)")

        if result.batches_created:
            count = len(result.batches_created)
            noun = "folder" if count == 1 else "folders"
            if count == 1:
                lines.append(f"Batches: 1 {noun} created ({result.batches_created[0]})")
            else:
                lines.append(
                    f"Batches: {count} {noun} created ({result.batches_created[0]} to {result.batches_created[-1]})"
                )
        elif result.processed_count > 0:
            lines.append("Batches: Saved directly to Output Folder (No Batching)")

        self.results_summary_label.configure(text="\n".join(lines))

        if result.failed_count > 0:
            self.error_log_btn.pack(side="left")
        else:
            self.error_log_btn.pack_forget()

        self.results_frame.grid(row=3, column=0, sticky="ew", padx=14, pady=(0, 12))

    def _open_output_folder(self) -> None:
        out = self.output_var.get().strip()
        if out and Path(out).is_dir():
            os.startfile(out)

    def _view_error_log(self) -> None:
        if self._last_result and self._last_result.errors:
            ErrorLogDialog(self, self._last_result.errors)

    def _on_close(self) -> None:
        if self._is_running:
            if not messagebox.askyesno(
                "Processing in Progress",
                "Photos are still being processed. Cancel and exit?",
            ):
                return
            if self._cancel_event is not None:
                self._cancel_event.set()
        save_config(self._collect_config())
        self.destroy()
