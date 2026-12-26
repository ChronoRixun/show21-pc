"""Show 21: which disc player each imported card shows, worked out on the player's own PC.

The matching of reports/show21/dd-research/card-link/link_cards.py and decode_le46.py, so an import needs no table
derived from the official card data: the server computes the pairs from the player's own import and their own disc.
Taken from Show 22's card_link.py; the differences are the LE46 header, the order of the farm clubs and the year.
compute_links(cards, disc) returns {publisher card number: disc roster player ID} for cards matched to one player.
"""

import csv
import hashlib
import re
import struct
import unicodedata
from collections import Counter, defaultdict
from itertools import groupby
from pathlib import Path

ATTRIBUTES = (
    "ovr contact_left contact_right power_left power_right batting_clutch "
    "bunting_ability drag_bunting_ability plate_vision plate_discipline potential "
    "durability speed baserunning_ability baserunning_aggression arm_strength "
    "arm_accuracy fielding_ability reaction_time blocking"
).split()
PITCH_ATTRIBUTES = "stamina pitching_clutch hits_per_bf hr_per_bf k_per_bf bb_per_bf".split()
POSITIONS = "P C 1B 2B 3B SS LF CF RF DH".split()
PITCH_ROLES = ["SP", "RP", "CP"]
HANDS = ("R", "L", "S", None)


def number(data, at, size):
    return int.from_bytes(data[at:at + size], "little")


def string(raw):
    return raw.split(b"\0", 1)[0].decode("latin-1").strip()


def require(condition, message):
    if not condition:
        raise ValueError(message)


class Section:
    def __init__(self, data):
        self.data = data
        require(data[:4] == b"LE46" and data[8:14] == b"[DESC]", "invalid LE46 header")
        marker = 8 + number(data, 4, 4)
        require(data[marker:marker + 6] == b"[DATA]", "invalid LE46 data marker")
        self.first_table = marker + 6
        self.descriptors = {}
        at = 14
        while at < marker:
            name = string(data[at:at + 16])
            size, count = struct.unpack_from("<II", data, at + 16)
            require(size == 4 + 32 * count and at + 20 + size <= marker,
                    f"invalid descriptor {name} at {at:#x}")
            fields = {}
            offset = 0
            for field in range(at + 24, at + 24 + 32 * count, 32):
                label = string(data[field:field + 20])
                width, elements, total = struct.unpack_from("<HHH", data, field + 24)
                require(width * elements == total, f"invalid field width for {name}.{label}")
                fields[label] = (offset, width, elements)
                offset += total
            self.descriptors[name] = fields, offset
            at += 20 + size

    def width(self, name):
        return self.descriptors[name][1]

    def fields(self, name, row):
        return {field: row[at:at + width * count]
                for field, (at, width, count) in self.descriptors[name][0].items()}

    def table(self, name, at, stride=None, count=None):
        start, actual = table_header(self.data, name, at, count)
        width = stride if stride is not None else self.width(name)
        end = start + width * actual
        require(end <= len(self.data), f"{name} overruns LE46 section")
        return [self.data[i:i + width] for i in range(start, end, width)], end


def table_header(data, name, at, count=None):
    require(data[at:at + 16] == name.encode().ljust(16, b"\0"), f"missing {name} at {at:#x}")
    actual, = struct.unpack_from("<I", data, at + 16)
    require(count is None or actual == count, f"unexpected {name} row count at {at:#x}: {actual}")
    return at + 20, actual


def decode_players(section):
    main = "PLR_PROFS"
    nested = [("D_PLYR_CONTRACT", 1), ("D_PLYR_ANIMS", 1), ("D_PLYR_AUDIO", 1),
              ("D_PLYR_FLAGS", 1), ("D_QUIRKS", 1), ("D_STANCE_DATA", 1)]
    stride = section.width(main) + sum(20 + section.width(name) for name, _ in nested)
    profiles, end = section.table(main, section.first_table, stride, 3235)
    _, end = section.table("D_PLAYER_APP", end, count=len(profiles))
    ratings, end = section.table("PLR_ATT", end, count=len(profiles))
    pitches, end = section.table("PLR_PITCH_ATT", end, count=len(profiles))
    table_header(section.data, "D_COACH_PROF", end, 525)
    players = []
    for index, (row, rating, pitch) in enumerate(zip(profiles, ratings, pitches, strict=True)):
        offset = section.first_table + 20 + stride * index
        at = section.width(main)
        blocks = {}
        for name, count in nested:
            start, _ = table_header(row, name, at, count)
            at = start + section.width(name)
            blocks[name] = row[start:at]
        fields = section.fields(main, row)
        identity = number(fields["PLAYER_ID"], 0, 2)
        first, last = map(string, (fields["FIRST_NAME"], fields["LAST_NAME"]))
        info, flags, uniform, origin, signed = struct.unpack_from("<QQQII", row)
        position_code = (signed >> 15) & 63
        pitcher_kind = (signed >> 21) & 7
        position = POSITIONS[position_code]
        if position == "P" and pitcher_kind in range(len(PITCH_ROLES)):
            position = PITCH_ROLES[pitcher_kind]
        require(bool(identity) == bool(first and last) == (pitch[0] != 255),
                f"profile and pitch population disagree at {offset:#x}")
        ratings_bytes = section.fields("PLR_ATT", rating)["PLR_ATTRIBUTES"]
        attributes = dict(zip(ATTRIBUTES, ratings_bytes, strict=True))
        pitching = section.fields("PLR_PITCH_ATT", pitch)
        pitch_attrs = pitching["PITCHER_ATTS"]
        secondary = [name for i, name in enumerate(POSITIONS[1:9]) if uniform & (1 << (21 + i))]
        secondary += [name for i, name in enumerate(PITCH_ROLES) if uniform & (1 << (56 + i))]
        players.append(dict(
            row=index, offset=offset, player_id=identity, first=first, last=last,
            online_id=number(fields["ONLINE_ID"], 0, 4), team=signed & 511,
            position=position, secondary=secondary, bats=HANDS[(info >> 23) & 3],
            throws=HANDS[signed >> 30], height=(info >> 9) & 127, weight=(info & 255) + 100,
            age=(info >> 16) & 127, birthplace_code=(origin >> 14) & 127,
            jersey=uniform & 127, original_jersey=(uniform >> 7) & 127,
            actionshot_flag=bool(flags & (1 << 7)),
            legend=bool(number(blocks["D_PLYR_FLAGS"], 0, 4) & (1 << 18)),
            attributes=attributes, pitching=dict(zip(PITCH_ATTRIBUTES, pitch_attrs[:6], strict=True)),
            pitches=[dict(code=code, control=pitch_attrs[6 + i], velocity_rating=pitch_attrs[12 + i],
                          movement=pitch_attrs[18 + i])
                     for i, code in enumerate(pitching["PITCH_TYPES"]) if code != 255],
        ))
    return players


def decode_teams(section, players):
    profile = "D_TEAM_PROF"
    stride = section.width(profile) + 20 + 3 * section.width("D_TEAM_COLORS")
    rows, end = section.table(profile, section.first_table, stride, 135)
    _, end = section.table("D_TEAM_STATS", end, count=len(rows))
    helper_width = section.width("D_ROSTER_HLPR") + 20 + 5 * section.width("D_LINEUP")
    helpers, end = section.table("D_ROSTER_HLPR", end, helper_width, len(rows))
    table_header(section.data, "D_COACH_STAFF", end, len(rows))
    teams, primary = {}, set()
    for row, helper in zip(rows, helpers, strict=True):
        table_header(row, "D_TEAM_COLORS", section.width(profile), 3)
        table_header(helper, "D_LINEUP", section.width("D_ROSTER_HLPR"), 5)
        fields = section.fields(profile, row)
        team_id = number(fields["TEAM_INX"], 0, 4)
        teams[team_id] = dict(city=string(fields["CITY_NAME"]), name=string(fields["TEAM_NAME"]),
                              short=string(fields["SHORT_NAME"]))
        slots = section.fields("D_ROSTER_HLPR", helper)["PLAYER_NUMS"]
        for index, in struct.iter_unpack("<I", slots):
            require(index <= len(players), f"team {team_id} references out-of-range row {index}")
            if index and players[index - 1]["team"] == team_id:
                primary.add(index - 1)
    require(set(teams) == set(range(135)), "unexpected team-index set")
    require(primary == {p["row"] for p in players if p["team"] != 511},
            "team helpers do not cover every affiliated player row")
    teams[511] = dict(city="", name="Free Agents / unassigned", short="FA")

    # The first 90 blocks group MLB, AAA and AA together. The later 30 Single-A
    # blocks follow MLB order, after the three legend teams and unassigned rows.
    blocks = [key for key, _ in groupby(players, key=lambda p: p["team"])]
    single_a = blocks[94:124]
    require(blocks[90:94] == [32, 33, 34, 511] and set(single_a) == set(range(95, 125)),
            "unexpected Single-A block order")
    for club, single in enumerate(single_a):
        mlb, aaa, aa = blocks[club * 3:club * 3 + 3]
        require(mlb == club and 35 <= aaa < 65 and 65 <= aa < 95,
                f"unexpected MLB/AAA/AA block order at club {club}")
        for affiliate in (mlb, aaa, aa, single):
            teams[affiliate]["organization"] = teams[club]["short"]
    return teams


def decode(disc):
    directory = disc / "FRONTEND/STATS"
    binaries = tuple((directory / name).read_bytes() for name in ("PLAYERS.BIN", "ROSTERS.BIN", "STATS.BIN"))
    bundle = (directory / "ROSTER.DAT").read_bytes()
    require(struct.unpack_from("<3I", bundle) == tuple(map(len, binaries))
            and bundle[12:] == b"".join(binaries), "base roster bundle differs from standalone tables")
    player_section, team_section, stats_section = map(Section, binaries)
    players = decode_players(player_section)
    teams = decode_teams(team_section, players)
    _, pitch_stats = stats_section.table("PLR_STATS", stats_section.first_table, count=len(players))
    table_header(stats_section.data, "PLR_PITCH_STATS", pitch_stats, len(players))
    return players, teams


def normalized(value):
    folded = unicodedata.normalize("NFKD", value).upper()
    return re.sub(r"[^A-Z0-9]", "", folded)


def player_name(player):
    return f"{player['first']} {player['last']}"


def player_key(player):
    return player["online_id"] or -player["player_id"]


def normal_stem(player):
    return normalized(player["last"]) + "_" + normalized(player["first"])


def name_stems(name):
    words = name.split()
    if len(words) >= 3 and normalized(words[-1]) in ("JR", "SR", "II", "III", "IV"):
        words[-2:] = ["".join(words[-2:])]
    return {normalized("".join(words[i:])) + "_" + normalized("".join(words[:i]))
            for i in range(1, len(words))}


def asset_aliases(disc):
    path = disc / "PS4/CHARACTERS/ASSETNAMES.CSV"
    aliases = defaultdict(set)
    with path.open(encoding="latin-1", newline="") as stream:
        for row in csv.DictReader(line for line in stream if not line.startswith("#")):
            aliases[int(row["player_id"])].add(row["playername"].upper())
    return aliases


def team_code(code):
    return "WSH" if code == "WAS" else code


def birthplace_labels(cards, names):
    samples = defaultdict(Counter)
    for card in cards:
        pool = names.get(normalized(card["name"]), ())
        if card["series"] == "Live" and len(pool) == 1:
            player = pool[0]
            if (card["bat_hand"], card["throw_hand"]) == (player["bats"], player["throws"]):
                samples[player["birthplace_code"]][card["born"]] += 1
    labels = {}
    for code, counts in samples.items():
        top = counts.most_common(2)
        # Require replicated evidence for a scoring feature.
        if top[0][1] >= 2 and (len(top) == 1 or top[0][1] >= 3 * top[1][1]):
            labels[code] = top[0][0]
    return labels, samples


def evidence(card, player, teams, birthplace):
    code = team_code(card["team_short_name"])
    organization = teams[player["team"]].get("organization")
    team = bool(organization and code == organization)
    position = card["display_position"]
    exact_pos = position == player["position"]
    related_pos = (position in player["secondary"]
                   or (position in PITCH_ROLES and player["position"] in PITCH_ROLES))
    same_role_family = (position in PITCH_ROLES) == (player["position"] in PITCH_ROLES)
    height = re.fullmatch(r"(\d+)'(\d+)\"", card["height"])
    same_height = bool(height and abs(12 * int(height[1]) + int(height[2]) - player["height"]) <= 1)
    birth = birthplace.get(player["birthplace_code"])
    delta_age = abs(card["age"] - player["age"])
    return dict(team=team, exact_pos=exact_pos, related_pos=related_pos, delta_age=delta_age,
                same_role_family=same_role_family, same_height=same_height,
                birth=None if birth is None else birth == card["born"],
                bats=card["bat_hand"] == player["bats"], throws=card["throw_hand"] == player["throws"])


def context_score(facts, current):
    return (
        (5 if current else 2) * facts["team"]
        + (5 if facts["exact_pos"] else 2 if facts["related_pos"] else 0)
        + (5 if facts["throws"] else -8)
        + (2 if facts["bats"] else -1)
        + (4 if facts["birth"] is True else -5 if facts["birth"] is False else 0)
        + max(0, 4 - 2 * facts["delta_age"])
    )


def rating_distance(card, player):
    attrs = player["attributes"].copy()
    if card["display_position"] in PITCH_ROLES:
        # Hitter-oriented fields in the API are often zero for pitchers.
        attrs = {name: attrs[name] for name in ("ovr", "speed", "fielding_ability", "arm_strength")}
        attrs.update(player["pitching"])
    attrs["fielding_durability"] = player["attributes"]["durability"]
    return sum(abs(card[name] - value) for name, value in attrs.items() if name in card)


def historical_year(player, aliases):
    years = {int(match[0]) for alias in aliases.get(player["player_id"], ())
             if (match := re.search(r"(?:18|19|20)\d{2}$", alias))}
    require(len(years) < 2, f"conflicting alias years for {player['player_id']}")
    return next(iter(years), None)


def match_card(card, candidates, teams, birthplace, aliases, id_counts):
    if card["series"] == "Created Players":
        return None, (), "created_player", "none"
    if not candidates:
        return None, (), "no_disc_name", "none"
    current = card["series"] == "Live" or card["series_year"] == 2021
    groups = defaultdict(list)
    for player in candidates:
        groups[player_key(player)].append(player)

    facts = {p["row"]: evidence(card, p, teams, birthplace) for p in candidates}
    scores = {row: context_score(f, current) for row, f in facts.items()}
    def identity_score(group):
        return max(scores[p["row"]] + 4 * facts[p["row"]]["same_role_family"]
                   + 2 * facts[p["row"]]["same_height"] for p in group)

    ranked = sorted(groups.values(), key=identity_score, reverse=True)
    person = ranked[0]
    if len(ranked) > 1:
        best, second = map(identity_score, ranked[:2])
        if best < 12 or best - second < 3:
            return None, (), "ambiguous_person", "none"

    # A year attached to a different roster ID is native evidence for a vintage
    # profile. For current cards, favor the unversioned roster identity.
    years = {p["row"]: historical_year(p, aliases) for p in person}
    year_fit = [p for p in person if not current and years[p["row"]] == card["series_year"]]
    unversioned = [p for p in person if years[p["row"]] is None]
    choices = year_fit or (unversioned if current and unversioned else person)
    best_context = max(scores[p["row"]] for p in choices)
    tied = [p for p in choices if scores[p["row"]] == best_context]
    if len(tied) > 1:
        by_rating = sorted((rating_distance(card, p), p["row"], p) for p in tied)
        if by_rating[0][0] == by_rating[1][0]:
            return None, person, "ambiguous_profile", "none"
        selected = by_rating[0][2]
        method = "same_person_ratings"
    else:
        selected = tied[0]
        if year_fit:
            method = "disc_alias_year"
        elif len(person) > 1:
            method = "same_person_current" if current else "same_person_context"
        elif len(ranked) > 1:
            method = "same_name_context"
        else:
            method = "exact_name" if card["name"].strip() == player_name(selected) else "normalized_name"
    if id_counts[selected["player_id"]] != 1:
        return None, person, "duplicate_disc_id", "none"

    actual = facts[selected["row"]]
    if not actual["throws"] or (actual["birth"] is False and actual["delta_age"] > 3):
        return None, (), "conflicting_identity", "none"
    close = actual["delta_age"] <= 1 and (actual["exact_pos"] or actual["related_pos"] or actual["team"])
    corroborated = actual["throws"] and actual["bats"] and (actual["birth"] is True or close)
    confidence = "high" if corroborated and method not in ("same_person_context", "same_person_ratings") else "medium"
    return selected, person, method, confidence


def item_ids(cards):
    """The site's UUID is the MD5 of the publisher's decimal card number."""
    wanted = {card["uuid"] for card in cards}
    found = {}
    for number in range(1, 100001):
        digest = hashlib.md5(str(number).encode("ascii"), usedforsecurity=False).hexdigest()
        if digest in wanted:
            found[digest] = number
    require(len(found) == len(wanted), "a card UUID has no publisher number")
    return found


def compute_links(cards, disc):
    """{item_id: roster_player_id}: every card the matching ties to exactly one disc player (as link_cards.py)."""
    disc = Path(disc)
    players, teams = decode(disc)
    players = [p for p in players if p["player_id"]]
    aliases = asset_aliases(disc)
    names = defaultdict(list)
    id_counts = Counter(p["player_id"] for p in players)
    for player in players:
        names[normalized(player_name(player))].append(player)
    birthplace, _ = birthplace_labels(cards, names)
    numbers = item_ids(cards)
    links = {}
    for card in cards:
        selected, _, _, _ = match_card(card, names.get(normalized(card["name"]), ()), teams, birthplace, aliases,
                                       id_counts)
        if selected:
            links[numbers[card["uuid"]]] = int(selected["player_id"])
    return links


def write_links(path, links):
    """item_id,roster_player_id per line, in the order of the card numbers."""
    rows = "".join(f"{item},{player}\n" for item, player in sorted(links.items()))
    part = Path(path).with_suffix(".part")
    part.write_text("item_id,roster_player_id\n" + rows, encoding="ascii", newline="\n")
    part.replace(path)          # never half a file, even if the player closes the window now
