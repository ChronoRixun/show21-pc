"""Import the public player catalogue and join it to the disc roster by card number."""

import csv
import datetime
import hashlib
import io
import json
import os
import re
import sys
import time
from collections import Counter
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


SITE = 'https://mlb21.theshow.com'
IMAGE_HOSTS = {urlsplit(SITE).hostname, 'theshownationsite-production-active-storage.s3.amazonaws.com'}
DATE = re.compile(r'\d{4}-\d{2}-\d{2}\Z')
UUID = re.compile(r'[a-f0-9]{32}\Z')
ASSET = re.compile(r'AS_([A-Z0-9_]+)_([0-9]+)\.WEBP\Z', re.I | re.ASCII)


def is_live(card):
    return card.get('series') in ('Live', 'Live Series')


def card_ids(cards):
    remaining = {c['uuid'] for c in cards}
    found = {}
    # Covers the observed publisher IDs (26,042–49,270) with headroom.
    # Hash decimal IDs once and retain only hashes requested by the catalogue.
    for item_id in range(1, 100001):
        if not remaining:
            break
        digest = hashlib.md5(str(item_id).encode('ascii'), usedforsecurity=False).hexdigest()
        if digest in remaining:
            found[digest] = item_id
            remaining.remove(digest)
    return found


def disc_pictures(base, update):
    pictures = {}
    for root in (update, base):
        if root:
            for path in sorted((Path(root) / 'CROSS/LIVE').glob('*')):
                match = ASSET.fullmatch(path.name)
                if match and path.is_file():
                    pictures.setdefault(int(match[2]), (match[1].upper(), path))
    return pictures


TEAM_ALIASES = {'WAS': 'WSH', 'CHW': 'CWS', 'ANA': 'LAA', 'FLA': 'MIA', 'TBD': 'TB'}


def team_key(team):
    return TEAM_ALIASES.get(team, team) if isinstance(team, str) else None


def read_links(path):
    """Disc player by publisher card number. A card without a row has no player on the disc."""
    with open(path, encoding='ascii', newline='') as file:
        rows = [(int(row['item_id']), int(row['roster_player_id'])) for row in csv.DictReader(file)]
    links = dict(rows)
    if len(links) != len(rows):
        raise ValueError(f'{path} lists a card twice')
    return links


def linked_cards(site, links, decoder, stats, teams, live, positions, rarities):
    """Official cards with a disc player: every special edition, plus the Live card of a player
    the disc leaves without a club (its own Live pool has only players on a club)."""
    raw, _ = decoder.source_tables(Path(stats), 'base', False)
    rows = [(decoder.uint(blocks['record'], 186, 2), blocks)
            for name, blocks, _ in decoder.records(raw) if name]
    counts = Counter(pid for pid, _ in rows)
    players = {pid: blocks for pid, blocks in rows if counts[pid] == 1}
    ids = card_ids(site)
    on_club = {card['roster_player_id'] for card in live}
    used = {card['item_id'] for card in live}
    matched = []
    records = {}
    dropped = Counter()
    for card in site:
        item_id = ids.get(card['uuid'])
        pid = links.get(item_id)
        team = team_key(card.get('team_short_name'))
        name = card.get('name')
        if not item_id or item_id in used:
            dropped['item ID'] += 1
        elif pid is None:
            dropped['no disc player'] += 1
        elif pid not in players:
            raise ValueError(f'card {item_id} has no unique roster player {pid}')
        elif is_live(card) and pid in on_club:
            dropped['Live card already from the disc'] += 1
        elif (not isinstance(name, str) or not name.strip() or not card.get('series')
                or card.get('display_position') not in positions or card.get('rarity') not in rarities
                or type(card.get('ovr')) is not int):
            dropped['card fields'] += 1
        elif team not in teams and team != 'FA':
            dropped['team'] += 1
        else:
            used.add(item_id)
            if pid not in records:
                records[pid] = decoder.encode_blocks(players[pid])
            matched.append(dict(card, item_id=item_id, roster_player_id=pid,
                                team_id=teams.index(team) if team in teams else -1,
                                team_short_name=team, quantity=1, imported_special=True))
    return matched, records, dropped


def read_json(path):
    with path.open(encoding='utf-8') as file:
        return json.load(file)


def atomic_write(path, data):
    part = path.with_suffix(path.suffix + '.part')
    part.write_bytes(data)
    part.replace(path)


def write_json(path, value):
    atomic_write(path, json.dumps(value, ensure_ascii=False).encode('utf-8'))


def validate_cards(cards):
    if (not isinstance(cards, list) or
            any(not isinstance(c, dict) or not isinstance(c.get('uuid'), str)
                or not UUID.fullmatch(c['uuid']) for c in cards)):
        raise ValueError('invalid player catalogue items')
    return cards


def complete_catalogue(root):
    root = Path(root)
    if root.is_dir():
        for folder in sorted(root.iterdir(), reverse=True):
            if not DATE.fullmatch(folder.name):
                continue
            try:
                manifest = read_json(folder / 'manifest.json')
                if manifest.get('complete') is not True or manifest.get('date') != folder.name:
                    continue
                cards = validate_cards(read_json(folder / 'items-mlb_card.json'))
                if len(cards) == manifest.get('cards') and len({c['uuid'] for c in cards}) == len(cards):
                    return folder, cards
            except (OSError, ValueError, AttributeError):
                continue
    return None


def allowed_image_url(url):
    parts = urlsplit(url)
    return (parts.scheme == 'https' and parts.netloc in IMAGE_HOSTS and
            (parts.netloc != urlsplit(SITE).netloc or parts.path.startswith('/rails/active_storage/')))


class ImageRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed_image_url(newurl):
            raise ValueError('unexpected picture redirect')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class PicturesIncomplete(Exception):
    """The cards are complete and usable; some pictures could not be fetched this time."""
    def __init__(self, missing, error):
        super().__init__(f'{missing} pictures still missing ({error})')
        self.missing = missing


class NetworkError(Exception):
    pass


# Pace: never faster than one request per 0.75 s; after the first PICTURE_SLOWDOWN_AFTER pictures
# one per 1.5 s, kinder to the site on long picture runs. A dropped connection while fetching pictures waits these
# growing pauses before each new try, then the import stops politely and keeps the cards.
PICTURE_SLOWDOWN_AFTER = 200
PICTURE_RETRY_PAUSES = (10, 30, 90)


class Fetch:
    def __init__(self):
        self.api = build_opener(NoRedirect())
        self.images = build_opener(ImageRedirect())
        self.last = None
        self.pictures = 0

    def __call__(self, url, *, picture=False):
        # CARD_IMPORT_ONCE=1 (12-24, the one supervised import): the first refusal or failure stops the import, no
        # second try. Players' imports keep the polite retries (Retry-After honoured).
        attempts = 1 if os.environ.get('CARD_IMPORT_ONCE') == '1' else 4
        gap = 1.5 if picture and self.pictures >= PICTURE_SLOWDOWN_AFTER else 0.75
        if picture:
            self.pictures += 1
        for attempt in range(attempts):
            if self.last is not None:
                time.sleep(max(0, gap - (time.monotonic() - self.last)))
            self.last = time.monotonic()
            try:
                req = Request(url, headers={'User-Agent': 'CatalogueImporter/1.0'})
                with (self.images if picture else self.api).open(req, timeout=25) as reply:
                    data = reply.read(2 * 1024 * 1024 + 1)
                if len(data) > 2 * 1024 * 1024:
                    raise ValueError('response exceeds size limit')
                return data
            except HTTPError as error:
                if picture and error.code in (404, 410):
                    return b''
                retry = error.code == 429 or error.code >= 500
                delay = 2 ** (attempt + 1)
                if error.code == 429:
                    value = error.headers.get('Retry-After', '')
                    if value.isdecimal():
                        delay = max(delay, int(value))
                    elif value:
                        from email.utils import parsedate_to_datetime
                        try:
                            delay = max(delay, parsedate_to_datetime(value).timestamp() - time.time())
                        except (ValueError, TypeError, OverflowError):
                            pass
                    delay = max(delay, 5)
                if not retry or attempt == attempts - 1:
                    raise NetworkError(f'HTTP {error.code}') from None
            except (URLError, TimeoutError, ConnectionError, HTTPException) as error:
                if attempt == attempts - 1:
                    raise NetworkError(str(error)) from None
                # A dropped connection (e.g. WinError 10054 after ~800 pictures, 12-24) is retryable after a pause.
                delay = PICTURE_RETRY_PAUSES[attempt] if picture else 2 ** (attempt + 1)
            time.sleep(delay)


def validate_page(page, number, total=None):
    if not isinstance(page, dict):
        raise ValueError(f'invalid catalogue page {number}')
    pages = page.get('total_pages')
    if (type(pages) is not int or not number <= pages <= 1000 or
            (total is not None and pages != total) or
            ('page' in page and page['page'] != number)):
        raise ValueError(f'invalid pagination on page {number}')
    cards = validate_cards(page.get('items'))
    if not cards:
        raise ValueError(f'empty catalogue page {number}')
    return pages, cards


def webp_size(data):
    chunk = data[12:16]
    if chunk == b'VP8 ' and len(data) >= 30 and data[23:26] == b'\x9d\x01\x2a':
        return tuple(int.from_bytes(data[i:i+2], 'little') & 0x3fff for i in (26, 28))
    if chunk == b'VP8L' and len(data) >= 25 and data[20] == 0x2f:
        dimensions = int.from_bytes(data[21:25], 'little')
        return (dimensions & 0x3fff) + 1, ((dimensions >> 14) & 0x3fff) + 1
    if chunk == b'VP8X' and len(data) >= 38 and not data[20] & 2:
        return tuple(int.from_bytes(data[i:i+3], 'little') + 1 for i in (24, 27))
    return 0, 0


def picture_suffix(data):
    if (len(data) >= 20 and data[:4] == b'RIFF' and data[8:12] == b'WEBP'
            and int.from_bytes(data[4:8], 'little') + 8 == len(data)):
        width, height = webp_size(data)
        if 0 < width <= 1024 and 0 < height <= 1024 and width * height <= 1024 * 512:
            return '.webp'
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return '.png'
    if data.startswith(b'\xff\xd8\xff'):
        return '.jpg'
    return None


def convert_cached_pictures(art):
    """Keep the original and fit PNG/JPEG artwork onto the usual 512px card canvas."""
    if not art.is_dir():
        return 0
    try:
        from PIL import Image, ImageOps
    except (ImportError, OSError):
        return 0
    try:
        sources = sorted(art.iterdir())
    except OSError:
        return 0
    converted = 0
    for source in sources:
        if source.suffix.lower() not in ('.png', '.jpg', '.jpeg') or not UUID.fullmatch(source.stem):
            continue
        target = source.with_suffix('.webp')
        if target.is_file():
            continue
        try:
            with Image.open(source, formats=('PNG', 'JPEG')) as picture:
                if picture.width * picture.height > 4096 * 4096:
                    continue
                rgba = ImageOps.exif_transpose(picture).convert('RGBA')
            canvas = ImageOps.pad(rgba, (512, 512), Image.Resampling.LANCZOS, color=(0, 0, 0, 0))
            for quality in (90, 75, 60, 45, 30):
                buffer = io.BytesIO()
                canvas.save(buffer, format='WEBP', quality=quality)
                # Allow room for the headers and member name in the stored texture ZIP.
                if buffer.tell() <= 512 * 1024 - 256:
                    atomic_write(target, buffer.getvalue())
                    converted += 1
                    break
        except (OSError, ValueError, Image.DecompressionBombError):
            continue
    return converted


PICTURE_EXTENSIONS = ('.webp', '.png', '.jpg')


def earlier_picture_folders(root, folder):
    """The picture folders of the other import days, newest first."""
    try:
        return [other / 'art' / 'img' for other in sorted(Path(root).iterdir(), reverse=True)
                if other != folder and DATE.fullmatch(other.name) and (other / 'art' / 'img').is_dir()]
    except OSError:
        return []


def reuse_picture(art, uuid, earlier):
    """Take a card's pictures from an earlier import day (a hard link, else a copy) instead of downloading."""
    for source in earlier:
        taken = False
        for extension in PICTURE_EXTENSIONS:
            path = source / (uuid + extension)
            try:
                if not path.is_file() or path.is_symlink() or path.stat().st_size > 2 * 1024 * 1024:
                    continue
                data = path.read_bytes()
            except OSError:
                continue
            if picture_suffix(data) != extension:
                continue
            target = art / (uuid + extension)
            try:
                os.link(path, target)
            except OSError:
                atomic_write(target, data)
            taken = True
        if taken:
            return True
    return False


def missing_pictures(art, cards, base, update, earlier=()):
    """The (uuid, url) of each picture to download: not a Live card, not in the game files, from the
    publisher's site, and neither in this import's folder nor taken from an earlier import's."""
    on_disc = disc_pictures(base, update)
    ids = card_ids(cards)
    wanted = []
    reused = 0
    for card in cards:
        uuid = card['uuid']
        url = card.get('img')
        if is_live(card) or ids.get(uuid) in on_disc or not isinstance(url, str):
            continue
        if not allowed_image_url(url):
            continue
        if any((art / (uuid + ext)).is_file() for ext in PICTURE_EXTENSIONS):
            continue
        if reuse_picture(art, uuid, earlier):
            reused += 1
            continue
        wanted.append((uuid, url))
    return wanted, reused


def import_day(root):
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    if root.is_dir():
        for folder in sorted(root.iterdir(), reverse=True):
            if not DATE.fullmatch(folder.name) or folder.name > today:
                continue
            if (folder / 'manifest.json').is_file():
                # A day whose pictures stopped partway is continued, on any later day: only the missing pictures
                # are fetched, no page again (12-24).
                try:
                    state = read_json(folder / 'manifest.json').get('pictures', {}).get('state')
                except (OSError, ValueError, AttributeError):
                    state = None
                if state in ('pending', 'running', 'partial'):
                    return folder.name
                break
            if (folder / 'raw').is_dir():
                return folder.name
    return today


def write_manifest(folder, day, cards, total, pictures):
    write_json(folder / 'manifest.json', {
        'complete': True, 'cards': cards, 'date': day,
        'finished_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'pages': total, 'source': urlsplit(SITE).hostname, 'pictures': pictures,
    })


def import_catalogue(root, base, update, pictures=False, *, fetch=None, output=print, day=None, priority=()):
    """Cards first (12-24): once every page is in and checked, the card data is complete and the server uses it
    (bosses and packs work at once). Pictures are a second, optional part with their own state in the manifest; a
    picture that is still missing shows the disc picture or the silhouette. priority: the uuids whose pictures come
    first (boss cards and everything in packs and programs)."""
    fetch = fetch or Fetch()
    root = Path(root)
    day = day or import_day(root)
    folder = root / day
    raw = folder / 'raw'
    raw.mkdir(parents=True, exist_ok=True)
    number = 1
    total = None
    cards = {}
    while total is None or number <= total:
        path = raw / f'items-mlb_card-p{number:03d}.json'
        try:
            pages, batch = validate_page(read_json(path), number, total)
        except (OSError, ValueError):
            data = fetch(f'{SITE}/apis/items.json?type=mlb_card&page={number}')
            pages, batch = validate_page(json.loads(data), number, total)
            atomic_write(path, data)
        total = pages
        for card in batch:
            if card['uuid'] in cards:
                raise ValueError(f'duplicate card on catalogue page {number}')
            cards[card['uuid']] = card
        output(f'import: page {number}/{total}')
        number += 1
    write_json(folder / 'items-mlb_card.json', list(cards.values()))
    write_manifest(folder, day, len(cards), total, {'state': 'pending' if pictures else 'not asked'})
    output(f'import: cards done {len(cards)} cards')
    if pictures:
        art = folder / 'art' / 'img'
        art.mkdir(parents=True, exist_ok=True)
        wanted, reused = missing_pictures(art, cards.values(), base, update, earlier_picture_folders(root, folder))
        first = set(priority)
        wanted.sort(key=lambda pair: pair[0] not in first)          # stable: boss and pack cards first
        if reused:
            output(f'import: reused {reused} pictures from an earlier import')
        # "import: pictures N/M" counts the downloads; launchers that predate it ignore the line.
        fetched = 0
        done = 0
        output(f'import: pictures 0/{len(wanted)} 0 bytes')
        try:
            for done, (uuid, url) in enumerate(wanted, 1):
                try:
                    data = fetch(url, picture=True)
                except ValueError:
                    # One bad picture (over 2 MB, a redirect off the picture hosts) is no picture: it must not stop
                    # every picture behind it on every try (Show 23, 12-24).
                    data = b''
                extension = picture_suffix(data)
                if extension:
                    atomic_write(art / (uuid + extension), data)
                    fetched += len(data)
                output(f'import: pictures {done}/{len(wanted)} {fetched} bytes')
                if done % 50 == 0:
                    write_manifest(folder, day, len(cards), total,
                                   {'state': 'running', 'done': done, 'wanted': len(wanted)})
        except NetworkError as error:
            got = done - 1
            missing = len(wanted) - got
            convert_cached_pictures(art)
            write_manifest(folder, day, len(cards), total,
                           {'state': 'partial', 'done': got, 'wanted': len(wanted), 'missing': missing,
                            'stopped': str(error)})
            # LAUNCHER CONTRACT (launcher session, 12-24): exit 2 + this exact line + manifest complete:true and
            # pictures.state 'partial' (with done/wanted/missing) = "cards done, pictures partly". Keep them as they are.
            output(f'import: pictures incomplete {missing}')
            output(f'import: All cards are here. {missing} pictures are still missing; '
                   'run the download again later to get them.')
            raise PicturesIncomplete(missing, error)
        convert_cached_pictures(art)
        write_manifest(folder, day, len(cards), total, {'state': 'complete', 'done': len(wanted), 'wanted': len(wanted)})
    output(f'import: done {len(cards)} cards')


def cli_import(root, base, update, pictures, priority=()):
    try:
        import_catalogue(root, base, update, pictures, output=lambda line: print(line, flush=True), priority=priority)
    except PicturesIncomplete as error:
        # Exit 2 as for a network error: launchers show the cards' count with "try again, finished pages and
        # pictures are kept", which is true here.
        print(f'import: network error: {error}', file=sys.stderr)
        return 2
    except NetworkError as error:
        print(f'import: network error: {error}', file=sys.stderr)
        return 2
    except (OSError, ValueError) as error:
        print(f'import: {error}', file=sys.stderr)
        return 1
    return 0
