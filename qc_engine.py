"""Stock Image QC: local checks, AI review and safe relocation of originals.

Original image bytes stay unchanged; only when requested, originals are moved into GOOD/REVIEW/BAD.
Unprocessed/error images remain in their input location. No API credentials persist.
"""
from __future__ import annotations

import base64
import csv
import errno
import hashlib
import io
import json
import math
import os
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from PIL import Image, ImageOps, ImageStat, UnidentifiedImageError

EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp"}
CATEGORIES = ("GOOD", "REVIEW", "BAD", "ERROR")
VERSION = 4
PRICES = {
    "gpt-5.4-mini": (0.75, 4.50),
    "gpt-5.4-nano": (0.20, 1.25),
}
FIELDS = ["file", "sorted_file", "sort_error", "status", "category", "reason", "local_warnings", "regions", "second_check", "api_calls", "input_tokens", "output_tokens", "estimated_usd", "cached", "error"]

SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "status": {"type": "string", "enum": ["GOOD", "REVIEW", "BAD"]},
        "category": {"type": "string", "enum": ["none", "hands", "face", "anatomy", "artifacts", "objects", "text", "other"]},
        "reason": {"type": "string"},
        "regions": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "properties": {"label": {"type": "string"}, "x1": {"type": "integer"}, "y1": {"type": "integer"}, "x2": {"type": "integer"}, "y2": {"type": "integer"}},
            "required": ["label", "x1", "y1", "x2", "y2"]}},
    },
    "required": ["status", "category", "reason", "regions"],
}

PRIMARY_PROMPT = (
    "Act as a cautious professional stock-image technical QC reviewer. Check visible defects, not aesthetics. "
    "Inspect hands (extra/missing/fused fingers, bizarre joints), faces, anatomy, duplicate limbs, "
    "warped objects, seams, merged textures, nonsensical text and generation artifacts. "
    "Do NOT call normal perspective, occlusion, motion, bokeh, stylization or unseen fingers a defect. "
    "If there are no people, do NOT invent hands or faces. "
    "GOOD = no clear issue; REVIEW = plausible but uncertain issue; BAD = obvious, severe visible error. "
    "For REVIEW or BAD, give at most 2 suspicious regions as x1,y1,x2,y2 in 0..1000 normalized coordinates "
    "relative to the displayed image, and a brief Russian reason <= 12 words. "
    "For GOOD: category none, reason 'Явных дефектов не обнаружено', regions []. "
    "Only report errors that are visually supported. Return JSON matching schema."
)
CROP_PROMPT = (
    "This is a closer crop from a generated stock image, often showing a possible defect. "
    "Assess only what is clearly visible here: fingers, joints, face, textures, geometry or text. "
    "GOOD = no clear defect; REVIEW = uncertain; BAD = unmistakable malformed detail. "
    "Do not assume missing fingers if hidden or cropped. Keep Russian reason <= 12 words. "
    "category from schema, regions may be []. Return JSON."
)

@dataclass
class Settings:
    root: Path
    output: Path
    model: str = "gpt-5.4-mini"
    resize: int = 768
    second_pass: bool = True
    mediapipe: bool = False
    deep_hands: bool = False
    recursive: bool = True
    budget_usd: float = 3.0
    move_originals: bool = False


def files_in(root: Path, output: Path, recursive=True) -> list[Path]:
    root = root.resolve()
    output = output.resolve()
    iterator = root.rglob("*") if recursive else root.iterdir()
    # Ignore the app's own reports and classified originals, even on repeated runs.
    # These names are reserved within the selected input folder.
    def is_source_image(p: Path) -> bool:
        if not p.is_file() or p.is_symlink() or p.suffix.lower() not in EXTENSIONS:
            return False
        if p.resolve().is_relative_to(output):
            return False
        rel = p.relative_to(root)
        return rel.parts[0].upper() not in CATEGORIES and rel.parts[0].lower() != "qc_results"
    return sorted((p for p in iterator if is_source_image(p)), key=lambda p: str(p).lower())


def display_image(path: Path) -> Image.Image:
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        # Matte transparent layers on neutral gray so white PNG elements remain visible.
        if "A" in im.getbands() or "transparency" in im.info:
            rgba = im.convert("RGBA")
            background = Image.new("RGBA", rgba.size, (196, 196, 196, 255))
            background.alpha_composite(rgba)
            return background.convert("RGB")
        return im.convert("RGB")


def jpeg_data(im: Image.Image, max_dim: int) -> str:
    im = im.copy()
    im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    im.save(buffer, format="JPEG", quality=84, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def dhash(im: Image.Image) -> int:
    sm = ImageOps.grayscale(im).resize((9, 8), Image.Resampling.LANCZOS)
    pixels = list(sm.get_flattened_data() if hasattr(sm, "get_flattened_data") else sm.getdata())
    result = 0
    for y in range(8):
        for x in range(8):
            result = (result << 1) | int(pixels[y * 9 + x] > pixels[y * 9 + x + 1])
    return result


def local_checks(image: Image.Image) -> tuple[list[str], int]:
    w, h = image.size
    warnings = []
    if w * h < 4_000_000:
        warnings.append(f"Меньше 4 Мп ({w}×{h})")
    if min(w, h) < 500:
        warnings.append("Очень маленькая сторона изображения")
    # Only warn on nearly uniform images; legitimate soft/background shots are not BAD.
    sm = ImageOps.grayscale(image)
    sm.thumbnail((128, 128))
    deviation = ImageStat.Stat(sm).stddev[0]
    if deviation < 2.0:
        warnings.append("Почти однородное изображение — проверьте вручную")
    return warnings, dhash(image)


def crop_area(im: Image.Image, rect: dict, pad=0.27) -> Image.Image | None:
    w, h = im.size
    try:
        vals = [max(0, min(1000, int(rect[k]))) for k in ("x1", "y1", "x2", "y2")]
    except (ValueError, KeyError, TypeError):
        return None
    x1, y1, x2, y2 = vals
    if x2 <= x1 or y2 <= y1:
        return None
    bx1, by1, bx2, by2 = x1 * w / 1000, y1 * h / 1000, x2 * w / 1000, y2 * h / 1000
    bw, bh = bx2 - bx1, by2 - by1
    # Margin prevents crop boundaries cutting off fingers/joints.
    sx = max(bw * pad, w * 0.035)
    sy = max(bh * pad, h * 0.035)
    box = (max(0, int(bx1 - sx)), max(0, int(by1 - sy)), min(w, int(bx2 + sx)), min(h, int(by2 + sy)))
    if box[2] - box[0] < 30 or box[3] - box[1] < 30:
        return None
    return im.crop(box)


def read_cache(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def atomic_json(path: Path, obj: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    if temporary.is_symlink():
        raise OSError("Report temporary file is a symlink")
    temporary.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, path)


def write_csv(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    if temp.is_symlink():
        raise OSError("Report temporary file is a symlink")
    with temp.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        for rec in records:
            row = {key: rec.get(key, "") for key in FIELDS}
            row["regions"] = json.dumps(row["regions"], ensure_ascii=False)
            row["local_warnings"] = "; ".join(row["local_warnings"])
            # Keep untrusted filenames and API text from becoming spreadsheet formulas.
            for field, value in row.items():
                if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
                    row[field] = "'" + value
            writer.writerow(row)
    os.replace(temp, path)


def fingerprint(path: Path, settings: Settings) -> str:
    st = path.stat()
    content = f"{VERSION}|{str(path.resolve())}|{st.st_size}|{st.st_mtime_ns}|{settings.model}|{settings.resize}|{settings.second_pass}|{settings.mediapipe}|{settings.deep_hands}"
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def is_quota_or_auth_error(err: BaseException) -> bool:
    message = str(err).lower()
    return any(item in message for item in ("incorrect api key", "invalid_api_key", "insufficient_quota", "billing", "permission denied", "authenticationerror", "authentication_error", "model_not_found", "does not exist or you do not have access", "unsupported parameter", "unsupported_value")) or getattr(err, "status_code", None) in (401, 403, 404)


class QualityEngine:
    def __init__(self, settings: Settings, api_key: str, notify: Callable, stop_event: threading.Event):
        if settings.output.is_symlink() or settings.output.resolve() == settings.root.resolve():
            raise ValueError("Choose a dedicated report directory without symlinks")
        self.s = settings
        self.api_key = api_key
        self.notify = notify
        self.stop_event = stop_event
        self.cache_path = settings.output / "cache.json"
        self.results_path = settings.output / "results.json"
        self.cache = read_cache(self.cache_path)
        try:
            previous = json.loads(self.results_path.read_text(encoding="utf-8"))
            self.records: list[dict] = previous if isinstance(previous, list) else []
        except (OSError, json.JSONDecodeError):
            self.records = []
        self.run_records: list[dict] = []
        self.seen_hashes: list[tuple[str, int]] = []
        self.usd = 0.0
        self._hands_detector = None

    def _call(self, client, image: Image.Image, prompt: str, size: int) -> tuple[dict, dict]:
        content = [
            {"type": "input_text", "text": prompt},
            {"type": "input_image", "image_url": jpeg_data(image, size), "detail": "high"},
        ]
        for attempt in range(3):
            if self.stop_event.is_set():
                raise InterruptedError("Остановлено пользователем")
            try:
                response = client.responses.create(
                    model=self.s.model,
                    input=[{"role": "user", "content": content}],
                    text={"format": {"type": "json_schema", "name": "stock_qc", "strict": True, "schema": SCHEMA}},
                    reasoning={"effort": "none"},
                    max_output_tokens=380,
                    store=False,
                )
                if not response.output_text:
                    raise ValueError("Модель вернула пустой ответ")
                data = json.loads(response.output_text)
                if data.get("status") not in ("GOOD", "REVIEW", "BAD"):
                    raise ValueError("Неизвестный статус API")
                usage = response.usage
                n_in = int(getattr(usage, "input_tokens", 0) or 0)
                n_out = int(getattr(usage, "output_tokens", 0) or 0)
                pin, pout = PRICES[self.s.model]
                return data, {"input_tokens": n_in, "output_tokens": n_out, "estimated_usd": round((n_in * pin + n_out * pout) / 1_000_000, 8)}
            except Exception as exc:
                if is_quota_or_auth_error(exc) or attempt == 2:
                    raise
                # Retry transient failures; avoid long blocking sleep after Stop.
                if self.stop_event.wait(1.5 * (2 ** attempt)):
                    raise InterruptedError("Остановлено пользователем") from exc
        raise RuntimeError("Не удалось выполнить запрос")

    def _mediapipe_regions(self, image: Image.Image) -> list[dict]:
        if self._hands_detector is None:
            try:
                from qc_mediapipe import MediaPipeBoxes
                self._hands_detector = MediaPipeBoxes()
                self.notify("log", "MediaPipe: локальный поиск кистей и лиц включён")
            except Exception as exc:
                self._hands_detector = False
                self.notify("log", "MediaPipe недоступен, анализ продолжится без него: " + type(exc).__name__)
        if self._hands_detector is False:
            return []
        return self._hands_detector.detect(image)

    @staticmethod
    def _merge(first: dict, checks: list[dict]) -> tuple[str, str]:
        first_status = first["status"]
        if not checks:
            return first_status, ""
        statuses = [p["status"] for p in checks]
        if "BAD" in statuses:
            return "BAD", "Фрагмент: подтверждён явный дефект"
        if first_status == "BAD" and all(s == "GOOD" for s in statuses):
            return "REVIEW", "Фрагмент не подтвердил первый вывод — проверить вручную"
        if first_status == "GOOD":
            if "REVIEW" in statuses:
                return "REVIEW", "Фрагмент: возможный дефект"
            return "GOOD", ""
        # Err on the side of not discarding images: uncertain cases require human review.
        return "REVIEW", "Фрагмент: требуется просмотр" if "REVIEW" in statuses else "Фрагмент: явных дефектов не подтвердил"

    def run(self, paths: list[Path]) -> None:
        from openai import OpenAI
        client = OpenAI(api_key=self.api_key, timeout=70.0, max_retries=0, base_url="https://api.openai.com/v1")
        self.s.output.mkdir(parents=True, exist_ok=True)
        # Create all three result folders up front, even if a status is empty.
        for status_dir in (("GOOD", "REVIEW", "BAD") if self.s.move_originals else ()):
            (self.s.root / status_dir).mkdir(parents=True, exist_ok=True)
        count = len(paths)
        self.notify("started", count)
        for idx, path in enumerate(paths, 1):
            if self.usd >= self.s.budget_usd:
                self.notify("log", f"Достигнут лимит расходов за запуск: ${self.s.budget_usd:.2f}")
                self.stop_event.set()
            if self.stop_event.is_set():
                break
            relative = str(path.relative_to(self.s.root))
            record = None
            try:
                key = fingerprint(path, self.s)
                saved = self.cache.get(key)
                if saved:
                    record = dict(saved)
                    record["cached"] = True
                    record["api_calls"] = 0
                    record["input_tokens"] = 0
                    record["output_tokens"] = 0
                    record["estimated_usd"] = 0.0
                else:
                    with Image.open(path) as input_img:
                        input_img.verify()
                    img = display_image(path)
                    warnings, hash_value = local_checks(img)
                    for seen_name, seen_hash in self.seen_hashes:
                        if (seen_hash ^ hash_value).bit_count() <= 3:
                            warnings.append(f"Похожее изображение: {seen_name}")
                            break
                    self.seen_hashes.append((relative, hash_value))
                    response, stats = self._call(client, img, PRIMARY_PROMPT, self.s.resize)
                    status = response["status"]
                    category = response["category"]
                    regions = response["regions"][:2]
                    checks = []
                    calls = 1
                    all_stats = dict(stats)
                    second_note = ""
                    if self.s.second_pass and self.usd + all_stats["estimated_usd"] < self.s.budget_usd:
                        boxes = list(regions) if status in ("REVIEW", "BAD") else []
                        if self.s.mediapipe and (status in ("REVIEW", "BAD") or self.s.deep_hands):
                            auto_boxes = self._mediapipe_regions(img)
                            if self.s.deep_hands and status == "GOOD":
                                boxes = [b for b in auto_boxes if b.get("label") == "hand"][:2]
                            elif not boxes:
                                boxes = auto_boxes[:2]
                        for region in boxes[:2]:
                            if self.stop_event.is_set() or self.usd + all_stats["estimated_usd"] >= self.s.budget_usd:
                                break
                            crop = crop_area(img, region)
                            if crop is None:
                                continue
                            second, extra = self._call(client, crop, CROP_PROMPT, min(1024, self.s.resize + 256))
                            checks.append(second)
                            calls += 1
                            for name in ("input_tokens", "output_tokens", "estimated_usd"):
                                all_stats[name] += extra[name]
                    status, second_note = self._merge(response, checks)
                    if warnings and status == "GOOD":
                        # A small/flat image is not proof of AI artifacts, but may not meet stock requirements.
                        status = "REVIEW" if any("Мп" in w or "маленькая" in w for w in warnings) else "GOOD"
                    reason = response.get("reason", "")
                    if second_note:
                        reason += " | " + second_note
                    record = {"file": relative, "status": status, "category": category,
                              "reason": reason, "local_warnings": warnings, "regions": regions,
                              "second_check": second_note, "api_calls": calls, "cached": False,
                              "error": "", **all_stats}
                    self.cache[key] = record
                    atomic_json(self.cache_path, self.cache)
                    img.close()
            except InterruptedError:
                self.notify("log", "Остановка после текущего файла")
                break
            except Exception as exc:
                msg = f"{type(exc).__name__} (HTTP {getattr(exc, 'status_code', '—')})"
                record = {"file": relative, "status": "ERROR", "category": "error", "reason": "Ошибка обработки",
                          "local_warnings": [], "regions": [], "second_check": "", "api_calls": 0,
                          "input_tokens": 0, "output_tokens": 0, "estimated_usd": 0.0, "cached": False, "error": msg}
                self.notify("log", f"ОШИБКА {relative}: {msg}")
                if is_quota_or_auth_error(exc):
                    self.stop_event.set()
                    self.notify("log", "Остановка: проверьте API-ключ или баланс API")
            if record is not None:
                # Relocate ONLY successfully reviewed originals, after the API call finishes.
                # Keep originals with API/processing errors in place for safe retry.
                record["sorted_file"] = relative
                record["sort_error"] = ""
                if self.s.move_originals and record["status"] in ("GOOD", "REVIEW", "BAD"):
                    try:
                        record["sorted_file"] = self._move_original(path, record["status"])
                    except OSError as exc:
                        record["sort_error"] = f"{type(exc).__name__}: {exc}"
                        self.notify("log", f"НЕ УДАЛОСЬ ПЕРЕМЕСТИТЬ {relative}: {exc}")
                # Update an old assessment of the same source instead of creating duplicates
                # when upgrading from v1 or re-running a previously checked source.
                self.records = [r for r in self.records if r.get("file") != relative]
                self.records.append(record)
                self.run_records.append(record)
                self.usd += float(record["estimated_usd"])
                write_csv(self.s.output / "results.csv", self.records)
                atomic_json(self.results_path, self.records)
                self.notify("item", (idx, count, dict(record)))
        self.notify("finished", (len(self.run_records), count, self.usd, self.stop_event.is_set()))

    def _move_original(self, original: Path, status: str) -> str:
        """Move an original without changing its contents or overwriting an existing file.

        Preserve relative subfolders and use a numeric suffix if the destination
        filename already exists. Prefer atomic exclusive hard-link+unlink on a
        same-filesystem directory; fall back to exclusive copy+delete when hard
        links aren't supported. The source remains intact until the copy is complete.
        """
        if status not in ("GOOD", "REVIEW", "BAD"):
            raise ValueError("Only assessed images can be sorted")
        original = original.resolve()
        root = self.s.root.resolve()
        relative = original.relative_to(root)
        destination_base = root / status / relative
        if destination_base.parent.resolve() != destination_base.parent:
            raise OSError("Refusing to sort through a linked folder")
        destination_base.parent.mkdir(parents=True, exist_ok=True)
        for number in range(1, 10001):
            destination = destination_base if number == 1 else destination_base.with_name(
                f"{destination_base.stem}__{number}{destination_base.suffix}")
            if destination.exists():
                continue
            try:
                # os.link fails with EEXIST rather than overwriting an existing file.
                os.link(original, destination)
            except OSError as exc:
                if exc.errno == errno.EEXIST:
                    continue
                if exc.errno not in {errno.EPERM, errno.EACCES, errno.ENOSYS,
                                     errno.EOPNOTSUPP, getattr(errno, "ENOTSUP", errno.EOPNOTSUPP)}:
                    raise
                # Some cloud/USB drives don't support hard links. Copy to a new
                # exclusive destination, then remove the source *only* on success.
                # `xb` can never overwrite a file created by a concurrent process.
                created = False
                try:
                    with destination.open("xb") as writer:
                        created = True
                        with original.open("rb") as reader:
                            shutil.copyfileobj(reader, writer, length=1024 * 1024)
                        writer.flush()
                        os.fsync(writer.fileno())
                    shutil.copystat(original, destination)
                    original.unlink()
                except FileExistsError:
                    if created:
                        destination.unlink(missing_ok=True)
                    else:
                        continue
                    raise
                except OSError:
                    if created:
                        destination.unlink(missing_ok=True)
                    raise
                return str(destination.relative_to(root))
            else:
                try:
                    original.unlink()
                except OSError:
                    destination.unlink(missing_ok=True)
                    raise
                return str(destination.relative_to(root))
        raise FileExistsError(f"Не удалось выбрать свободное имя для {destination_base}")
