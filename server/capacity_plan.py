"""Time accounting and deterministic allocation for the shared study calendar."""

from collections import Counter, defaultdict
from datetime import datetime, time, timedelta
from fractions import Fraction

from server.lesson_planner import POLICY, digest
from server.progress import merge_spans, millis


HORIZON = 28
BLOCK_MINUTES = (5, 10, 20)
POLICY_VERSION = 1


def split_time(milliseconds, weights):
    total = sum(weights.values())
    if not total:
        return {}
    shares = {key: Fraction(milliseconds * weight, total) for key, weight in weights.items()}
    rounded = {key: int(value) for key, value in shares.items()}
    order = sorted(shares, key=lambda key: (rounded[key] - shares[key], key))
    for key in order[:milliseconds - sum(rounded.values())]:
        rounded[key] += 1
    return rounded


def measured_time(spans, day, zone, session_goals):
    start = millis(datetime.combine(day, time.min, zone))
    end = millis(datetime.combine(day + timedelta(days=1), time.min, zone))
    events = defaultdict(list)
    clipped = []
    for ident, intervals in spans.items():
        for left, right in intervals:
            left, right = max(left, start), min(right, end)
            if left < right:
                clipped.append((left, right))
                events[left].append((ident, True))
                events[right].append((ident, False))
    goal_time = Counter()
    active = set()
    previous = start
    for point, changes in sorted(events.items()):
        if active and point > previous and active & session_goals.keys():
            for session, duration in split_time(point - previous, dict.fromkeys(active, 1)).items():
                goal_time.update(split_time(duration, session_goals.get(session, {})))
        for ident, starts in changes:
            if starts:
                active.add(ident)
            else:
                active.remove(ident)
        previous = point
    return sum(end - start for start, end in merge_spans(clipped)), goal_time


def cap_for_day(day, weekly, exceptions):
    exception = exceptions.get(day.isoformat())
    if exception is None:
        return weekly[day.weekday()] * 60000
    exact = exception["exact_cap_ms"]
    return exception["minutes"] * 60000 if exact is None else exact


def goal_open(goal, day):
    return (day.weekday() in goal["weekdays"] and day not in goal["days_off"]
            and (day < goal["deadline"] or day == goal["deadline"] and goal["last_day_allowed"]))


def plan_capacity(today, weekly, exceptions, goals, candidates, *, active_ms=0, goal_ms=None,
                  resumable_ms=0, in_flight=(), identity=(), excluded=None):
    """Allocate each key at most once and keep time in integer units throughout."""
    goal_ms = goal_ms or {}
    dates = [today + timedelta(days=offset) for offset in range(HORIZON)]
    caps = [cap_for_day(day, weekly, exceptions) for day in dates]
    reserved_ms = min(max(0, caps[0] - active_ms), resumable_ms)
    day_seconds = [max(0, caps[0] - active_ms - reserved_ms) // 1000, *(n // 1000 for n in caps[1:])]
    windows = {
        ident: [
            min(day_seconds[index], max(0, goal["minutes"] * 60000 - (goal_ms.get(ident, 0) if index == 0 else 0)) // 1000)
            if goal_open(goal, day) else 0
            for index, day in enumerate(dates)
        ] for ident, goal in goals.items() if goal["deadline"] >= today
    }
    active_goals = set(windows)
    suffix = {}
    last = {}
    for ident, window in windows.items():
        tail = [0] * (HORIZON + 1)
        for index in reversed(range(HORIZON)):
            tail[index] = tail[index + 1] + 4 * window[index]
        suffix[ident] = tail
        last[ident] = -1 if goals[ident]["deadline"] > dates[-1] else max(
            (index for index, available in enumerate(window) if available), default=-1)
    pool = {}
    assigned, demand, served = {}, Counter(), Counter()
    pending = defaultdict(set)
    for item in candidates:
        key = tuple(item["key"])
        sources = tuple(goal for goal in item["sources"] if goal in active_goals)
        if key in in_flight or (not sources and item["sources"]):
            continue
        pool[key] = (item, sources)
        for goal in sources:
            pending[goal].add(key)
            demand[goal] += item["cost"] * 5
    initial_pool = pool.copy()
    shares = POLICY["shares"]
    reason_order = {reason: index for index, reason in enumerate(shares)}
    days = []
    for index, day in enumerate(dates):
        remaining = day_seconds[index]
        limits = {ident: 4 * window[index] for ident, window in windows.items() if window[index]}
        blocks = []
        buckets = defaultdict(dict)
        for key, (item, sources) in sorted(pool.items(), key=lambda entry: (entry[1][0]["last"], entry[0])):
            if (item["earliest"] <= day and day not in item["reserved"] and
                    (not sources or any(goal in limits for goal in sources))):
                buckets[sources, item["cost"], item["reason"]][key] = item
        while remaining >= 300 and buckets:
            block_limit = 4 * max(size for size in BLOCK_MINUTES if size * 60 <= remaining) * 60 // 5
            work = 0
            reasons = Counter()
            items = []
            while len(items) < POLICY["max_questions"] and work < block_limit:
                recent = {item["key"][0] for item in items[-3:]}
                last_lead = items[-1]["lead"] if len(items) > 1 and items[-1]["lead"] == items[-2]["lead"] else None
                scores = {
                    ident: (int(last[ident] != index),
                            int(goals[ident]["deadline"] > dates[-1]),
                            suffix[ident][index + 1] + budget - demand[ident],
                            goals[ident]["deadline"]) for ident, budget in limits.items() if budget > 0
                }
                best = None
                for group, bucket in buckets.items():
                    sources, cost, reason = group
                    if work + cost > block_limit:
                        continue
                    fitting = [ident for ident in sources if limits.get(ident, 0) >= 5 * cost]
                    lead = min(fitting, key=lambda ident: (
                        scores[ident], ident == last_lead, served[ident], ident)) if fitting else None
                    if sources and lead is None:
                        continue
                    key = next((candidate for candidate in bucket if candidate[0] not in recent), None)
                    if key is None:
                        continue
                    item = bucket[key]
                    urgency = scores[lead] if lead else (2, 0, 0, day)
                    rank = (urgency, lead is not None and lead == last_lead,
                            -(len(items) + 1) * shares[reason] + 100 * reasons[reason],
                            reason_order[reason], served[lead], lead or "", item["last"], key)
                    if best is None or rank < best[0]:
                        best = rank, key, item, sources, lead, group
                if best is None:
                    break
                _, key, item, sources, lead, group = best
                items.append(item | {"lead": lead, "sources": list(sources)})
                work += item["cost"]
                reasons[item["reason"]] += 1
                assigned[key] = day
                del pool[key], buckets[group][key]
                if not buckets[group]:
                    del buckets[group]
                if lead:
                    limits[lead] -= item["cost"] * 5
                    served[lead] += 1
                for goal in sources:
                    if goal in limits:
                        pending[goal].discard(key)
                    demand[goal] -= item["cost"] * 5
            if not items:
                break
            block_minutes = next(size for size in BLOCK_MINUTES if work * 5 <= 4 * size * 60)
            keys = [(item["key"], item["card_revision"], item["kind"], item["reason"], item["lead"], item["sources"],
                     item["cost"], item["retry_cost"], item["due_at"]) for item in items]
            block_id = digest([day.isoformat(), len(blocks), block_minutes, keys])[:32]
            blocks.append({"id": block_id, "day": day.isoformat(), "minutes": block_minutes, "items": items,
                           "reserve_seconds": block_minutes * 60 // 5, "estimated_seconds": work,
                           "spare_seconds": block_minutes * 60 - work,
                           "last_chance_goals": sorted({item["lead"] for item in items if last.get(item["lead"]) == index}),
                           "available_after": max((item["until_at"] for item in items if item["until_at"]), default=None),
                           "shared_count": sum(len(item["sources"]) > 1 for item in items),
                           "token": digest([identity, POLICY_VERSION, block_id])})
            remaining -= block_minutes * 60
        used = sum(block["minutes"] * 60000 for block in blocks)
        measured = active_ms if index == 0 else 0
        reserved = reserved_ms if index == 0 else 0
        days.append({"day": day.isoformat(), "cap_ms": caps[index], "active_ms": measured, "reserved_ms": reserved,
                     "planned_ms": used, "free_ms": max(0, caps[index] - measured - reserved - used),
                     "over_ms": max(0, measured + (resumable_ms if index == 0 else 0) - caps[index]),
                     "deadlines": sorted(key for key, goal in goals.items() if goal["deadline"] == day), "blocks": blocks})
    unplaced = Counter()
    for item, sources in pool.values():
        possible = [index for index, day in enumerate(dates) if item["earliest"] <= day and day not in item["reserved"]
                    and (not sources or any(windows[goal][index] for goal in sources))]
        if possible:
            reason = "insufficient_time"
        elif item["earliest"] > dates[-1]:
            reason = "deferred"
        elif sources and all(goals[goal]["deadline"] > dates[-1] for goal in sources):
            reason = "beyond_horizon"
        else:
            reason = "no_common_day"
        unplaced[reason] += 1
    goal_state = {ident: {"unplaced": len(pending[ident]), "work_seconds": sum(initial_pool[key][0]["cost"] for key in pending[ident]),
                         "beyond_horizon": goals[ident]["deadline"] > dates[-1]} for ident in sorted(active_goals)}
    blocks = [block for day in days for block in day["blocks"]]
    return {"days": days, "blocks": blocks, "shared_count": sum(block["shared_count"] for block in blocks),
            "unplaced": dict(unplaced), "unplaced_seconds": sum(item["cost"] for item, _ in pool.values()),
            "excluded": dict(excluded or {}), "goals": goal_state, "assigned": assigned, "policy_version": POLICY_VERSION,
            "token": digest([identity, POLICY_VERSION, [block["token"] for block in blocks], dict(unplaced), goal_state])}
