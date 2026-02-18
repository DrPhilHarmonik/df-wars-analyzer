# analyze_wars.py

Command-line utility to analyze a **Dwarf Fortress** *legends.xml* file
with a focus on **wars, battles, and armed conflicts**. Operates in two
modes:

- **List mode** — ranks all detected conflicts by score and prints a
  summary table
- **Detail mode** — prints full statistics and a chronological event
  timeline for a specific conflict

## Requirements

- Python 3.x
- [`defusedxml`](https://pypi.org/project/defusedxml/) (optional but recommended — falls back to `xml.etree.ElementTree` if not installed)

```
pip install defusedxml
```

## Usage

```
python3 analyze_wars.py <file> [target] [options]
```

| Argument | Description |
|---|---|
| `file` | Path to the legends XML file |
| `target` | Collection ID (integer) or name substring — triggers detail mode |
| `-n`, `--top N` | Number of top conflicts to show in list mode (default: `30`) |
| `--format text\|json` | Output format (default: `text`) |

Progress messages are written to **stderr**. Analysis output goes to
**stdout**:

```bash
# Clean output only
python3 analyze_wars.py legends.xml 2>/dev/null

# JSON to a file, progress visible in terminal
python3 analyze_wars.py legends.xml --format json > wars.json
```

### Examples

```bash
# Top 30 conflicts ranked by score
python3 analyze_wars.py legends.xml

# Top 10 conflicts
python3 analyze_wars.py legends.xml -n 10

# Full timeline for collection ID 42
python3 analyze_wars.py legends.xml 42

# Search by name substring (case-insensitive)
python3 analyze_wars.py legends.xml "goblin war"

# JSON list output
python3 analyze_wars.py legends.xml --format json 2>/dev/null | python3 -m json.tool

# JSON detail for collection 42
python3 analyze_wars.py legends.xml 42 --format json 2>/dev/null | python3 -m json.tool
```

### Name search

If `target` is not a number, the script does a case-insensitive
substring match against all conflict names:

- **One match** — proceeds directly to detail mode for that conflict
- **Multiple matches** — prints a candidate list and exits; re-run with
  a specific collection ID
- **No matches** — prints a message and exits

## Conflict detection

Conflicts are identified in two passes:

1. **Named collections** — any `historical_event_collection` whose
   `type` is one of `war`, `battle`, `siege`, `attack`, `raid`, or
   `insurrection` is treated as a distinct conflict.

2. **Fallback grouping** — combat events not covered by any named
   collection are grouped by `(attacker_civ_id, defender_civ_id)` pair.
   Groups with fewer than 3 events are ignored.

The combat event types counted as battles are:

```
attacked site       hf attacked site     field battle        squad vs squad
hf destroyed site   plundered site       site taken over     razed structure
hf simple battle event   tactical situation   site dispute   reclaim site
```

## Output

### Text — list mode

Prints up to `N` conflicts ranked by score. For each conflict:

- Name (if any), type, and collection ID
- Year range
- Aggressor and defender entity names (when resolvable)
- Deaths, battle count, sites involved, total event count

A **conflict type summary** follows the ranked list.

### Text — detail mode

For the selected conflict:

- Header: name, type, years, aggressor/defender, key statistics
- Event type breakdown
- Most referenced historical figures (top 15 by field appearances)
- Full chronological event timeline with resolved names

### JSON — list mode

```json
{
  "top_conflicts": [
    {
      "rank": 1,
      "id": "42",
      "name": "The Goblin War",
      "type": "war",
      "start_year": "34",
      "end_year": "41",
      "aggressor": "The Dark Pits",
      "defender": "The Mountainhomes",
      "deaths": 312,
      "battles": 18,
      "sites_involved": 7,
      "score": 1196
    }
  ],
  "conflict_type_summary": [{"type": "battle", "count": 12}],
  "total_combat_events": 487
}
```

### JSON — detail mode

```json
{
  "id": "42",
  "name": "The Goblin War",
  "type": "war",
  "start_year": "34",
  "end_year": "41",
  "aggressor": "The Dark Pits",
  "defender": "The Mountainhomes",
  "deaths": 312,
  "battles": 18,
  "sites_involved": ["7", "12", "..."],
  "event_types": [{"type": "hf died", "count": 312}],
  "notable_figures": [{"hfid": "...", "name": "...", "appearances": 0}],
  "events": [
    {
      "id": "...",
      "type": "...",
      "year": 0,
      "timestamp": "Year 34, 1 Granite",
      "details": {}
    }
  ]
}
```

`events[].details` keeps raw IDs for machine consumption.

## Scoring model

Conflicts are ranked by:

```
score = (deaths × 3) + (battles × 10) + (sites_involved × 5) + duration_years
```

The score is used only for ordering and is included in JSON output.

## Time formatting

Events carry `year` and `seconds72`. When `seconds72 >= 0` the script
converts it to a DF calendar date (12 months × 28 days, named *Granite*
through *Obsidian*). If conversion fails it falls back to `Year <year>`.

## Limitations

- Aggressor and defender entities are only resolvable when the
  collection element carries `aggressor_ent_id` / `defender_ent_id` (or
  `attacking_enid` / `defending_enid`). Many DF exports omit these.
- The fallback grouping uses `attacker_civ_id` / `defender_civ_id`
  event fields, which are also often absent; such events end up in an
  anonymous `(unknown, unknown)` bucket.
- Sub-collection references (`eventcol` children) are not expanded; only
  direct `event` children of each collection are processed.

## Troubleshooting

**File not found** — verify the path passed as the first argument.

**XML parse errors** — the script strips control characters before
parsing, but truncated or malformed files may still fail. Ensure the
legends export completed successfully.

**"Multiple matches"** — your name substring matched more than one
conflict. Use the printed ID list to re-run with an exact collection ID.
