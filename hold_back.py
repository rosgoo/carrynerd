#!/usr/bin/env python3
"""
Keep one brand's bad night from costing every other brand theirs.

validate.py refuses the whole catalogue when a single brand collapses or
vanishes, which is the right call about that brand and the wrong one about the
other hundred. From 2026-09-10 Peak Design fell to zero bags over a paging bug
in fetch.py, and for 52 nights the gate held back every price on the site to
protect 31 rows. Nothing was wrong with the remaining 7,400; they were simply
downstream of the same exit code. GitHub then disabled the schedule for
inactivity and the catalogue stopped moving altogether.

This runs between normalize.py and everything else. For each brand that the
gate would refuse — gone, or down by more than --max-brand-drop against the
published catalogue — it puts the published rows back in place of tonight's.
That brand is served a day stale, exactly as a brand whose fetch failed already
is, and the rest of the catalogue publishes. What was held and for how long is
written to meta.held_back, which validate.py warns about and the nightly raises
an issue for, so it is a brand under repair rather than one quietly frozen.

Two limits keep this from becoming a way to stop looking:

  --max-held   More brands than this collapsing on one night (by default a
               tenth of the roster) is not several stores changing at once, it
               is this pipeline. Nothing is held,
               the catalogue is left as normalize.py wrote it, and the gate
               fails the way it always has.
  the name     A hold is per brand and by name in the log and the issue. The
               nights counter carries from one published catalogue to the next,
               so "held 9 nights" is on the page for whoever reads it.

A brand named in --allow-brands-gone, or one that existed only inside a removed
source, is leaving on purpose and is never held.

    python3 hold_back.py --baseline data/bags.baseline.json
    python3 hold_back.py --baseline data/bags.baseline.json --max-brand-drop 0.6
"""

import argparse
import json
import os
import sys
import time

from validate import MIN_BRAND_BAGS, removed_orphans

HERE = os.path.dirname(os.path.abspath(__file__))
BAGS = os.path.join(HERE, "data", "bags.json")

# One or two brands breaking on the same night happens: a store replatforms, a
# feed changes shape. Past a handful it is one cause, and the cause is ours.
#
# A tenth of the roster, and never fewer than five. Five flat was the first
# guess and the first real night disproved it: the schedule had been off for
# forty days, every raw/ cache had been evicted, and the nine brands that were
# being served from a cached catalogue — retired sources, two fetches that have
# failed for months, a page adapter that fills in over several nights — all
# fell at once. Each of them is exactly the case this script exists for, and
# the flat cap handed the whole night to the gate instead. Nine of 114 is a
# bad night; a third of the roster is a broken pipeline, and that still stops.
MAX_HELD = 5
MAX_HELD_SHARE = 0.10


def held_limit(brands, floor=MAX_HELD, share=MAX_HELD_SHARE):
    return max(floor, int(brands * share))


def by_brand(doc):
    out = {}
    for bag in doc.get("bags") or []:
        slug = bag.get("brand_slug")
        if slug:
            out.setdefault(slug, []).append(bag)
    return out


def collapsed(now, before, fail_drop, allowed):
    """{slug: (published, tonight)} for every brand the gate would refuse.

    The same two tests validate.py applies, so that what is held is exactly
    what would have failed: any brand that vanished, and any brand of at least
    MIN_BRAND_BAGS that lost more than `fail_drop` of its rows.
    """
    out = {}
    for slug, rows in sorted(before.items()):
        if slug in allowed:
            continue
        was, remains = len(rows), len(now.get(slug) or [])
        if remains == 0:
            out[slug] = (was, 0)
        elif was >= MIN_BRAND_BAGS and (was - remains) / was > fail_drop:
            out[slug] = (was, remains)
    return out


def hold(payload, prev, fail_drop, allowed, max_held, today):
    """Mutates `payload` in place. Returns (held, refused).

    `held` is the meta.held_back mapping; `refused` is the list of collapsed
    brands when there were too many to hold, in which case nothing was changed.
    """
    now, before = by_brand(payload), by_brand(prev)
    down = collapsed(now, before, fail_drop,
                     set(allowed) | removed_orphans(prev))
    meta = payload.setdefault("meta", {})
    if max_held is None:
        max_held = held_limit(len(before))
    if len(down) > max_held:
        meta.pop("held_back", None)
        return {}, sorted(down)

    earlier = (prev.get("meta") or {}).get("held_back") or {}
    held = {}
    for slug, (was, remains) in down.items():
        last = earlier.get(slug) or {}
        held[slug] = {
            "since": last.get("since") or today,
            "nights": int(last.get("nights") or 0) + 1,
            "published": was,
            "fetched": remains,
        }

    if held:
        kept = [b for b in payload.get("bags") or []
                if b.get("brand_slug") not in held]
        for slug in held:
            kept.extend(before[slug])
        payload["bags"] = kept
        # The three totals normalize.py stamped describe the rows it wrote, and
        # the gate compares them against the published ones. Coverage is left
        # alone: enrich.py recomputes it over whatever rows are here.
        meta["bag_count"] = len(kept)
        meta["brand_count"] = len({b.get("brand_slug") for b in kept})
        meta["sku_count"] = sum(b.get("variant_count") or 0 for b in kept)
        meta["categories"] = sorted({b["category"] for b in kept
                                     if b.get("category")})
        meta["held_back"] = held
    else:
        meta.pop("held_back", None)
    return held, []


def describe(held):
    return ", ".join(
        f"{slug} ({h['published']} -> {h['fetched']}, night {h['nights']})"
        for slug, h in sorted(held.items()))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--baseline", required=True,
                    help="the published catalogue to compare against and to "
                         "take held rows from")
    ap.add_argument("--max-brand-drop", type=float, default=0.4,
                    help="fraction of its bags a brand may lose before it is "
                         "held; keep equal to validate.py's (default 0.4)")
    ap.add_argument("--allow-brands-gone", default="",
                    help="comma-separated brand slugs that are meant to leave "
                         "or shrink on this run, and are not held")
    ap.add_argument("--max-held", type=int, default=None,
                    help=f"hold nothing when more than this many brands "
                         f"collapse at once (default: "
                         f"{MAX_HELD_SHARE:.0%} of the published brands, at "
                         f"least {MAX_HELD})")
    args = ap.parse_args()

    try:
        with open(BAGS) as f:
            payload = json.load(f)
    except FileNotFoundError:
        sys.exit("no data/bags.json — run normalize.py first")
    try:
        with open(args.baseline) as f:
            prev = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        # Not this script's to judge: validate.py --require-baseline is what
        # decides whether a missing baseline stops the run.
        print(f"hold-back: no usable baseline at {args.baseline} ({e}) — "
              f"nothing to hold against")
        return 0

    allowed = {s.strip() for s in args.allow_brands_gone.split(",")
               if s.strip()}
    held, refused = hold(payload, prev, args.max_brand_drop, allowed,
                         args.max_held, time.strftime("%Y-%m-%d", time.gmtime()))

    summary, fresh = "", ""
    if refused:
        print(f"hold-back: {len(refused)} brands collapsed at once "
              f"({', '.join(refused)}) — more than the limit, so nothing is "
              f"held and the gate decides")
    elif held:
        summary = describe(held)
        # Only the holds that began tonight are worth an issue comment. A brand
        # held for a month is on the gate's warning every night; saying so on
        # the issue every night as well is how a thread reaches 52 comments
        # that nobody opens.
        fresh = describe({s: h for s, h in held.items() if h["nights"] == 1})
        print(f"::warning::hold-back: serving the published rows for "
              f"{len(held)} brand(s) whose catalogue collapsed tonight: "
              f"{summary}")
    else:
        print("hold-back: no brand collapsed against the published catalogue")

    # Written even when nothing changed, so a brand that recovered drops out of
    # meta.held_back on the night it does.
    with open(BAGS, "w") as f:
        json.dump(payload, f, indent=1)

    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as f:
            f.write(f"held={summary}\n")
            f.write(f"new_held={fresh}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
