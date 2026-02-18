#!/usr/bin/env python3
"""Analyze a Dwarf Fortress legends XML file focused on wars and conflicts.

Usage:
    python3 analyze_wars.py <file>                    # Top conflicts ranked by score
    python3 analyze_wars.py <file> 42                 # Full timeline for collection ID 42
    python3 analyze_wars.py <file> "goblin war"       # Search by war name substring
    python3 analyze_wars.py <file> --format json      # JSON output to stdout
"""

import argparse
import json
import os
import sys
from collections import defaultdict, Counter

from df_legends_common import (
    HF_FIELDS, clean_xml, parse_xml, format_time,
    resolve_hf, resolve_site, resolve_entity,
    format_event_details, sort_events,
)

COMBAT_EVENTS = {
    "attacked site", "hf attacked site", "field battle", "squad vs squad",
    "hf destroyed site", "plundered site", "site taken over", "razed structure",
    "hf simple battle event", "tactical situation", "site dispute", "reclaim site",
}

COLLECTION_WAR_TYPES = {"war", "battle", "siege", "attack", "raid", "insurrection", "journey"}


def parse_args():
    parser = argparse.ArgumentParser(
        description="Analyze a Dwarf Fortress legends XML file focused on wars and conflicts."
    )
    parser.add_argument("file", help="Path to the legends XML file")
    parser.add_argument("target", nargs="?", default=None,
                        help="Collection ID (integer) or name substring for full conflict timeline")
    parser.add_argument("-n", "--top", type=int, default=30, metavar="N",
                        help="Number of top conflicts to show in list mode (default: 30)")
    parser.add_argument("--format", choices=["text", "json"], default="text",
                        dest="output_format", help="Output format (default: text)")
    return parser.parse_args()


def score_conflict(deaths, battle_count, sites_involved, start_year, end_year):
    duration = 0
    try:
        duration = max(0, int(end_year) - int(start_year))
    except (ValueError, TypeError):
        pass
    return deaths * 3 + battle_count * 10 + sites_involved * 5 + duration


def build_conflicts(collections, all_events):
    """Build conflict records from event collections plus fallback grouping."""
    conflicts = []
    collection_event_sets = {}

    # Primary: use named collections of war/battle/siege types
    for c in collections:
        ctype = c.get("type", "").lower()
        cid = c.get("id", "")
        coll_events = c.get("_events", [])
        collection_event_sets[cid] = set(coll_events)

        if ctype not in COLLECTION_WAR_TYPES:
            continue

        deaths = 0
        battle_count = 0
        sites = set()
        sub_collection_types = Counter()

        for eid in coll_events:
            ev = all_events.get(eid, {})
            etype = ev.get("type", "")
            if etype == "hf died":
                deaths += 1
            if etype in COMBAT_EVENTS:
                battle_count += 1
            sid = ev.get("site_id", "")
            if sid and sid != "-1":
                sites.add(sid)
            sub_collection_types[etype] += 1

        conflicts.append({
            "id": cid,
            "name": c.get("name", ""),
            "type": ctype,
            "start_year": c.get("start_year", "?"),
            "end_year": c.get("end_year", "?"),
            "aggressor_ent_id": c.get("aggressor_ent_id", c.get("attacking_enid", "")),
            "defender_ent_id": c.get("defender_ent_id", c.get("defending_enid", "")),
            "deaths": deaths,
            "battle_count": battle_count,
            "sites_involved": sites,
            "event_count": len(coll_events),
            "event_types": sub_collection_types,
            "_events": coll_events,
        })

    # Fallback: group combat events by (attacker_civ, defender_civ) if no collections cover them
    covered = set()
    for c in conflicts:
        covered.update(c["_events"])

    uncovered_combat = defaultdict(list)
    for eid, ev in all_events.items():
        if eid in covered:
            continue
        etype = ev.get("type", "")
        if etype not in COMBAT_EVENTS:
            continue
        att = ev.get("attacker_civ_id", ev.get("civ_id", ""))
        dfn = ev.get("defender_civ_id", "")
        key = tuple(sorted([att, dfn]))
        uncovered_combat[key].append(eid)

    for key, eids in uncovered_combat.items():
        if len(eids) < 3:
            continue
        deaths = sum(1 for eid in eids if all_events.get(eid, {}).get("type") == "hf died")
        sites = set()
        years = []
        for eid in eids:
            ev = all_events.get(eid, {})
            sid = ev.get("site_id", "")
            if sid and sid != "-1":
                sites.add(sid)
            try:
                years.append(int(ev.get("year", 0)))
            except ValueError:
                pass
        start_year = str(min(years)) if years else "?"
        end_year = str(max(years)) if years else "?"
        att, dfn = key[0], key[1]
        conflicts.append({
            "id": None,
            "name": "",
            "type": "conflict",
            "start_year": start_year,
            "end_year": end_year,
            "aggressor_ent_id": att,
            "defender_ent_id": dfn,
            "deaths": deaths,
            "battle_count": len(eids),
            "sites_involved": sites,
            "event_count": len(eids),
            "event_types": Counter(all_events.get(eid, {}).get("type", "") for eid in eids),
            "_events": eids,
        })

    return conflicts


def build_list_json(ranked, conflicts_by_id, entities, top_n):
    top_conflicts = []
    for rank, (score, cf) in enumerate(ranked[:top_n], 1):
        top_conflicts.append({
            "rank": rank,
            "id": cf["id"],
            "name": cf["name"],
            "type": cf["type"],
            "start_year": cf["start_year"],
            "end_year": cf["end_year"],
            "aggressor": resolve_entity(cf["aggressor_ent_id"], entities) or cf["aggressor_ent_id"] or "unknown",
            "defender": resolve_entity(cf["defender_ent_id"], entities) or cf["defender_ent_id"] or "unknown",
            "deaths": cf["deaths"],
            "battles": cf["battle_count"],
            "sites_involved": len(cf["sites_involved"]),
            "score": score,
        })

    type_counts = Counter(cf["type"] for _, cf in ranked)
    conflict_type_summary = [{"type": t, "count": c} for t, c in type_counts.most_common()]
    total_combat = sum(cf["battle_count"] for _, cf in ranked)

    return {
        "top_conflicts": top_conflicts,
        "conflict_type_summary": conflict_type_summary,
        "total_combat_events": total_combat,
    }


def build_detail_json(cf, entities, sites, hf_info, all_events):
    events_sorted = sort_events(cf["_events"], all_events)
    event_list = []
    for yr, sc, eid, ev in events_sorted:
        event_list.append({
            "id": eid,
            "type": ev.get("type", ""),
            "year": yr,
            "timestamp": format_time(yr, sc),
            "details": {k: v for k, v in ev.items()
                        if k not in ("id", "type", "year", "sec") and v not in ("-1", "", "-1,-1")},
        })

    figure_appearances = Counter()
    for eid in cf["_events"]:
        ev = all_events.get(eid, {})
        for field in HF_FIELDS:
            v = ev.get(field, "")
            if v and v != "-1":
                figure_appearances[v] += 1
    notable_figures = [
        {"hfid": hfid, "name": resolve_hf(hfid, hf_info) or "unknown", "appearances": count}
        for hfid, count in figure_appearances.most_common(15)
    ]

    return {
        "id": cf["id"],
        "name": cf["name"],
        "type": cf["type"],
        "start_year": cf["start_year"],
        "end_year": cf["end_year"],
        "aggressor": resolve_entity(cf["aggressor_ent_id"], entities) or cf["aggressor_ent_id"] or "unknown",
        "defender": resolve_entity(cf["defender_ent_id"], entities) or cf["defender_ent_id"] or "unknown",
        "deaths": cf["deaths"],
        "battles": cf["battle_count"],
        "sites_involved": list(cf["sites_involved"]),
        "event_types": [{"type": t, "count": c} for t, c in cf["event_types"].most_common()],
        "notable_figures": notable_figures,
        "events": event_list,
    }


def main():
    args = parse_args()

    if not os.path.isfile(args.file):
        print(f"ERROR: File not found: {args.file}", file=sys.stderr)
        sys.exit(1)

    content = clean_xml(args.file)
    root = parse_xml(content)
    del content

    # ── Sites ────────────────────────────────────────────────────────────────
    print("Extracting sites...", file=sys.stderr)
    sites = {}
    for site in root.findall(".//sites/site"):
        sid = site.findtext("id", "")
        sites[sid] = {"name": site.findtext("name", "unnamed"), "type": site.findtext("type", "")}
    print(f"  {len(sites)} sites", file=sys.stderr)

    # ── Entities ─────────────────────────────────────────────────────────────
    print("Extracting entities...", file=sys.stderr)
    entities = {}
    for ent in root.findall(".//entities/entity"):
        entities[ent.findtext("id", "")] = ent.findtext("name", "unnamed")
    print(f"  {len(entities)} entities", file=sys.stderr)

    # ── Historical figures ───────────────────────────────────────────────────
    print("Extracting historical figures...", file=sys.stderr)
    hf_info = {}
    for hf in root.findall(".//historical_figures/historical_figure"):
        hfid = hf.findtext("id", "")
        hf_info[hfid] = {
            "name": hf.findtext("name", "unnamed"),
            "race": hf.findtext("race", ""),
        }
    print(f"  {len(hf_info)} figures", file=sys.stderr)

    # ── Artifacts ────────────────────────────────────────────────────────────
    print("Extracting artifacts...", file=sys.stderr)
    artifacts = {}
    for art in root.findall(".//artifacts/artifact"):
        aid = art.findtext("id", "")
        item_el = art.find("item")
        item_name = item_el.findtext("name_string", "") if item_el is not None else ""
        artifacts[aid] = item_name or "artifact#" + aid
    print(f"  {len(artifacts)} artifacts", file=sys.stderr)

    # ── Events ───────────────────────────────────────────────────────────────
    print("Extracting events...", file=sys.stderr)
    all_events = {}
    for evt in root.findall(".//historical_events/historical_event"):
        eid = evt.findtext("id", "")
        etype = evt.findtext("type", "")
        ev_data = {
            "id": eid, "type": etype,
            "year": evt.findtext("year", "0"),
            "sec": evt.findtext("seconds72", "-1"),
        }
        for child in evt:
            if child.tag not in ("id", "type", "year", "seconds72"):
                ev_data[child.tag] = child.text or ""
        all_events[eid] = ev_data
    print(f"  {len(all_events)} events", file=sys.stderr)

    # ── Event Collections ────────────────────────────────────────────────────
    print("Extracting event collections...", file=sys.stderr)
    collections = []
    for coll in root.findall(".//historical_event_collections/historical_event_collection"):
        c = {}
        coll_events = []
        for child in coll:
            if child.tag == "event":
                coll_events.append(child.text or "")
            elif child.tag != "eventcol":
                c[child.tag] = child.text or ""
        c["_events"] = coll_events
        collections.append(c)
    print(f"  {len(collections)} collections", file=sys.stderr)

    root.clear()

    conflicts = build_conflicts(collections, all_events)
    ranked = []
    for cf in conflicts:
        s = score_conflict(cf["deaths"], cf["battle_count"],
                           len(cf["sites_involved"]), cf["start_year"], cf["end_year"])
        ranked.append((s, cf))
    ranked.sort(key=lambda x: x[0], reverse=True)

    # ── Handle target ─────────────────────────────────────────────────────────
    target = args.target
    if target and not target.isdigit():
        search = target.lower()
        matches = [(s, cf) for s, cf in ranked if search in cf["name"].lower()]
        if not matches:
            print(f"\nNo conflicts found matching '{target}'", file=sys.stderr)
            return
        if len(matches) == 1:
            target = matches[0][1]["id"]
            print(f"\nFound: {matches[0][1]['name'].title()} (ID:{target})", file=sys.stderr)
        else:
            print(f"\nMultiple matches for '{target}':", file=sys.stderr)
            for s, cf in matches:
                print(f"  ID:{cf['id']} - {cf['name'].title()} ({cf['type']}) "
                      f"score:{s} deaths:{cf['deaths']}", file=sys.stderr)
            print("\nRe-run with a specific ID.", file=sys.stderr)
            return

    # ── DETAIL MODE ──────────────────────────────────────────────────────────
    if target is not None:
        cf_match = next((cf for _, cf in ranked if cf["id"] == target), None)
        if cf_match is None:
            print(f"\nERROR: Conflict/collection ID '{target}' not found!", file=sys.stderr)
            sys.exit(1)

        if args.output_format == "json":
            result = build_detail_json(cf_match, entities, sites, hf_info, all_events)
            print(json.dumps(result, indent=2))
            return

        agg = resolve_entity(cf_match["aggressor_ent_id"], entities) or cf_match["aggressor_ent_id"] or "unknown"
        dfn = resolve_entity(cf_match["defender_ent_id"], entities) or cf_match["defender_ent_id"] or "unknown"
        print("\n" + "=" * 80)
        label = cf_match["type"].title()
        if cf_match["name"]:
            label += ": " + cf_match["name"].title()
        print(f"CONFLICT: {label} (ID:{cf_match['id']})")
        print(f"  Years: {cf_match['start_year']} – {cf_match['end_year']}")
        print(f"  Aggressor: {agg.title()}  |  Defender: {dfn.title()}")
        print(f"  Deaths: {cf_match['deaths']}  Battles: {cf_match['battle_count']}")
        print(f"  Sites involved: {len(cf_match['sites_involved'])}")
        print("=" * 80)

        if cf_match["event_types"]:
            print("\n  EVENT TYPE BREAKDOWN:")
            for etype, count in cf_match["event_types"].most_common():
                print(f"    {etype}: {count}")

        figure_appearances = Counter()
        for eid in cf_match["_events"]:
            ev = all_events.get(eid, {})
            for field in HF_FIELDS:
                v = ev.get(field, "")
                if v and v != "-1":
                    figure_appearances[v] += 1
        if figure_appearances:
            print(f"\n  MOST REFERENCED FIGURES:")
            for hfid, count in figure_appearances.most_common(15):
                name = resolve_hf(hfid, hf_info) or "unknown"
                print(f"    {name}: {count} events")

        print(f"\n  FULL TIMELINE ({cf_match['event_count']} events):")
        print("-" * 80)
        events_sorted = sort_events(cf_match["_events"], all_events)
        for yr, sc, eid, ev in events_sorted:
            etype = ev.get("type", "?")
            ts = format_time(yr, sc)
            details = format_event_details(ev, sites, entities, hf_info, artifacts)
            print(f"\n  [{ts}] {etype.upper()}")
            for d in details:
                print(f"      {d}")

        print("\n\nANALYSIS COMPLETE")
        return

    # ── LIST MODE ────────────────────────────────────────────────────────────
    if args.output_format == "json":
        result = build_list_json(ranked, {}, entities, args.top)
        print(json.dumps(result, indent=2))
        return

    print("\n" + "=" * 80)
    print(f"TOP {args.top} CONFLICTS RANKED BY SCORE")
    print("=" * 80)

    for rank, (score, cf) in enumerate(ranked[:args.top], 1):
        agg = resolve_entity(cf["aggressor_ent_id"], entities) or cf["aggressor_ent_id"] or "unknown"
        dfn = resolve_entity(cf["defender_ent_id"], entities) or cf["defender_ent_id"] or "unknown"
        label = cf["type"].title()
        if cf["name"]:
            label += ": " + cf["name"].title()
        cid = cf["id"] or "N/A"
        print(f"\n  #{rank}: {label} (ID:{cid}) SCORE:{score}")
        print(f"    Years: {cf['start_year']} – {cf['end_year']}")
        print(f"    Aggressor: {agg.title()}  |  Defender: {dfn.title()}")
        print(f"    Deaths:{cf['deaths']}  Battles:{cf['battle_count']}  "
              f"Sites:{len(cf['sites_involved'])}  Events:{cf['event_count']}")

    type_counts = Counter(cf["type"] for _, cf in ranked)
    print("\n\n" + "=" * 80)
    print("CONFLICT TYPE SUMMARY")
    print("=" * 80)
    for ctype, count in type_counts.most_common():
        print(f"  {ctype}: {count}")

    total_deaths = sum(cf["deaths"] for _, cf in ranked)
    total_battles = sum(cf["battle_count"] for _, cf in ranked)
    print(f"\n  Total deaths across all conflicts: {total_deaths}")
    print(f"  Total combat events: {total_battles}")

    print(f"\n\nUse '{sys.argv[0]} <file> <ID>' for a full conflict timeline.", file=sys.stderr)
    print("\n\nANALYSIS COMPLETE")


if __name__ == "__main__":
    main()
