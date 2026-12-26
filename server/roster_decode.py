"""Decode MLB The Show 21 LE46 disc rosters for the local card catalogue."""
import argparse
import base64
import csv
from collections import Counter, defaultdict
import json
import os
import re
from pathlib import Path
import struct
from itertools import groupby
import tempfile
import unicodedata

ATTRIBUTES = ("overall contact_left contact_right power_left power_right batting_clutch "
              "bunting_ability drag_bunting_ability plate_vision plate_discipline potential "
              "durability speed stealing baserunning_aggression arm_strength arm_accuracy "
              "fielding_ability reaction_time blocking").split()
POSITIONS = "P C 1B 2B 3B SS LF CF RF DH".split()
HANDS = ["R", "L", "S"]
KINDS = ["SP", "RP", "CP"]
MODES = ["vs_R_DH", "vs_R", "vs_L_DH", "vs_L", "variant_5"]
STANCE = ("hand_offset_x hand_offset_y hand_offset_z hand_rot_z hand_waggle_rot_z "
          "back_elbow_offset_y front_elbow_offset_y hips_offset_x hips_offset_y "
          "hips_offset_z forward_foot_offset_x forward_foot_offset_z").split()
LOOK_SCALES = ("SKIN_U SKIN_V WEIGHT_ADJUST HEAD_SCALE NECK_SCALE SHOULDERS_SCALE "
               "SLEEVES_SCALE SPINE_SCALE COLLARBONE_SCALE HIPS_SCALE THIGHS_SCALE "
               "GLUTES_SCALE ARMS_SCALE BROW_COLOR_U BROW_COLOR_V FACIAL_H_COLOR_U "
               "FACIAL_H_COLOR_V HAIR_COLOR_U HAIR_COLOR_V COLOR_CONTRAST HAIR_ROUGHNESS").split()
# CUSA25016 PLAYERS.BIN:0x696. Kept as the reference for capture comparison.
# The server reads these fields from each roster's descriptor.
LOOK_BYTES = 239
LOOK_MAP = [("PACKED_U32", 0, 44), ("APPEAR_VALUES", 44, 134),
            ("CURR_SKIN_EFF", 178, 1), ("PIMPLES", 179, 1), ("ACCESSORY_COLORS", 180, 38)]
LOOK_MAP.extend((name, 218+i, 1) for i, name in enumerate(LOOK_SCALES))
# Named portions of the packed words. Each tuple is memory byte, bit, width.
BITS = {
    "team": (144, 0, 9), "position": (144, 15, 6), "pitcher_kind": (144, 21, 3),
    "throw_hand": (144, 30, 2), "weight_minus_100": (148, 0, 8),
    "height_inches": (148, 9, 7), "age": (148, 16, 7), "bat_hand": (148, 23, 2),
    "ethnicity": (148, 25, 3), "mlb_service_years": (148, 42, 6),
    "has_actionshot": (156, 7, 1), "anim_follow_through": (156, 13, 4),
    "years_pro": (156, 26, 6), "player_icon": (156, 37, 5),
    "jersey_number": (164, 0, 7), "original_jersey_number": (164, 7, 7),
    "birthplace": (172, 14, 7), "i_am_legend": (76, 18, 1),
    "runtime_98_low": (152, 0, 6), "runtime_9c_low": (156, 0, 6),
    "runtime_a0_low": (160, 0, 5), "contract_grade_bits": (72, 14, 2),
    "contract_term": (72, 0, 4),
}
SECONDARY = POSITIONS[1:9] + KINDS
for idx, name in enumerate(SECONDARY):
    BITS["secondary_" + name] = (164, 21+idx if idx < 8 else 56+idx-8, 1)
for idx, name in enumerate("walkup take_pitch_strike practice_swing stride take_pitch miss".split()):
    BITS["anim_" + name] = (164, 32+4*idx, 4)


def uint(data, offset, width):
    return int.from_bytes(data[offset:offset+width], "little")


def bits(data, spec):
    offset, bit, width = spec
    return (uint(data, offset, (bit+width+7)//8) >> bit) & ((1 << width)-1)


def string(raw):
    return raw.split(b"\0", 1)[0].decode("latin-1")


def table(data, offset, name, count=None):
    if data[offset:offset+16] != name.encode().ljust(16, b"\0"):
        raise ValueError(f"expected {name} at file offset {offset:#x}")
    actual, = struct.unpack_from("<I", data, offset+16)
    if count is not None and count != actual:
        raise ValueError(f"{name} has {actual} rows, expected {count}")
    return offset+20, actual


def section(data, name):
    return table(data, RosterSection(data).first_table, name)


class RosterSection:
    def __init__(self, data):
        if data[:4] != b"LE46" or data[8:14] != b"[DESC]":
            raise ValueError("expected an LE46 roster descriptor")
        marker = 8 + uint(data, 4, 4)
        if data[marker:marker+6] != b"[DATA]":
            raise ValueError("invalid LE46 descriptor length")
        self.first_table = marker+6
        self.fields = {}
        self.widths = {}
        at = 14
        while at < marker:
            name = string(data[at:at+16])
            size, count = struct.unpack_from("<II", data, at+16)
            end = at+20+size
            if size != 4+32*count or end > marker or name in self.fields:
                raise ValueError(f"invalid LE46 descriptor {name} at {at:#x}")
            fields = {}
            offset = 0
            for entry in range(at+24, end, 32):
                label = string(data[entry:entry+20])
                elem, count, total = struct.unpack_from("<HHH", data, entry+24)
                if not elem or not count or elem*count != total or label in fields:
                    raise ValueError(f"invalid LE46 field {name}.{label} at {entry:#x}")
                fields[label] = (offset, elem, count)
                offset += total
            self.fields[name], self.widths[name] = fields, offset
            at = end

    def row(self, name, raw):
        return {label: raw[offset:offset+elem*count]
                for label, (offset, elem, count) in self.fields[name].items()}


PROFILE_BLOCKS = ("D_PLYR_CONTRACT", "D_PLYR_ANIMS", "D_PLYR_AUDIO", "D_PLYR_FLAGS",
                  "D_QUIRKS", "D_STANCE_DATA")
# Descriptor fields and destination offsets in the server's normalized record.
# Packed field bit assignments are in BITS.
PROFILE_RECORD = (
    ("UNSIGNED_PACK", 148, 28), ("SIGNED_PACK", 144, 4),
    ("PLAYER_ID", 186, 2), ("FIRST_NAME_ID", 188, 2), ("FIRST_NAME", 112, 16),
    ("LAST_NAME", 128, 16), ("DATABASE_INDEX", 184, 2), ("ENERGY", 192, 1),
    ("CONFIDENCE", 193, 1), ("INJURY_DUR", 194, 1), ("DL_TIME", 195, 1),
    ("MLB_SD_SEASON", 196, 1), ("MLB_SERVICE_DAYS", 197, 1), ("WAIVER_CLAIMS", 176, 4),
    ("ONLINE_ID", 180, 4), ("INJ_DATE", 190, 2),
)


def records(data):
    desc = RosterSection(data)
    widths = desc.widths
    start, count = table(data, desc.first_table, "PLR_PROFS")
    stride = widths["PLR_PROFS"] + sum(20+widths[label] for label in PROFILE_BLOCKS)
    app, _ = table(data, start+count*stride, "D_PLAYER_APP", count)
    app_width = widths["D_PLAYER_APP"]
    att, _ = table(data, app+count*app_width, "PLR_ATT", count)
    att_width = widths["PLR_ATT"]
    pit, _ = table(data, att+count*att_width, "PLR_PITCH_ATT", count)
    pit_width = widths["PLR_PITCH_ATT"]
    table(data, pit+count*pit_width, "D_COACH_PROF")
    rows = []
    for i in range(count):
        offset = start + stride*i
        fields = desc.row("PLR_PROFS", data[offset:offset+widths["PLR_PROFS"]])
        name = (string(fields["FIRST_NAME"]) + " " + string(fields["LAST_NAME"])).strip()
        mem = bytearray(200)
        for label, target, size in PROFILE_RECORD:
            value = fields[label]
            if len(value) != size:
                raise ValueError(f"unexpected LE46 profile width for {label}")
            mem[target:target+size] = value
        nested = {}
        offset += widths["PLR_PROFS"]
        for label in PROFILE_BLOCKS:
            first, _ = table(data, offset, label, 1)
            offset = first + widths[label]
            nested[label] = data[first:offset]
        contract = desc.row("D_PLYR_CONTRACT", nested["D_PLYR_CONTRACT"])
        # Preserve stored values. Runtime initialization is outside the disc decoder.
        for target, size, value in (
                (0, 8, nested["D_PLYR_ANIMS"]), (8, 54, nested["D_PLYR_AUDIO"]),
                (64, 4, contract["TOTAL_SAL"]), (68, 4, contract["CURR_SALARY"]),
                (72, 2, contract["DATA"]), (74, 1, contract["DATA_BYTE"]),
                (76, 4, nested["D_PLYR_FLAGS"]), (80, 4, nested["D_QUIRKS"]),
                (84, 12, nested["D_STANCE_DATA"])):
            if len(value) != size:
                raise ValueError(f"unexpected LE46 field width for record byte {target:#x}")
            mem[target:target+size] = value
        v = desc.row("PLR_ATT", data[att+i*att_width:att+(i+1)*att_width])
        attrs = v["PLR_ATTRIBUTES"]
        rating = (v["BAT_PRC_FLY_GB"] + v["BAT_PRC_L_FIELD"] + v["BAT_PRC_R_FIELD"]
                  + v["MORALE"] + attrs + v["WAR_MOD_RANK"] + bytes(3) + v["HIT_ZONES"])
        p = desc.row("PLR_PITCH_ATT", data[pit+i*pit_width:pit+(i+1)*pit_width])
        pitcher = p["PITCH_TYPES"] + p["PITCHER_ATTS"] + p["DATA"]
        if len(attrs) != len(ATTRIBUTES) or len(rating) != 40 or len(pitcher) != 31:
            raise ValueError("unexpected LE46 rating or pitch fields")
        blocks = dict(record=bytes(mem), looks=data[app+i*app_width:app+(i+1)*app_width],
                      rating=rating, pitcher=pitcher)
        rows.append((name, blocks, attrs[10]))
    return rows


def members(data, rows):
    desc = RosterSection(data)
    widths = desc.widths
    start, count = table(data, desc.first_table, "D_TEAM_PROF")
    profile_width = widths["D_TEAM_PROF"]
    _, colors = table(data, start+profile_width, "D_TEAM_COLORS", 3)
    profile_stride = profile_width + 20 + colors*widths["D_TEAM_COLORS"]
    stats, _ = table(data, start+count*profile_stride, "D_TEAM_STATS", count)
    helpers, _ = table(data, stats+widths["D_TEAM_STATS"]*count, "D_ROSTER_HLPR", count)
    helper_width = widths["D_ROSTER_HLPR"]
    line_width = widths["D_LINEUP"]
    helper_stride = helper_width + 20 + len(MODES)*line_width
    table(data, helpers+helper_stride*count, "D_COACH_STAFF", count)
    teams, placements = {}, {}
    for i in range(count):
        profile = start + i*profile_stride
        table(data, profile+profile_width, "D_TEAM_COLORS", colors)
        fields = desc.row("D_TEAM_PROF", data[profile:profile+profile_width])
        tid = uint(fields["TEAM_INX"], 0, 4)
        teams[tid] = string(fields["TEAM_NAME"])
        helper = helpers + i*helper_stride
        fields = desc.row("D_ROSTER_HLPR", data[helper:helper+helper_width])
        slots = struct.iter_unpack("<I", fields["PLAYER_NUMS"])
        rotation = uint(fields["ROT_INDEX"], 0, 4)
        line, _ = table(data, helper+helper_width, "D_LINEUP", len(MODES))
        local = {}
        for slot, (number,) in enumerate(slots):
            if not number:
                continue
            if not 1 <= number <= len(rows):
                raise ValueError(f"invalid player number {number} for team {tid}")
            index = number-1
            if bits(rows[index][1]["record"], BITS["team"]) != tid:
                continue  # All-Star helper references a player whose primary team owns him.
            if index in placements:
                raise ValueError(f"repeated primary team assignment for disc row {index}")
            entry = dict(roster_slot=slot, rotation_position=slot+1 if slot < 5 else None,
                         rotation_index=rotation, lineups={})
            local[slot] = placements[index] = entry
        for index, mode in enumerate(MODES):
            lineup = desc.row("D_LINEUP", data[line+index*line_width:line+(index+1)*line_width])
            roster = lineup["ROSTER"]
            for order, position in enumerate(lineup["BATTING_ORDER"], 1):
                if position < len(POSITIONS) and roster[position] in local:
                    entry = local[roster[position]]
                    entry["lineups"][mode] = dict(batting_order=order, position=POSITIONS[position])
    return teams, placements


def farm_clubs(rows):
    """LE46 lists MLB/AAA/AA groups, legends and unassigned, then Single-A in MLB order."""
    assigned = (bits(blocks["record"], BITS["team"]) for name, blocks, _ in rows if name)
    blocks = [team for team, _ in groupby(assigned)]
    single_a = blocks[94:]
    if blocks[90:94] != [32, 33, 34, 511] or len(single_a) != 30 or set(single_a) != set(range(95, 125)):
        raise ValueError("unexpected legend and unassigned roster blocks")
    clubs = {}
    for club, affiliate in enumerate(single_a):
        mlb, aaa, aa = blocks[3*club:3*club+3]
        if not (mlb == club and 35 <= aaa < 65 <= aa < 95):
            raise ValueError(f"unexpected roster blocks for club {club}")
        clubs.update(dict.fromkeys((mlb, aaa, aa, affiliate), club))
    return clubs


def is_legend(blocks):
    return bool(uint(blocks["record"], 76, 4) & (1 << 18))      # D_PLYR_FLAGS


def make_cards(rows, teams, places, *, legends=False):
    """The players of the clubs, or the disc's legends: they are on no club."""
    clubs = {} if legends else farm_clubs(rows)
    cards = []
    for i, (name, blocks, raw_potential) in enumerate(rows):
        r, v, pit = (blocks[k] for k in ("record", "rating", "pitcher"))
        get = lambda key: bits(r, BITS[key])
        team, pid = get("team"), uint(r, 186, 2)
        if not name or not (is_legend(blocks) if legends else team < 30 or 35 <= team < 125):
            continue
        club = None if legends else clubs[team]
        pos, kind = get("position"), get("pitcher_kind")
        position = POSITIONS[pos] if pos < len(POSITIONS) else None
        if pos == 0 and kind < len(KINDS):
            position = KINDS[kind]
        attributes = dict(zip(ATTRIBUTES, v[4:24]))
        # This is an offline base roster card. Potential comes from the disc.
        attributes["potential"] = raw_potential
        pitches = [dict(slot=j+1, code=code, control=pit[12+j], velocity_rating=pit[18+j],
                        movement=pit[24+j]) for j, code in enumerate(pit[:6]) if code != 255]
        cards.append(dict(name=name, roster_player_id=pid, online_id=uint(r, 180, 4),
                          team_index=club, roster_team_index=team, roster_team=teams.get(team) if legends else teams[team],
                          level="MLB" if team < 30 else "AAA" if team < 65 else "AA" if team < 95 else "A",
                          position=position, position_code=pos, pitcher_kind=kind,
                          secondary_positions=[p for p in SECONDARY if get("secondary_"+p)],
                          bats=(HANDS+[None])[get("bat_hand")], throws=(HANDS+[None])[get("throw_hand")],
                          height_inches=get("height_inches"), weight_lb=get("weight_minus_100")+100,
                          age=get("age"), jersey_number=get("jersey_number"), overall=v[4],
                          attributes=attributes, pitches=pitches, pitcher_attributes=dict(zip(
                              ["stamina", "clutch", "hits_per_bf", "hr_per_bf", "k_per_bf", "bb_per_bf"],
                              pit[6:12])), **places[i]))
    return cards


def fullness(blocks):
    looks = blocks["looks"]
    return 1000*any(looks[:44]) + sum(v != 0 for v in looks[44:180] + looks[218:])


def select_names(rows):
    chosen = {}
    for name, blocks, _ in rows:
        if name and (name not in chosen or fullness(blocks) > fullness(chosen[name])):
            chosen[name] = blocks
    return chosen


def comparison_fields():
    fields = [(k, k, 0, n*8) for k, n in (("record", 200), ("looks", LOOK_BYTES),
                                           ("rating", 40), ("pitcher", 31))]
    def field(block, name, offset, size):
        fields.append((block+"."+name, block, 8*offset, 8*size))
    for name, (off, bit, size) in BITS.items():
        fields.append(("record."+name, "record", 8*off+bit, size))
    for name, off, n in [
            ("anim_batting_style",0,2), ("anim_home_run_celeb",2,2), ("anim_pitching_style",4,2),
            ("anim_homerun_left",6,1), ("anim_homerun_right",7,1), ("audio_data",8,16),
            ("pos_yell",24,6), ("neg_yell",30,6), ("pos_chant",36,6), ("neg_chant",42,6),
            ("walkup_handle",48,6), ("mound_handle",54,6), ("homerun_handle",60,2), ("padding_3e",62,2),
            ("total_salary",64,4), ("current_salary",68,4), ("contract_data",72,2),
            ("contract_data_byte",74,1), ("padding_4b",75,1), ("flags",76,4), ("quirks",80,4),
            ("looks_ptr",96,8), ("rating_ptr",104,8), ("first_name",112,16), ("last_name",128,16),
            ("signed_pack",144,4), ("unsigned_pack",148,28), ("waiver_claims",176,4),
            ("online_id",180,4), ("database_index",184,2), ("player_id",186,2),
            ("first_name_id",188,2), ("inj_date",190,2), ("energy",192,1), ("confidence",193,1), ("injury_dur",194,1),
            ("dl_time",195,1), ("mlb_sd_season",196,1), ("mlb_service_days",197,1),
            ("bytes_c6_c7",198,2)]:
        field("record", name, off, n)
    for i, name in enumerate(STANCE):
        field("record", "bs_"+name, 84+i, 1)
    for name, offset, n in LOOK_MAP:
        field("looks", name, offset, n)
    for i, name in enumerate(ATTRIBUTES):
        field("rating", name, 4+i, 1)
    for name, off, n in [("fly_gb",0,1), ("left",1,1), ("right",2,1), ("morale",3,1),
                         ("war_mod_rank",24,1), ("padding",25,3), ("hit_zones",28,12)]:
        field("rating", name, off, n)
    for base, name in [(0,"pitch_type"), (12,"control"), (18,"velocity_rating"), (24,"movement")]:
        for i in range(6):
            field("pitcher", f"{name}_{i+1}", base+i, 1)
    for i, name in enumerate("stamina clutch hits_per_bf hr_per_bf k_per_bf bb_per_bf".split()):
        field("pitcher", name, 6+i, 1)
    field("pitcher", "data", 30, 1)
    return fields


def compare(path, rows, chosen):
    with path.open(encoding="utf-8") as stream:
        capture = json.load(stream)
    by_id = {(name, uint(blocks["record"], 186, 2)): blocks for name, blocks, _ in rows if name}
    fields = comparison_fields()
    matches, emitted = Counter(), Counter()
    samples = defaultdict(list)
    paired = selected = complete = exact_output = neutral_records = neutral_sets = 0
    collisions = []
    worst = []
    for name, values in capture.items():
        actual = {k: base64.b64decode(v, validate=True) if v is not None else None for k, v in values.items()}
        pid = uint(actual["record"], 186, 2)
        blocks = by_id.get((name, pid))
        if blocks is None:
            continue
        paired += 1
        picked = chosen[name] is blocks
        if not picked:
            collisions.append((name, pid, uint(chosen[name]["record"], 186, 2)))
        selected += picked
        complete += blocks == actual
        exact_output += picked and blocks == actual
        r, expected = blocks["record"], actual["record"]
        neutral = r[:96] == expected[:96] and r[112:] == expected[112:]
        neutral_records += neutral
        neutral_sets += neutral and all(blocks[k] == actual[k] for k in ("looks", "rating", "pitcher"))
        changes = {k: sum(a != b for a,b in zip(val, actual[k])) if actual[k] is not None
                   and len(actual[k]) == len(val) else len(val) for k, val in blocks.items()}
        worst.append((sum(changes.values()), name, pid, changes))
        for label, key, bit, width in fields:
            start = bit//8
            size = (bit%8+width+7)//8
            v = actual[key]
            spec = (start, bit%8, width)
            if v is not None and len(v) >= start+size and bits(v, spec) == bits(blocks[key], spec):
                matches[label] += 1
                emitted[label] += picked
            elif len(samples[label]) < 2 and width <= 32 and v is not None:
                samples[label].append(f"{name} {bits(blocks[key], spec)} vs {bits(v, spec)}")
    print(f"VERIFIED captured={len(capture)} matched_name_and_id={paired} "
          f"selected_in_output={selected} all_four_exact={complete} emitted_all_four_exact={exact_output}")
    print(f"VERIFIED ignoring only record[96:112], record_exact={neutral_records}/{paired} "
          f"all_four_exact={neutral_sets}/{paired}")
    for name, expected_id, emitted_id in collisions:
        print(f"Name collision: {name} captured ID {expected_id}, emitted ID {emitted_id}")
    print("field  exact disc identities / matched  |  exact emitted identities / captured")
    for label, *_ in fields:
        print(f"{label:36s} {matches[label]}/{paired}  {emitted[label]}/{len(capture)}  "
              + ", ".join(samples[label]))
    print("Worst matched players by differing bytes, including both pointer slots")
    for count, name, pid, changes in sorted(worst, reverse=True)[:8]:
        print(f"  {name} (ID {pid}) {count} {changes}")


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8") as stream:
            temp = Path(stream.name)
            json.dump(data, stream, ensure_ascii=True, separators=(",", ":"))
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def source_tables(stats, source, need_teams):
    if source == "base":
        players = (stats/"PLAYERS.BIN").read_bytes()
        teams = (stats/"ROSTERS.BIN").read_bytes() if need_teams else None
        return players, teams
    bundle = (stats/"ROSTER_LIVE.DAT").read_bytes()
    players, teams, statistics = struct.unpack_from("<3I", bundle)
    if 12+players+teams+statistics != len(bundle):
        raise ValueError("invalid ROSTER_LIVE.DAT section lengths")
    return bundle[12:12+players], bundle[12+players:12+players+teams] if need_teams else None


def main(root):
    protected_capture = root / "probes/olserver/roster-records.json"
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("game_folder", type=Path, nargs="?", default=root/"Extracted/CUSA25016")
    cli.add_argument("output", type=Path, nargs="?", default=root/"probes/roster-study/roster-records.decoded.json")
    cli.add_argument("--cards", type=Path)
    cli.add_argument("--compare", type=Path)
    cli.add_argument("--source", choices=["base", "live"], default="base",
                     help="base uses PLAYERS.BIN; live reads the embedded ROSTER_LIVE.DAT tables")
    args = cli.parse_args()
    folder = args.game_folder.resolve()
    outputs = [p.resolve() for p in (args.output, args.cards) if p]
    protected = {protected_capture.resolve()}
    if args.compare:
        protected.add(args.compare.resolve())
    if len(set(outputs)) != len(outputs) or any(
            p in protected or p.is_relative_to(folder) or p.is_relative_to((root/"Extracted").resolve())
            or p.is_relative_to((root/"Prepared").resolve()) for p in outputs):
        cli.error("choose distinct output paths outside game inputs and the reference capture")
    stats = folder / "FRONTEND/STATS"
    players_data, team_data = source_tables(stats, args.source, args.cards is not None)
    rows = records(players_data)
    chosen = select_names(rows)
    cards = None
    if args.cards:
        teams, places = members(team_data, rows)
        cards = make_cards(rows, teams, places)
    if args.compare:
        compare(args.compare, rows, chosen)
    write_json(args.output, {name: {k: base64.b64encode(v).decode("ascii") for k,v in blocks.items()}
                             for name, blocks in chosen.items()})
    print(f"VERIFIED {sum(bool(row[0]) for row in rows)} named disc rows, {len(chosen)} name keys")
    if cards is not None:
        write_json(args.cards, cards)
        print(f"VERIFIED {len(cards)} affiliated cards, levels {dict(Counter(c['level'] for c in cards))}")


# Names for native codes already established by the roster comparison. No
# speed conversion is needed when the card carries native velocity ratings.
PITCH_NAMES = {
    0: "4-Seam Fastball", 1: "Sinker", 2: "Curveball", 3: "Slider",
    4: "Slurve", 5: "Splitter", 6: "Changeup", 7: "Knuckle",
    8: "2-Seam Fastball", 9: "Cutter", 10: "Circle Change",
    13: "Knuckle-curve", 14: "Screwball", 15: "12-6 Curve",
    16: "Sweeping Curve", 18: "Vulcan Change",
}


def appearance_fields(data=None):
    fields = (RosterSection(data).fields["D_PLAYER_APP"] if data is not None else
              {name: (offset, 4, size//4) if name == "PACKED_U32" else (offset, 1, size)
               for name, offset, size in LOOK_MAP})
    return [dict(name=name, offset=offset, bytes=elem*count, elem=elem, count=count,
                 type=5 if name in ("APPEAR_VALUES", "CURR_SKIN_EFF", "PIMPLES") else 6)
            for name, (offset, elem, count) in fields.items()]


def rarity(overall):
    if overall >= 85:
        return "Diamond"
    if overall >= 80:
        return "Gold"
    if overall >= 75:
        return "Silver"
    if overall >= 65:
        return "Bronze"
    return "Common"


def encode_blocks(blocks):
    return {k: base64.b64encode(v).decode("ascii") for k, v in blocks.items()}


def server_card(stock, blocks, key, team, team_short_name):
    """One card of the private server datasets from a player of the disc."""
    pid = stock["roster_player_id"]
    position = stock["position"]
    is_hitter = position not in KINDS
    pitches = stock["pitches"] if not is_hitter else []
    attrs = stock["attributes"].copy()
    attrs["potential"] = blocks["rating"][14]
    attrs.update(stock["pitcher_attributes"])
    attrs["pitching_clutch"] = attrs.pop("clutch")
    attrs["hitting_durability"] = attrs["fielding_durability"] = attrs["durability"]
    attrs["baserunning_ability"] = attrs["stealing"]
    for target, field in (("pitch_velocity", "velocity_rating"), ("pitch_control", "control"),
                          ("pitch_movement", "movement")):
        attrs[target] = round(sum(p[field] for p in pitches) / len(pitches)) if pitches else 0
    ovr = stock["overall"]
    inches = stock["height_inches"]
    return dict(attrs, item_id=1000000+pid, roster_player_id=pid,
                uuid=f"disc-player-{pid}", roster_record_key=key, name=stock["name"],
                online_id=stock["online_id"],
                picture_stem=picture_stem(string(blocks["record"][112:128]),
                                          string(blocks["record"][128:144])),
                team_id=team, team_short_name=team_short_name, quantity=1,
                series="Live", ovr=ovr, rarity=rarity(ovr), display_position=position,
                age=stock["age"], jersey_number=stock["jersey_number"],
                height=f"{inches//12}' {inches%12}", weight=stock["weight_lb"],
                display_secondary_positions=",".join(stock["secondary_positions"]),
                bat_hand=stock["bats"] or "R", throw_hand=stock["throws"] or "R",
                is_hitter=is_hitter, disc_pitch=list(blocks["pitcher"][:30]))


# Card numbers of the disc's legends. The site's own numbers end at 100,000, the cards of the club players run from
# 1,000,000 to 1,065,535. The number follows the player, so a longer list of bosses never moves it.
LEGEND_ITEM_BASE = 1100000


def legend_club(handles, alias):
    """The club most of a legend's pictures are from: <programme>_<CLUB>_[n_]<ALIAS>. The disc gives them none."""
    person = re.sub(r"[0-9]{4}$", "", alias)        # RUTH_BABE1915 is Babe Ruth, too
    pattern = re.compile(r"[A-Z0-9]{1,3}_([A-Z]{2,3})_(?:[0-9]+_)?" + re.escape(person) + r"(?:[0-9]{4})?")
    clubs = Counter(hit[1] for handle in handles if (hit := pattern.fullmatch(handle)) and hit[1] != "FA")
    return min(clubs, key=lambda club: (-clubs[club], club)) if clubs else "FA"


def disc_legends(stats, base, team_short_names):
    """Cards of the disc's legends and their roster records. Only the ladder's boss packs hand them out."""
    root = Path(base)
    players, _ = source_tables(stats, "base", False)
    rows = records(players)
    by_id = {uint(blocks["record"], 186, 2): blocks for name, blocks, _ in rows if name}
    id_counts = Counter(uint(blocks["record"], 186, 2) for name, blocks, _ in rows if name)
    aliases = {pid: alias for pid, _, _, alias in edition_picture_names(root, ("base",))}
    handles = {path.stem.upper() for path in (root / "PS4/UI/ART/ACTIONSHOTS").glob("*.TEX") if path.is_file()}
    cards, encoded = [], {}
    for stock in make_cards(rows, {}, defaultdict(dict), legends=True):
        pid = stock["roster_player_id"]
        if not pid or id_counts[pid] != 1 or stock["position"] not in POSITIONS[1:] + KINDS:
            continue
        key = f"disc-legend-{pid}"
        club = legend_club(handles, aliases.get(pid, ""))
        known = club in team_short_names
        card = server_card(stock, by_id[pid], key, team_short_names.index(club) if known else -1, club if known else "FA")
        cards.append(dict(card, item_id=LEGEND_ITEM_BASE + pid, uuid=key, series="Legends", series_year=2021,
                          disc_legend=True))
        encoded[key] = encode_blocks(by_id[pid])
    return cards, encoded


def server_roster(stats, team_short_names):
    """Return the private server datasets from the selected loose LE46 tables."""
    players, teams_data = source_tables(stats, "base", True)
    rows = records(players)
    teams, places = members(teams_data, rows)
    by_id = {uint(blocks["record"], 186, 2): (name, blocks) for name, blocks, _ in rows if name}
    id_counts = Counter(uint(blocks["record"], 186, 2) for name, blocks, _ in rows if name)
    by_name = select_names(rows)
    encoded = {name: encode_blocks(blocks) for name, blocks in by_name.items()}
    cards = []
    codes = set()
    for stock in make_cards(rows, teams, places):
        pid = stock["roster_player_id"]
        # A card ID and the client's roster field both identify a single player.
        if not pid or id_counts[pid] != 1 or stock["position"] not in POSITIONS[1:] + KINDS:
            continue
        _, blocks = by_id[pid]
        # Preserve the name dictionary for existing consumers, with an ID key
        # for the less-full record when different players share a name.
        key = stock["name"]
        if uint(by_name[key]["record"], 186, 2) != pid:
            key = f"disc-player-{pid}"
            encoded[key] = encode_blocks(blocks)
        if stock["position"] in KINDS:
            codes.update(p["code"] for p in stock["pitches"])
        team = stock["team_index"]
        cards.append(server_card(stock, blocks, key, team, team_short_names[team]))
    if len({c["item_id"] for c in cards}) != len(cards):
        raise ValueError("disc card IDs are not unique")
    return {
        "disc-cards.json": cards,
        "roster-records.json": encoded,
        "appearance-fields.json": appearance_fields(players),
        "pitch-table.json": {"types": {PITCH_NAMES.get(c, f"Pitch code {c}"): c for c in sorted(codes)},
                             "velocity": {}},
    }



def picture_stem(first, last):
    def part(value):
        ascii_name = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
        return re.sub(r"[^A-Z0-9]", "", ascii_name.upper())
    return part(last) + "_" + part(first)


def edition_picture_names(root, sources=("base", "live")):
    """Asset aliases and full roster identities for one installed edition."""
    try:
        with (root / "PS4/CHARACTERS/ASSETNAMES.CSV").open(encoding="utf-8-sig", newline="") as file:
            aliases = {int(row["player_id"]): row["playername"].strip().upper()
                       for row in csv.DictReader(line for line in file if line.strip() and not line.startswith("#"))}
    except FileNotFoundError:
        aliases = {}
    found = set()
    for source in sources:
        try:
            raw, _ = source_tables(root / "FRONTEND/STATS", source, False)
        except FileNotFoundError:
            continue
        for _, blocks, _ in records(raw):
            record = blocks["record"]
            player_id = uint(record, 186, 2)
            online_id = uint(record, 180, 4)
            first = string(record[112:128])
            last = string(record[128:144])
            if player_id and first and last:
                stem = picture_stem(first, last)
                found.add((player_id, online_id, stem, aliases.get(player_id) or stem))
    return found


def disc_actionshots(cards, base):
    """Imported card art by item ID, using the card-link name and series rules."""
    root = Path(base)
    series_prefix = {"2nd Half": "2H", "All-Star": "AS", "Breakout": "B",
                     "Postseason": "P", "Rookie": "RC", "Veteran": "V"}
    pattern = re.compile(r"^(2H|AS|B|P|RC|V)_([A-Z]{2,3})_(?:\d+_)?(.+)$")
    shots = {path.stem.upper() for path in (root / "PS4/UI/ART/ACTIONSHOTS").glob("*.TEX")
             if path.is_file()}
    variants = {}
    for handle in sorted(shots):
        if hit := pattern.fullmatch(handle):
            variants.setdefault(hit.groups(), handle)

    owners, bare_owners, names = defaultdict(set), defaultdict(set), {}
    for pid, online, stem, alias in edition_picture_names(root, ("base",)):
        identity = online or -pid
        owners[stem].add(identity)
        owners[alias].add(identity)
        if stem == alias:
            bare_owners[stem].add(identity)
        names[pid] = (identity, alias)

    result = {}
    for card in cards:
        kind, handle = "generic", "ACTIONGENERIC"
        identity, stem = names.get(card["roster_player_id"], (None, ""))
        # The client replaces the handle's player suffix for IDs in ASSETNAMES.CSV.
        if (bare_owners[stem] or owners[stem]) == {identity}:
            prefix = series_prefix.get(card["series"])
            team = card["team_short_name"]  # Canonicalized by the catalogue import.
            if variant := variants.get((prefix, team, stem)):
                kind, handle = "series", variant
            elif stem in shots:
                kind, handle = "base", stem
        result[card["item_id"]] = kind, handle
    return result


def edition_pictures(root):
    def textures(paths):
        result = {}
        for path in sorted(paths):
            if path.is_file():
                result.setdefault(path.stem.upper(), (path.relative_to(root).as_posix(), 0))
        return result

    art = root / "PS4/UI/ART"
    live = {}
    for file in (root / "CROSS/LIVE").glob("*.WEBP"):
        hit = re.fullmatch(r"AS_(.+)_([0-9]+)", file.stem.upper())
        if not hit or not file.is_file():
            continue
        handle, value = hit[1], int(hit[2])
        path = file.relative_to(root).as_posix()
        if (value, path) > (live.get(handle, ("", 0))[1], live.get(handle, ("", 0))[0]):
            live[handle] = (path, value)
    return {
        "action": textures((art / "ACTIONSHOTS").glob("*.TEX")),
        "webp": live,
        "mug": textures((art / "MUGS").glob("*/*.TEX")),
    }


def disc_art_index(cards, base, update=None):
    """Select one unambiguous plain source per player. Only paths and IDs are cached."""
    editions = [(name, Path(root)) for name, root in (("base", base), ("update", update)) if root]
    rows = {name: edition_picture_names(root) for name, root in editions}
    pictures = {name: edition_pictures(root) for name, root in editions}
    known_ids = defaultdict(set)
    for players in rows.values():
        for pid, online, stem, _ in players:
            if online:
                known_ids[pid, stem].add(online)

    def person(pid, online, stem):
        others = known_ids.get((pid, stem), ())
        online = online or (next(iter(others)) if len(others) == 1 else 0)
        return ("online", online) if online else ("roster", pid, stem)

    stems = {}
    alias_owners = {}
    roster_owners = {}
    all_stems = defaultdict(set)
    for name, players in rows.items():
        stems[name] = defaultdict(set)
        alias_owners[name] = defaultdict(set)
        roster_owners[name] = defaultdict(set)
        for pid, online, stem, alias in players:
            key = person(pid, online, stem)
            stems[name][key].add((stem, alias))
            all_stems[key].add((stem, alias))
            alias_owners[name][alias].add(key)
            roster_owners[name][stem].add(key)

    def owned_by(owners, edition, handle, key):
        local = owners[edition].get(handle)
        if local:
            return local == {key}
        return set().union(*(owners[name].get(handle, ()) for name, _ in editions)) == {key}

    result = {}
    for card in cards:
        pid = card["roster_player_id"]
        key = person(pid, card["online_id"], card["picture_stem"])
        selected = None
        for kind in ("action", "webp", "mug"):
            for edition, _ in editions:
                # A loose TEX uses its edition's effective asset name. A
                # plain WebP may use an older spelling, and a player absent
                # from the edition can still have a unique loose file.
                variants = stems[edition].get(key) if kind != "webp" else all_stems[key]
                variants = variants or all_stems[key]
                handles = {alias for _, alias in variants if owned_by(alias_owners, edition, alias, key)}
                if kind == "webp":
                    handles.update(stem for stem, _ in variants if owned_by(roster_owners, edition, stem, key))
                bank = pictures[edition][kind]
                matches = [(bank[h][1], h, bank[h][0]) for h in handles if h in bank]
                if matches:
                    art_id, handle, path = max(matches)
                    selected = dict(edition=edition, kind=kind, handle=handle, path=path, art_id=art_id)
                    break
            if selected:
                result[str(pid)] = selected
                break
    return result
