# mini-cron

A cron expression parser and next-run calculator, in one Python file. It reads
the five fields, works out when the job actually fires, and prints the next
times. No daemon, no dependencies, no `crontab` file: it answers the question
"when does this run next?" and nothing else.

```
$ python3 minicron.py next "*/15 9-17 * * 1-5" 5 --from "2026-12-26 08:00"
2026-12-28 09:00
2026-12-28 09:15
2026-12-28 09:30
2026-12-28 09:45
2026-12-28 10:00
```

December 26, 2026 is a Saturday, so a Monday-to-Friday schedule correctly jumps
to Monday morning rather than answering with Saturday.

## What it does

- Parses the standard five fields: minute, hour, day of month, month, day of week.
- Supports `*`, a number, a range `a-b`, a step `*/n` or `a-b/n`, and comma-separated lists of those.
- Accepts the usual shortcuts: `@hourly`, `@daily`, `@midnight`, `@weekly`, `@monthly`, `@yearly`, `@annually`.
- Handles day of week `7` as Sunday, the same as `0`.
- Applies cron's day rule: when **both** day-of-month and day-of-week are restricted, a day matches if **either** matches.
- Rejects bad expressions with the field name and the reason, instead of silently doing something else.
- Answers `next`, `check` and `explain` from the command line.

## How it works

```
expr text --> split into 5 fields --> each field becomes a set of values
                                 --> day/date matching + a search loop
```

**Parsing.** Each field is parsed into a set of integers. A bare `n` is a set of
one, `a-b` is a range, `/n` takes every nth value of the range it is attached to.
Validation happens per field against that field's real range, so `60` in the
minute field is an error rather than a value that never matches.

**Matching a day.** Month is a filter: if the month does not match, nothing else
matters. Then the day-of-month and day-of-week sets are combined by the cron
rule, which is the part people get wrong:

| day of month | day of week | a day matches when |
| --- | --- | --- |
| `*` | `*` | always |
| `*` | restricted | the weekday matches |
| restricted | `*` | the day number matches |
| restricted | restricted | **either** matches |

That last row is why `0 0 13 * 5` fires on every Friday *and* on the 13th of
every month, not only on Friday the 13th.

**Finding the next run.** The search does not walk minute by minute through the
calendar. It walks day by day, skips whole hours that cannot match, and only then
walks minutes inside a matching hour. A day that does not match costs one step.

```
day does not match      -> jump to the next day, 00:00
hour does not match     -> jump to the next hour, :00
minute does not match   -> next minute
otherwise               -> that is a run
```

The bound is the gap between runs, not the total span: it gives up if it cannot
find the *next* run within eight years, which is what makes `0 0 30 2 *` (the
30th of February) report that it never runs instead of looping forever. Eight
years is chosen because the rarest real case, February 29, recurs every four
years and sometimes every eight.

## Run it

```bash
python3 minicron.py check   "*/15 * * * *"       # is it valid?
python3 minicron.py next    "0 9 * * 1-5" 5      # the next 5 runs, from now
python3 minicron.py next    "0 0 * * *" 3 --from "2026-12-26 05:00"
python3 minicron.py explain "0 0 13 * 5"
sh tests/run_tests.sh                            # 31 tests
```

No dependencies beyond the Python 3 standard library.

## Real output

```
$ python3 minicron.py explain "0 0 13 * 5"
minute 0; hour 0; day 13 of the month or weekday 5

$ python3 minicron.py next "0 0 29 2 *" 3 --from "2026-12-26 00:00"
2028-02-29 00:00
2032-02-29 00:00
2036-02-29 00:00

$ python3 minicron.py check "60 * * * *"
minicron: minute: 60 is outside 0-59
$ echo $?
1

$ python3 minicron.py check "*/0 * * * *"
minicron: minute: step must be 1 or more, got 0

$ python3 minicron.py next "0 0 30 2 *"
minicron: '0 0 30 2 *' never runs within 8 years of 2026-12-26 08:50
```

Speed, measured on 1,000 runs of `*/5 * * * *`:

| what | time |
| --- | --- |
| 1,000 next runs of `*/5 * * * *` | 3.7 ms (3.7 us per run) |
| 5 leap days of `0 0 29 2 *` (20 years of calendar) | 5.4 ms |

## Tests

31 tests, in `tests/test_minicron.py`, run with `sh tests/run_tests.sh`:

- parsing: sets for stars, lists, ranges and steps; `7` as Sunday; macros
- eleven bad expressions, each checked for the message it should produce
- the four day-matching rules, one test each
- next-run cases: every minute, quarter-hourly, business hours skipping a weekend,
  monthly, the 31st skipping short months, leap day, year rollover, and "next"
  meaning strictly after the start so a job cannot fire twice
- impossible expressions, and the search bound
- the command line: exit codes and messages for good input, a bad expression and
  bad usage

## Bugs this caught in itself

**1. Asking for three leap days said "never runs".** The search bound was
measured from the start time, so a request for `0 0 29 2 *` three times ran out
of its eight-year window after the second result and reported the expression as
impossible, even though it had already found two valid dates. The bound is now
measured from the last match, and a separate message says when it found some runs
but not enough. There is a test for exactly this.

**2. `explain` called `*/20` "every minute".** The star flag meant "this field
was written with a star", and `*/20` starts with a star, so the description said
every minute while the field matched three values. The explanation now compares
the number of matched values against the size of the field's range, so a stepped
star is listed as `minute 0,20,40`.

**3. The first version of one test asserted the wrong thing.** It expected five
leap days to fail as "out of bounds", which was true under the old start-anchored
bound and false after the fix. The test was rewritten to assert the real rule
(the bound is the gap between runs), which is now what the README claims.

## Limits

- Five fields only: no seconds field and no year field.
- No month or weekday names (`JAN`, `MON`); numbers only.
- No `@reboot`, and no timezone handling: times are naive local datetimes, which
  is fine where there is no daylight saving and wrong where there is.
- `n/step` (for example `5/10`) is accepted and means "from n to the top of the
  range, every step". Vixie cron does not accept that form everywhere; this is a
  deliberate convenience, not a compatibility claim.
- No `crontab` file parsing and no scheduler: this is the calendar arithmetic, not
  the thing that runs your jobs.
- The day-by-day search is fast enough for a handful of expressions, but it is not
  a compiled index: 1,000 runs of a rare expression like the leap-day one costs a
  few milliseconds each.

## What I learned

- The day-of-month/day-of-week rule is the whole reason this is worth writing
  carefully. It is a small table, and getting the "both restricted" row wrong
  changes when jobs run, silently.
- A search bound has to be anchored to the right thing. Anchoring it to the start
  made a correct expression look impossible, and the error message said the
  opposite of what was true.
- Description code can lie in a way tests do not catch unless the test looks at
  the text: "every minute" for `*/20` was wrong for weeks' worth of plausible
  inputs and invisible in the matching logic.
- The cheapest performance win was not clever parsing but skipping whole days and
  hours instead of stepping minutes: a Saturday-to-Monday jump costs one iteration.

## AI assistance

Built with an AI coding agent (Instinct), directed and reviewed by Amrithesh Mt:
the parser, the matching rules, the search, the test suite and this README were
produced in that session, and every output above is copied from real runs of this
code. It is not a copy of an existing implementation. The bugs listed above were
real failures hit while building it, kept in rather than tidied away.
