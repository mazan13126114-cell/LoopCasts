"""Import of the course catalogue and the Vimeo export (3e)."""
import csv
import re
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import openpyxl
from django.utils.text import slugify

from apps.courses.models import Course, Video

from ..columns import pick, resolve_columns
from ..common import IssueLog, count_date_reading, map_level, norm_key, parse_date, parse_decimal

CATALOGUE = "Courses/course catalogue.xlsx"
VIMEO = "Courses/vimeo export 2026-06-30.csv"
STATUSES = {"live", "draft", "retired"}


def parse_duration_minutes(value):
    """'1h20', '55 min', '1:45:00', '1h 20', '80' -> minutes (int). '?' or nonsense -> None."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    s = str(value).strip().lower()
    m = re.fullmatch(r"(\d+):(\d{2}):(\d{2})", s)
    if m:
        total = int(m[1]) * 60 + int(m[2]) + Decimal(int(m[3])) / 60
        return int(total.quantize(Decimal(1), rounding=ROUND_HALF_UP))
    m = re.fullmatch(r"(\d+)\s*h\s*(\d+)?(?:\s*min)?", s)
    if m:
        return int(m[1]) * 60 + int(m[2] or 0)
    m = re.fullmatch(r"(\d+)\s*(?:min|m)?", s)
    if m:
        return int(m[1])
    return None


def unique_slug(title, taken):
    base = slugify(title)[:200] or "course"
    slug, n = base, 2
    while slug in taken:
        slug, n = f"{base}-{n}", n + 1
    taken.add(slug)
    return slug


def import_catalogue(raw_dir, run_id, stats):
    path = Path(raw_dir) / CATALOGUE
    log = IssueLog(run_id, path.name)
    ws = openpyxl.load_workbook(path, data_only=True)["catalogue"]
    taken = set(Course.objects.values_list("slug", flat=True))
    rows = ws.iter_rows(values_only=True)
    cols = resolve_columns("course_catalogue", list(next(rows, ())), f"{path.name}, sheet 'catalogue'")
    for rownum, row in enumerate(rows, start=2):
        title, level, videos, duration, status, published, price = (
            pick(row, cols[c]) for c in ("title", "level", "videos", "total_duration", "status", "published", "single_price")
        )
        if not title or not str(title).strip():
            continue
        title = re.sub(r"\s+", " ", str(title)).strip()
        stats["catalogue_rows"] += 1
        lvl = map_level(level) if level else None
        if not lvl:
            stats["level_missing_or_unknown"] += 1
            log.add(rownum, "level", level, "level missing or unknown (add a rule on the Fix import issues page)", "warning")
        minutes = parse_duration_minutes(duration)
        if minutes is None:
            stats["duration_unparseable"] += 1
            log.add(rownum, "total_duration", duration, "duration not understood; left empty", "warning")
        st = norm_key(status)
        if st not in STATUSES:
            stats["status_unknown"] += 1
            log.add(rownum, "status", status, "unknown status; set to draft", "warning")
            st = "draft"
        count_date_reading(stats, published)
        pub = parse_date(published)
        if published and pub is None:
            stats["published_unparseable"] += 1
            log.add(rownum, "published", published, "publication date not understood (no year?); left empty", "warning")
        vc = int(videos) if str(videos or "").strip().isdigit() else 0
        if videos is not None and not str(videos).strip().isdigit():
            log.add(rownum, "videos", videos, "video count not understood; set to 0", "warning")
        price_d = parse_decimal(price)
        existing = Course.objects.filter(title__iexact=title).first()
        defaults = dict(level=lvl or "", video_count=vc, duration_minutes=minutes, status=st, published=pub, single_price=price_d)
        if existing:
            for k, v in defaults.items():
                setattr(existing, k, v)
            existing.save()
            stats["courses_updated"] += 1
        else:
            Course.objects.create(title=title, slug=unique_slug(title, taken), **defaults)
            stats["courses_created"] += 1
    stats["catalogue_issues"] = log.flush()


def to_bool(v):
    return str(v).strip().lower() in ("true", "1", "yes")


def import_vimeo(raw_dir, run_id, stats):
    path = Path(raw_dir) / VIMEO
    log = IssueLog(run_id, path.name)
    courses = {norm_key(c.title): c for c in Course.objects.all()}
    folders = set()
    with open(path, encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        cols = resolve_columns("vimeo", next(reader, []), path.name)
        for rownum, raw in enumerate(reader, start=2):
            if not any(c.strip() for c in raw):
                continue
            r = {name: str(pick(raw, idx) or "") for name, idx in cols.items()}
            stats["videos_rows"] += 1
            folder = norm_key(r["folder"])
            course = courses.get(folder)
            if folder:
                folders.add(folder)
            if course is None:
                stats["videos_without_course"] += 1
                log.add(rownum, "folder", r["folder"], "no course with this title for the Vimeo folder", "warning")
            privacy = (r["privacy"] or "").strip()
            if privacy != "disable":
                stats["videos_public_by_mistake"] += 1
                log.add(rownum, "privacy", privacy, 'privacy is not "disable": video may be public by mistake', "error")
            captions = to_bool(r["has_captions"])
            stats["videos_with_captions"] += captions
            dur = int(r["duration_seconds"]) if str(r["duration_seconds"]).isdigit() else None
            _, created = Video.objects.update_or_create(
                vimeo_id=r["video_id"].strip(),
                defaults=dict(
                    title=r["title"].strip()[:300], course=course, duration_seconds=dur, privacy=privacy,
                    has_chapters=to_bool(r["has_chapters"]), has_description=to_bool(r["has_description"]),
                    has_captions=captions, uploaded=parse_date(r["uploaded"]),
                ),
            )
            stats["videos_created" if created else "videos_updated"] += 1
    stats["vimeo_folders"] = len(folders)
    for key, c in courses.items():
        if key not in folders:
            stats["catalogue_courses_without_vimeo_folder"] += 1
            log.add("", "title", c.title, "catalogue course has no Vimeo folder", "warning")
    for c in Course.objects.all():
        n = c.videos.count()
        if n and n != c.video_count:
            stats["video_count_differs_from_catalogue"] += 1
            log.add("", "videos", f"catalogue {c.video_count}, vimeo {n}", f"video count differs for course '{c.title}'", "info")
    stats["vimeo_issues"] = log.flush()


def run(raw_dir, run_id):
    stats = Counter()
    import_catalogue(raw_dir, run_id, stats)
    import_vimeo(raw_dir, run_id, stats)
    stats["courses_total"] = Course.objects.count()
    stats["videos_total"] = Video.objects.count()
    return dict(stats)
