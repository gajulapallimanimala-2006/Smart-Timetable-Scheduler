"""Rule-based timetable scheduler.

Rules enforced for every placement:
  * a faculty member cannot teach two classes in the same slot (even across departments)
  * a room cannot be used twice in the same slot (even across departments)
  * a section cannot have two subjects in the same slot
Labs are placed in two consecutive periods. Theory periods are spread over
different days and the load is balanced across the week.
"""


def generate_timetable(subjects, days, periods, existing=()):
    """Place every subject.

    subjects : Subject objects (name, faculty, room, section_id, kind, periods_per_week)
    existing : already-scheduled rows (dicts/objects with day, period, faculty, room,
               section_id) that must not be clashed with, e.g. other departments.

    Returns (rows, unplaced) where rows is a list of dicts ready for Entry(**row)
    and unplaced is a list of human-readable messages for sessions that did not fit.
    """
    faculty_busy, room_busy, section_busy = set(), set(), set()

    def get(e, key):
        return e[key] if isinstance(e, dict) else getattr(e, key)

    for e in existing:
        d, p = get(e, "day"), get(e, "period")
        faculty_busy.add((get(e, "faculty"), d, p))
        room_busy.add((get(e, "room"), d, p))
        section_busy.add((get(e, "section_id"), d, p))

    rows, unplaced = [], []
    section_day_load = {}   # (section_id, day) -> periods used
    faculty_day_load = {}   # (faculty, day) -> periods used
    subject_days = {}       # subject id -> {day: count}

    # Labs first (they need 2 consecutive free periods), then the heaviest subjects.
    ordered = sorted(subjects, key=lambda s: (s.kind != "Lab", -(s.periods_per_week or 1), s.id or 0))

    for s in ordered:
        size = 2 if s.kind == "Lab" else 1
        for session in range(s.periods_per_week or 1):
            best, best_score = None, None
            for di, day in enumerate(days):
                for p in periods:
                    block = [p + k for k in range(size)]
                    if any(x not in periods for x in block):
                        continue
                    if any((s.faculty, day, x) in faculty_busy or
                           (s.room, day, x) in room_busy or
                           (s.section_id, day, x) in section_busy for x in block):
                        continue
                    same_day = subject_days.get(id(s), {}).get(day, 0)
                    score = (same_day,                                   # spread a subject over days
                             section_day_load.get((s.section_id, day), 0),   # even out the section's days
                             faculty_day_load.get((s.faculty, day), 0),      # even out the teacher's days
                             (di + session) % len(days),                    # rotate start day
                             p)
                    if best_score is None or score < best_score:
                        best, best_score = (day, block), score
            if best is None:
                unplaced.append(f"{s.name} (session {session + 1})")
                continue
            day, block = best
            for x in block:
                faculty_busy.add((s.faculty, day, x))
                room_busy.add((s.room, day, x))
                section_busy.add((s.section_id, day, x))
                rows.append(dict(day=day, period=x, subject=s.name, faculty=s.faculty,
                                 room=s.room, section_id=s.section_id, kind=s.kind))
            section_day_load[(s.section_id, day)] = section_day_load.get((s.section_id, day), 0) + size
            faculty_day_load[(s.faculty, day)] = faculty_day_load.get((s.faculty, day), 0) + size
            sd = subject_days.setdefault(id(s), {})
            sd[day] = sd.get(day, 0) + 1
    return rows, unplaced


def detect_conflicts(rows):
    """Return faculty, room or section collisions (should be empty after scheduling)."""
    seen = {}
    conflicts = []
    for r in rows:
        for kind, key in (("Faculty", r["faculty"]), ("Room", r["room"]), ("Section", r["section_id"])):
            k = (kind, key, r["day"], r["period"])
            if k in seen:
                conflicts.append((kind, seen[k], r))
            else:
                seen[k] = r
    return conflicts


def build_grid(entries, days, periods):
    """Turn entries into rows: one per day, one cell per period (Day down, Periods across).

    Consecutive periods holding the same class (e.g. a 2-period lab) are merged
    into a single cell with span=2.
    """
    lookup = {(e.day, e.period): e for e in entries}

    def same(a, b):
        return (a.subject, a.faculty, a.room, a.section_id) == (b.subject, b.faculty, b.room, b.section_id)

    grid = []
    for day in days:
        cells, skip = [], set()
        for p in periods:
            if p in skip:
                continue
            e = lookup.get((day, p))
            if not e:
                cells.append({"entry": None, "span": 1})
                continue
            span = 1
            while (p + span) in periods and (day, p + span) in lookup and same(e, lookup[(day, p + span)]):
                skip.add(p + span)
                span += 1
            cells.append({"entry": e, "span": span})
        grid.append({"day": day, "cells": cells})
    return grid
