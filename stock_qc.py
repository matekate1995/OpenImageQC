"""Cross-platform Tkinter UI for OpenImageQC · API. Run: python stock_qc.py"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageDraw, ImageFont, ImageTk

from qc_engine import CATEGORIES, EXTENSIONS, PRICES, QualityEngine, Settings, display_image, files_in

BG = "#f6f8fc"
WHITE = "#ffffff"
TEXT = "#1b2533"
SUBTLE = "#667085"
BLUE = "#165947"
BORDER = "#dde4ee"
LABELS = {"GOOD": "Хорошо", "REVIEW": "Проверить", "BAD": "Дефект", "ERROR": "Ошибка"}
CTGS = {"none": "—", "hands": "Руки", "face": "Лицо", "anatomy": "Анатомия",
        "artifacts": "Артефакты", "objects": "Предметы", "text": "Текст", "other": "Другое", "error": "Ошибка"}
STATUS_COLOR = {"GOOD": "#0d7b47", "REVIEW": "#a86a05", "BAD": "#b72237", "ERROR": "#6f42c1"}


def open_in_os(path: Path):
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    elif os.name == "nt":
        os.startfile(str(path))
    else:
        subprocess.Popen(["xdg-open", str(path)])


class Application(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("OpenImageQC · API · проверка изображений")
        self.minsize(960, 690)
        self.geometry("1130x790")
        self.configure(bg=BG)
        self.queue = queue.Queue()
        self.worker = None
        self.stop_event = threading.Event()
        self.image_files: list[Path] = []
        self.records: list[dict] = []
        self.loaded_output: Path | None = None
        self.by_item: dict[str, dict] = {}
        self.original_preview = None
        self.current_image_path = None
        self.running = False
        self.counts = {s: 0 for s in CATEGORIES}
        self.var_folder = tk.StringVar()
        self.var_out = tk.StringVar()
        self.var_key = tk.StringVar(value=os.environ.get("OPENAI_API_KEY", ""))
        self.var_model = tk.StringVar(value="gpt-5.4-mini")
        self.var_size = tk.StringVar(value="768")
        self.var_test = tk.StringVar(value="30")
        self.var_budget = tk.StringVar(value="3.00")
        self.var_second = tk.BooleanVar(value=True)
        self.var_move = tk.BooleanVar(value=False)
        self.var_mediapipe = tk.BooleanVar(value=False)
        self.var_deep = tk.BooleanVar(value=False)
        self.var_recursive = tk.BooleanVar(value=True)
        self.var_filter = tk.StringVar(value="ВСЕ")
        self.var_info = tk.StringVar(value="Выберите папку с изображениями")
        self.var_api_price = tk.StringVar(value="")
        self.var_stat = tk.StringVar(value="Проверено: 0  |  GOOD: 0  |  REVIEW: 0  |  BAD: 0  |  ERROR: 0  |  API: $0.0000")
        self._style()
        self._layout()
        self.var_model.trace_add("write", lambda *_: self._update_price())
        self._update_price()
        self.after(100, self._poll)
        self.protocol("WM_DELETE_WINDOW", self._close)

    def _style(self):
        sty = ttk.Style(self)
        try:
            sty.theme_use("clam")
        except tk.TclError:
            pass
        sty.configure("TFrame", background=BG)
        sty.configure("White.TFrame", background=WHITE)
        sty.configure("TLabel", background=BG, foreground=TEXT, font=("Arial", 10))
        sty.configure("White.TLabel", background=WHITE, foreground=TEXT, font=("Arial", 10))
        sty.configure("Title.TLabel", background=BG, foreground=TEXT, font=("Arial", 21, "bold"))
        sty.configure("Hint.TLabel", background=BG, foreground=SUBTLE, font=("Arial", 9))
        sty.configure("Info.TLabel", background=WHITE, foreground=SUBTLE, font=("Arial", 9))
        sty.configure("TButton", padding=(11, 7), font=("Arial", 9))
        sty.configure("Accent.TButton", background=BLUE, foreground="white", padding=(15, 8), font=("Arial", 10, "bold"))
        sty.map("Accent.TButton", background=[("disabled", "#a9b7ce"), ("active", "#1d4ed8")])
        sty.configure("TEntry", padding=(6, 5))
        sty.configure("TCombobox", padding=4)
        sty.configure("Treeview", background=WHITE, fieldbackground=WHITE, foreground=TEXT, rowheight=31, font=("Arial", 9))
        sty.configure("Treeview.Heading", font=("Arial", 9, "bold"), padding=6)
        sty.map("Treeview", background=[("selected", "#dbeafe")], foreground=[("selected", TEXT)])
        sty.configure("TProgressbar", thickness=15, background=BLUE)
        sty.configure("TCheckbutton", background=WHITE, foreground=TEXT, font=("Arial", 9))

    def _layout(self):
        top = ttk.Frame(self)
        top.pack(fill="x", padx=22, pady=(16, 8))
        ttk.Label(top, text="OpenImageQC", style="Title.TLabel").pack(anchor="w")
        ttk.Label(top, text="Проверка через OpenAI API. По умолчанию оригиналы остаются на месте.", style="Hint.TLabel").pack(anchor="w", pady=(3, 0))

        settings = ttk.Frame(self, style="White.TFrame", padding=14)
        settings.pack(fill="x", padx=22, pady=(4, 8))
        settings.columnconfigure(1, weight=1)
        settings.columnconfigure(3, weight=1)
        self._row(settings, 0, "Папка с фото", self.var_folder, lambda: self._choose_folder(), "Выбрать…", readonly=True)
        self._row(settings, 1, "Папка отчётов", self.var_out, self._show_out, "Открыть…", readonly=True)
        self._row(settings, 2, "OpenAI API-ключ", self.var_key, None, "", mask="•")

        ttk.Label(settings, text="Модель", style="White.TLabel").grid(row=3, column=0, sticky="w", pady=6, padx=(0, 9))
        models = ttk.Combobox(settings, textvariable=self.var_model, values=list(PRICES), state="readonly", width=19)
        models.grid(row=3, column=1, sticky="w")
        ttk.Label(settings, text="Размер для AI", style="White.TLabel").grid(row=3, column=2, sticky="e", padx=(12, 10))
        ttk.Combobox(settings, textvariable=self.var_size, values=["512", "768", "1024", "1280"], state="readonly", width=8).grid(row=3, column=3, sticky="w")

        opts = ttk.Frame(settings, style="White.TFrame")
        opts.grid(row=4, column=0, columnspan=4, sticky="ew", pady=(4, 0))
        ttk.Checkbutton(opts, text="Уточнять подозрительные области", variable=self.var_second).pack(side="left", padx=(0, 18))
        ttk.Checkbutton(opts, text="MediaPipe: руки/лица (опционально)", variable=self.var_mediapipe).pack(side="left", padx=(0, 18))
        ttk.Checkbutton(opts, text="Все подпапки", variable=self.var_recursive).pack(side="left")
        ttk.Checkbutton(settings, text="Перемещать оригиналы в GOOD / REVIEW / BAD после оценки", variable=self.var_move).grid(row=6, column=0, columnspan=4, sticky="w")
        opts2 = ttk.Frame(settings, style="White.TFrame")
        opts2.grid(row=5, column=0, columnspan=4, sticky="ew", pady=(5, 0))
        ttk.Checkbutton(opts2, text="Глубокая проверка рук даже в GOOD (дороже; нужен MediaPipe)", variable=self.var_deep).pack(side="left")
        ttk.Label(opts2, textvariable=self.var_api_price, style="Info.TLabel").pack(side="right")
        tk.Spinbox(opts2, from_=0.1, to=100.0, increment=0.5, width=6, textvariable=self.var_budget).pack(side="right", padx=(3, 15))
        ttk.Label(opts2, text="Бюджет ≈ $", style="Info.TLabel").pack(side="right")

        actions = ttk.Frame(self)
        actions.pack(fill="x", padx=22, pady=6)
        self.test_btn = ttk.Button(actions, text="Тестовая проверка", command=self._start_test)
        self.test_btn.pack(side="left", padx=(0, 6))
        ttk.Label(actions, text="первые", style="TLabel").pack(side="left", padx=(7, 4))
        tk.Spinbox(actions, from_=1, to=10000, width=5, textvariable=self.var_test).pack(side="left", padx=(0, 7))
        ttk.Label(actions, text="файлов", style="TLabel").pack(side="left", padx=(0, 20))
        self.start_btn = ttk.Button(actions, text="▶ Проверить все", style="Accent.TButton", command=self._start_all)
        self.start_btn.pack(side="left", padx=(0, 7))
        self.stop_btn = ttk.Button(actions, text="■ Остановить", command=self._stop, state="disabled")
        self.stop_btn.pack(side="left", padx=(0, 7))
        ttk.Button(actions, text="Папка результатов", command=self._show_out).pack(side="right")
        ttk.Button(actions, text="Обновить список", command=self._scan).pack(side="right", padx=6)

        progress_panel = ttk.Frame(self)
        progress_panel.pack(fill="x", padx=22, pady=(3, 7))
        ttk.Label(progress_panel, textvariable=self.var_info, style="Hint.TLabel").pack(anchor="w")
        self.bar = ttk.Progressbar(progress_panel, mode="determinate", maximum=100)
        self.bar.pack(fill="x", pady=(5, 5))
        ttk.Label(progress_panel, textvariable=self.var_stat).pack(anchor="w")

        book = ttk.Notebook(self)
        book.pack(fill="both", expand=True, padx=22, pady=(4, 20))
        page_results = ttk.Frame(book, padding=8)
        page_log = ttk.Frame(book, padding=8)
        book.add(page_results, text="  Результаты и превью  ")
        book.add(page_log, text="  Журнал  ")
        page_results.rowconfigure(1, weight=1)
        page_results.columnconfigure(0, weight=4)
        page_results.columnconfigure(1, weight=3)

        filter_line = ttk.Frame(page_results)
        filter_line.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 7))
        ttk.Label(filter_line, text="Показывать:").pack(side="left", padx=(0, 7))
        cb = ttk.Combobox(filter_line, textvariable=self.var_filter, values=["ВСЕ", *CATEGORIES], width=12, state="readonly")
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", lambda *_: self._refresh_table())
        ttk.Button(filter_line, text="Открыть выбранный оригинал", command=self._open_selected).pack(side="right")

        left = ttk.Frame(page_results)
        left.grid(row=1, column=0, sticky="nsew", padx=(0, 10))
        left.columnconfigure(0, weight=1)
        left.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(left, columns=("file", "status", "category", "reason", "cost"), show="headings", selectmode="browse")
        specs = [("file", "Файл", 190), ("status", "Статус", 78), ("category", "Тип", 75), ("reason", "Причина", 205), ("cost", "$", 66)]
        for name, label, width in specs:
            self.tree.heading(name, text=label)
            self.tree.column(name, width=width, anchor="w", minwidth=60, stretch=(name in ("file", "reason")))
        self.tree.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=sb.set)
        for s, col in STATUS_COLOR.items():
            self.tree.tag_configure(s, foreground=col)
        self.tree.bind("<<TreeviewSelect>>", lambda *_: self._preview_selected())
        self.tree.bind("<Double-1>", lambda *_: self._open_selected())

        right = ttk.Frame(page_results, style="White.TFrame", padding=10)
        right.grid(row=1, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(0, weight=1)
        self.preview = tk.Label(right, bg="#e7edf5", fg=SUBTLE, text="Выберите файл в таблице", font=("Arial", 11))
        self.preview.grid(row=0, column=0, sticky="nsew")
        self.preview.bind("<Configure>", lambda *_: self._render_preview())
        self.details = ttk.Label(right, text="Статус и описание появятся здесь", style="Info.TLabel", wraplength=315, justify="left")
        self.details.grid(row=1, column=0, sticky="ew", pady=(11, 3))

        self.logbox = tk.Text(page_log, bg=WHITE, fg=TEXT, wrap="word", height=15, font=("Consolas", 10), relief="flat")
        self.logbox.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(page_log, orient="vertical", command=self.logbox.yview)
        scroll.pack(side="right", fill="y")
        self.logbox.config(yscrollcommand=scroll.set, state="disabled")
        self._log("Готово. API-ключ используется только в памяти и не записывается в отчёт.")

    def _row(self, parent, row, title, var, handler, button_label, mask=None, readonly=False):
        ttk.Label(parent, text=title, style="White.TLabel").grid(row=row, column=0, sticky="w", padx=(0, 9), pady=5)
        inp = ttk.Entry(parent, textvariable=var, show=mask or "", state="readonly" if readonly else "normal")
        inp.grid(row=row, column=1, columnspan=2, sticky="ew", padx=(0, 9))
        if button_label:
            ttk.Button(parent, text=button_label, command=handler).grid(row=row, column=3, sticky="w")
        else:
            ttk.Label(parent, text="platform.openai.com/api-keys", style="Info.TLabel").grid(row=row, column=3, sticky="w")

    def _update_price(self):
        pin, pout = PRICES[self.var_model.get()]
        self.var_api_price.set(f"API: ${pin}/млн вход · ${pout}/млн выход")

    def _choose_folder(self):
        if self.running:
            return
        directory = filedialog.askdirectory(title="Выберите папку с изображениями")
        if directory:
            self.var_folder.set(directory)
            self.var_out.set(str(Path(directory) / "QC_results"))
            self._scan()

    def _scan(self):
        self.image_files = []
        if not self.var_folder.get().strip():
            return
        try:
            root = Path(self.var_folder.get()).expanduser().resolve()
            if not root.is_dir():
                return
            output = root / "QC_results"
            self.var_out.set(str(output))
            self.image_files = files_in(root, output, self.var_recursive.get())
            if self.loaded_output != output:
                self._load_existing()
            self.var_info.set(f"Ожидают проверки: {len(self.image_files)}. Режим сортировки можно изменить до запуска.")
        except Exception as exc:
            messagebox.showerror("Ошибка чтения папки", str(exc))

    def _load_existing(self):
        self.loaded_output = Path(self.var_out.get()).expanduser().resolve()
        self.records = []
        self._refresh_table()
        self._statistics()
        p = Path(self.var_out.get()) / "results.json"
        if p.is_file():
            try:
                arr = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(arr, list):
                    self.records = arr
                    self._refresh_table()
                    self._statistics()
                    self._log(f"Загружен предыдущий отчёт: {len(arr)} записей")
            except Exception as exc:
                self._log(f"Не удалось открыть старый отчёт: {exc}")

    def _validate(self):
        self._scan()
        if not self.image_files:
            messagebox.showwarning("Нет файлов", "Сначала выберите папку с JPG, PNG, WEBP, TIFF или BMP")
            return False
        if not self.var_key.get().strip():
            messagebox.showwarning("Нужен API-ключ", "Укажите OpenAI API-ключ. Подписка ChatGPT не заменяет API-баланс.")
            return False
        try:
            budget = float(self.var_budget.get().replace(",", "."))
            if not (0.01 <= budget <= 1000):
                raise ValueError()
        except ValueError:
            messagebox.showwarning("Лимит API", "Укажите сумму от $0.01 до $1000")
            return False
        if self.var_deep.get() and not (self.var_second.get() and self.var_mediapipe.get()):
            messagebox.showwarning("Настройка", "Глубокая проверка требует включить уточнение областей и MediaPipe")
            return False
        return True

    def _start_test(self):
        try:
            limit = max(1, int(self.var_test.get()))
        except ValueError:
            messagebox.showerror("Ошибка", "Введите корректное число файлов")
            return
        self._start(limit)

    def _start_all(self):
        self._start(None)

    def _start(self, limit):
        if self.running or not self._validate():
            return
        paths = self.image_files if limit is None else self.image_files[:limit]
        pin, pout = PRICES[self.var_model.get()]
        approx = len(paths) * (750 * pin + 110 * pout) / 1_000_000
        action = ("ВНИМАНИЕ! Оригиналы будут перемещены в GOOD / REVIEW / BAD. Сначала сохраните резервную копию."
                  if self.var_move.get() else "Только отчёт. Оригиналы останутся на месте.")
        if (Path(self.var_folder.get()).expanduser().resolve() / "QC_results").is_symlink():
            messagebox.showwarning("Папка отчётов", "QC_results не должна быть символической ссылкой.")
            return
        if not messagebox.askokcancel("Проверка через API", f"Файлов: {len(paths)}\nМодель: {self.var_model.get()}\n"
                                        f"Очень грубая оценка базовой проверки: ${approx:.2f}\n"
                                        "Повторные проверки добавят расходы.\n\n"
                                        f"Ориентир расходов за запуск: ${float(self.var_budget.get().replace(',', '.')):.2f}\n\n"
                                        f"{action}\n\n"
                                        "Уменьшенные копии отправляются в OpenAI API. Продолжить?"):
            return
        self.running = True
        self.stop_event.clear()
        # Keep previous results visible: test mode may have already moved 30 images.
        self.bar["value"] = 0
        self.start_btn.configure(state="disabled")
        self.test_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        root = Path(self.var_folder.get()).expanduser().resolve()
        output = Path(self.var_out.get()).expanduser().resolve()
        settings = Settings(root=root, output=output, move_originals=self.var_move.get(), model=self.var_model.get(), resize=int(self.var_size.get()),
                            second_pass=self.var_second.get(), mediapipe=self.var_mediapipe.get(),
                            deep_hands=self.var_deep.get(), recursive=self.var_recursive.get(),
                            budget_usd=float(self.var_budget.get().replace(",", ".")))
        engine = QualityEngine(settings, self.var_key.get().strip(), lambda kind, value: self.queue.put((kind, value)), self.stop_event)
        self.worker = threading.Thread(target=self._work, args=(engine, paths), daemon=True)
        self.worker.start()
        self._log(f"Старт: {len(paths)} файлов, модель {settings.model}, размер {settings.resize}px. {action}")

    def _work(self, engine, paths):
        try:
            engine.run(paths)
        except Exception as exc:
            self.queue.put(("fatal", f"{type(exc).__name__}. Проверьте установку библиотек и доступ к папке."))

    def _stop(self):
        self.stop_event.set()
        self.var_info.set("Останавливаем обработку… уже полученные результаты сохраняются")
        self.stop_btn.configure(state="disabled")

    def _poll(self):
        try:
            while True:
                kind, value = self.queue.get_nowait()
                if kind == "started":
                    self.bar.configure(maximum=max(value, 1))
                elif kind == "item":
                    idx, total, record = value
                    self.bar["value"] = idx
                    replaced = any(r.get("file") == record.get("file") for r in self.records)
                    if replaced:
                        self.records = [r for r in self.records if r.get("file") != record.get("file")]
                    self.records.append(record)
                    if replaced:
                        self._refresh_table()
                    else:
                        self._insert_record(record)
                    self.var_info.set(f"{idx}/{total} · {record['file']} · {record['status']}")
                    self._statistics()
                elif kind == "log":
                    self._log(value)
                elif kind == "finished":
                    checked, total, usd, stopped = value
                    self.var_info.set(f"{'Остановлено' if stopped else 'Завершено'}: {checked}/{total} · стоимость запросов за запуск ${usd:.4f}")
                    self._log(f"{'Остановка' if stopped else 'Готово'}. Обработано: {checked}/{total}. API: ${usd:.5f}")
                    self._finish()
                elif kind == "fatal":
                    self._log("КРИТИЧЕСКАЯ ОШИБКА: " + value)
                    self.var_info.set("Ошибка программы: см. журнал")
                    messagebox.showerror("Ошибка обработки", value)
                    self._finish()
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def _finish(self):
        self.running = False
        self.var_move.set(False)
        self.start_btn.configure(state="normal")
        self.test_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")

    def _statistics(self):
        counts = {s: 0 for s in CATEGORIES}
        cost = 0.0
        for record in self.records:
            counts[record["status"]] += 1
            cost += float(record.get("estimated_usd", 0))
        self.var_stat.set(f"Проверено: {len(self.records)}  |  GOOD: {counts['GOOD']}  |  REVIEW: {counts['REVIEW']}  |  BAD: {counts['BAD']}  |  ERROR: {counts['ERROR']}  |  API: ${cost:.4f}")

    def _insert_record(self, record):
        if self.var_filter.get() not in ("ВСЕ", record["status"]):
            return
        iid = self.tree.insert("", "end", values=(record["file"], LABELS.get(record["status"], record["status"]),
                           CTGS.get(record.get("category"), record.get("category", "")), record.get("reason", ""),
                           f"{record.get('estimated_usd', 0):.4f}"), tags=(record["status"],))
        self.by_item[iid] = record

    def _refresh_table(self):
        for row in self.tree.get_children():
            self.tree.delete(row)
        self.by_item.clear()
        for record in self.records:
            self._insert_record(record)
        self.current_image_path = None
        self._render_preview()

    def _selected_record(self):
        selected = self.tree.selection()
        return self.by_item.get(selected[0]) if selected else None

    def _path_for_record(self, record):
        root = Path(self.var_folder.get()).expanduser().resolve()
        # v2 records track the moved original; older v1 records retain input path.
        path = (root / record.get("sorted_file", record["file"])).resolve()
        if not path.is_relative_to(root) or path.suffix.lower() not in EXTENSIONS:
            return root / ".invalid-image-path" / "unknown"
        return path

    def _preview_selected(self):
        record = self._selected_record()
        if record is None:
            return
        try:
            self.current_image_path = self._path_for_record(record)
            details = f"{LABELS.get(record['status'], record['status'])}  |  {CTGS.get(record.get('category'), '')}\n{record.get('reason', '')}"
            if record.get("local_warnings"):
                details += "\nЛокально: " + "; ".join(record["local_warnings"])
            if record.get("error"):
                details += "\n" + record["error"][:350]
            if record.get("sort_error"):
                details += "\nПЕРЕНОС НЕ УДАЛСЯ: " + record["sort_error"][:350]
            if record.get("sorted_file"):
                details += "\nОригинал: " + record["sorted_file"]
            self.details.configure(text=details)
            self._render_preview()
        except Exception as exc:
            self.preview.configure(image="", text="Ошибка превью")
            self._log(str(exc))

    def _render_preview(self):
        path = self.current_image_path
        if path is None or not path.exists():
            self.preview.configure(image="", text="Выберите файл в таблице")
            return
        try:
            image = display_image(path)
            fitw = max(200, self.preview.winfo_width() - 10)
            fith = max(170, self.preview.winfo_height() - 10)
            w, h = image.size
            image.thumbnail((fitw, fith), Image.Resampling.LANCZOS)
            rec = self._selected_record()
            draw = ImageDraw.Draw(image)
            if rec:
                for item in rec.get("regions", [])[:2]:
                    try:
                        points = [max(0, min(1000, int(item[k]))) for k in ("x1", "y1", "x2", "y2")]
                        a, b, c, d = [int(x * image.width / 1000) if i % 2 == 0 else int(x * image.height / 1000) for i, x in enumerate(points)]
                        if c > a and d > b:
                            draw.rectangle([a, b, c, d], outline="#ef4444", width=3)
                            draw.text((a + 2, max(1, b - 15)), item.get("label", "region")[:20], fill="#e11d48")
                    except (ValueError, TypeError, KeyError):
                        pass
            self.original_preview = ImageTk.PhotoImage(image)
            self.preview.configure(image=self.original_preview, text="")
        except Exception as exc:
            self.preview.configure(image="", text=f"Не удалось открыть:\n{exc}")

    def _open_selected(self):
        record = self._selected_record()
        if record:
            path = self._path_for_record(record)
            if path.is_file() and path.suffix.lower() in EXTENSIONS:
                open_in_os(path)
            else:
                messagebox.showerror("Файл не найден", str(path))

    def _show_out(self):
        path = Path(self.var_out.get())
        if self.var_out.get() and path.is_dir() and not path.is_symlink():
            open_in_os(path)
        else:
            messagebox.showinfo("Нет результатов", "Папка результатов появится после проверки")

    def _log(self, value):
        self.logbox.configure(state="normal")
        self.logbox.insert("end", value + "\n")
        self.logbox.see("end")
        self.logbox.configure(state="disabled")

    def _close(self):
        if self.running:
            if not messagebox.askyesno("Закрыть программу?", "Проверка ещё выполняется. Остановить и закрыть? Уже записанные результаты сохранятся."):
                return
            self.stop_event.set()
            self.var_info.set("Пожалуйста, дождитесь остановки текущего запроса перед закрытием")
            # API request may still run. Keep process alive until worker safely stops.
            self.after(250, self._close_when_done)
        else:
            self.destroy()

    def _close_when_done(self):
        if self.worker is not None and self.worker.is_alive():
            self.after(250, self._close_when_done)
        else:
            self.destroy()


if __name__ == "__main__":
    Application().mainloop()
