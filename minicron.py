#!/usr/bin/env python3
"""minicron - parse cron expressions and work out when they next run.

Five fields: minute, hour, day of month, month, day of week.
Each field accepts  *  n  a-b  a-b/step  */step  and comma-separated lists.
Day of week is 0-6 with 0 = Sunday; 7 is accepted and means Sunday too.

The one rule people get wrong is day-of-month combined with day-of-week:
when BOTH are restricted, a day matches if EITHER matches. That is what
cron does, so that is what this does.
"""

import sys
from datetime import datetime, timedelta

FIELD_NAMES = ["minute", "hour", "day of month", "month", "day of week"]
FIELD_RANGES = [(0, 59), (0, 23), (1, 31), (1, 12), (0, 7)]

MACROS = {
    "@hourly": "0 * * * *",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@weekly": "0 0 * * 0",
    "@monthly": "0 0 1 * *",
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
}

MAX_SEARCH_DAYS = 366 * 8      # Feb 29 needs up to 8 years to show up twice


class CronError(ValueError):
    """A cron expression that cannot be parsed, or one that never fires."""


def _to_int(text, name):
    text = text.strip()
    if not text:
        raise CronError("%s: missing number" % name)
    if not text.isdigit():
        raise CronError("%s: %r is not a number" % (name, text))
    return int(text)


def parse_field(text, lo, hi, name):
    """Turn one field into (set of values, was it a plain star)."""
    if not text:
        raise CronError("%s: empty field" % name)

    star = text in ("*",) or text.startswith("*/")
    values = set()

    for part in text.split(","):
        if not part:
            raise CronError("%s: empty list element in %r" % (name, text))

        step = 1
        stepped = "/" in part
        if stepped:
            part, step_text = part.split("/", 1)
            step = _to_int(step_text, name)
            if step < 1:
                raise CronError("%s: step must be 1 or more, got %d" % (name, step))

        if part == "*":
            start, end = lo, hi
        elif "-" in part:
            a, b = part.split("-", 1)
            start, end = _to_int(a, name), _to_int(b, name)
            if start > end:
                raise CronError("%s: range %r runs backwards" % (name, part))
        else:
            start = _to_int(part, name)
            end = hi if stepped else start

        for bound in (start, end):
            if bound < lo or bound > hi:
                raise CronError("%s: %d is outside %d-%d" % (name, bound, lo, hi))

        values.update(range(start, end + 1, step))

    return values, star


def compress(values):
    """[1,2,3,5] -> '1-3,5' for readable output."""
    values = sorted(values)
    if not values:
        return ""
    runs = []
    start = prev = values[0]
    for v in values[1:]:
        if v == prev + 1:
            prev = v
            continue
        runs.append((start, prev))
        start = prev = v
    runs.append((start, prev))
    return ",".join(str(a) if a == b else "%d-%d" % (a, b) for a, b in runs)


class CronExpr:
    def __init__(self, expr):
        self.expr = expr.strip()
        text = MACROS.get(self.expr.lower(), self.expr)
        fields = text.split()
        if len(fields) != 5:
            raise CronError("expected 5 fields, got %d: %r" % (len(fields), expr))

        parsed = [parse_field(f, lo, hi, name)
                  for f, (lo, hi), name in zip(fields, FIELD_RANGES, FIELD_NAMES)]

        self.minutes, self.minute_star = parsed[0]
        self.hours, self.hour_star = parsed[1]
        self.days, self.day_star = parsed[2]
        self.months, self.month_star = parsed[3]
        self.weekdays, self.weekday_star = parsed[4]

        if 7 in self.weekdays:               # 7 is Sunday, same as 0
            self.weekdays.discard(7)
            self.weekdays.add(0)

    # ---- matching -------------------------------------------------

    def day_matches(self, day):
        if day.month not in self.months:
            return False

        dom_ok = day.day in self.days
        dow_ok = ((day.weekday() + 1) % 7) in self.weekdays   # Monday=0 -> cron 1

        if self.day_star and self.weekday_star:
            return True
        if self.day_star:
            return dow_ok
        if self.weekday_star:
            return dom_ok
        return dom_ok or dow_ok            # both restricted: either one is enough

    # ---- scheduling -----------------------------------------------

    def next_runs(self, start, count):
        """The next `count` times strictly after `start`, as naive datetimes."""
        if count < 1:
            return []
        t = start.replace(second=0, microsecond=0) + timedelta(minutes=1)
        limit = t + timedelta(days=MAX_SEARCH_DAYS)
        found = []

        while len(found) < count:
            if t > limit:
                if found:
                    raise CronError("%r runs only %d time(s) within %d years of %s"
                                    % (self.expr, len(found), MAX_SEARCH_DAYS // 366,
                                       start.strftime("%Y-%m-%d %H:%M")))
                raise CronError("%r never runs within %d years of %s"
                                % (self.expr, MAX_SEARCH_DAYS // 366,
                                   start.strftime("%Y-%m-%d %H:%M")))
            if not self.day_matches(t):
                t = (t + timedelta(days=1)).replace(hour=0, minute=0)
                continue
            if t.hour not in self.hours:
                t = (t + timedelta(hours=1)).replace(minute=0)
                continue
            if t.minute not in self.minutes:
                t += timedelta(minutes=1)
                continue
            found.append(t)
            t += timedelta(minutes=1)
            # The bound is measured from the last match, not from the start:
            # three leap days are 12 years apart, and a bound fixed at the start
            # made the search give up (with a "never runs" message) after two.
            limit = t + timedelta(days=MAX_SEARCH_DAYS)

        return found

    # ---- describing -----------------------------------------------

    def explain(self):
        def field(values, star, unit, full_size):
            # A star with a step ("*/20") covers only a few values, so calling it
            # "every minute" would be a lie: list what it actually matches.
            if star and len(values) == full_size:
                return "every %s" % unit
            return "%s %s" % (unit, compress(values))

        parts = [
            field(self.minutes, self.minute_star, "minute", 60),
            field(self.hours, self.hour_star, "hour", 24),
        ]
        if not (self.day_star and self.weekday_star):
            if self.day_star:
                parts.append("weekday %s" % compress(self.weekdays))
            elif self.weekday_star:
                parts.append("day %s of the month" % compress(self.days))
            else:
                parts.append("day %s of the month or weekday %s"
                             % (compress(self.days), compress(self.weekdays)))
        if not self.month_star:
            parts.append("month %s" % compress(self.months))
        return "; ".join(parts)


def _usage(stream=sys.stdout):
    print("usage: minicron.py <check|next|explain> \"<expr>\" [count] [--from \"YYYY-MM-DD HH:MM\"]",
          file=stream)


def main(argv):
    if len(argv) < 3:
        _usage(sys.stderr)
        return 2

    command, expr = argv[1], argv[2]
    rest = argv[3:]

    count = 1
    start = datetime.now()
    i = 0
    while i < len(rest):
        arg = rest[i]
        if arg == "--from":
            if i + 1 >= len(rest):
                print("minicron: --from needs a timestamp", file=sys.stderr)
                return 2
            try:
                start = datetime.strptime(rest[i + 1], "%Y-%m-%d %H:%M")
            except ValueError:
                print("minicron: --from wants \"YYYY-MM-DD HH:MM\"", file=sys.stderr)
                return 2
            i += 2
            continue
        if not arg.isdigit():
            print("minicron: unexpected argument %r" % arg, file=sys.stderr)
            return 2
        count = int(arg)
        i += 1

    try:
        cron = CronExpr(expr)
        if command == "check":
            print("ok: %s" % cron.explain())
            return 0
        if command == "explain":
            print(cron.explain())
            return 0
        if command == "next":
            for t in cron.next_runs(start, count):
                print(t.strftime("%Y-%m-%d %H:%M"))
            return 0
    except CronError as err:
        print("minicron: %s" % err, file=sys.stderr)
        return 1

    _usage(sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
