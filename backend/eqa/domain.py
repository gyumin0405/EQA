"""Exhibition rules decided in the previous project (소요일지), kept as pure functions.

Each rule carries the date and reason of the user's decision. Storage and models never decide
these; they only supply the facts.
"""
import difflib
import json
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone

SEOUL = timezone(timedelta(hours=9))
SHARED_TITLE_CHARACTERS = 4
# Venue names carry only notation noise; anything needing meaning goes to an alias row.
LEGAL_FORMS = ('주식회사', '재단법인', '사단법인', '유한회사', '(주)', '（주）')
# A word naming a floor, room, wing or area inside one building. Bare numbers are not rooms
# ('스페이스 458' is a name), numbered halls and floors are.
ROOM = re.compile(r'지하|(?:지하|b)?\d+(?:[-–~]\d+)?(?:층|f)|l\d+층|제\d+|\d+관|전시\d+동|야외.*|.*(?:전시실|라운지|로비|쇼룸|일대).*')
LEADING_TAG = re.compile(r'^\s*\[[^\]]{1,20}\]\s*')
DATE = re.compile(r'\d{4}-\d{2}-\d{2}')


def seoul_today():
    """Today in Seoul, where the exhibitions are."""
    return datetime.now(SEOUL).date()


# Most venues close at 18:00 (some at 19:00 or later); opening hours are not collected yet.
CLOSING_HOUR = 18


def closed_for_today(end_date, today, now=None):
    """An exhibition whose last day is today, looked at after closing time (2026-11-11, the user:
    at night the ones already closed filled the front of the list)."""
    now = now or datetime.now(SEOUL)
    return bool(end_date) and end_date == today.isoformat() and now.date() == today and now.hour >= CLOSING_HOUR


def read_start(item):
    """The start date as the source gave it; one filled in for an end-only period is not."""
    return None if item.get('start_date_assumed') else item.get('start_date')


def assume_start(item, today):
    """Fill a missing start with today when only the end was given. False when it has ended.

    The user chose (2026-10-17): a period printed with its end alone is almost always a long
    exhibition already running, so the start is taken as today rather than held for review,
    and one whose end has passed is dropped. The visitor checks the site before going anyway.
    """
    if item.get('start_date') or not item.get('end_date'):
        return True
    try:
        end = date.fromisoformat(str(item['end_date']))
    except ValueError:
        return True
    if end < today:
        return False
    item['start_date'] = today.isoformat()
    item['start_date_assumed'] = True
    return True


def has_ended(item, today):
    """Ended exhibitions are not collected (2026-09-24)."""
    try:
        return date.fromisoformat(str(item.get('end_date') or '')) < today
    except ValueError:
        return False


def display_key(value, *, title=False):
    value = unicodedata.normalize('NFKC', str(value or '')).casefold()
    if title:
        value = re.sub(r'[《》〈〉「」『』:：]', '', value)
    return re.sub(r'\s+', '', value)


def venue_identity(name):
    """Comparison key for a place. Never collapses names that could be different places."""
    value = unicodedata.normalize('NFKC', str(name or '')).casefold()
    value = re.sub(r'[(\[][^)\]]*[)\]]', '', value)   # parenthetical, incl. romanised pairing
    for form in LEGAL_FORMS:
        value = value.replace(unicodedata.normalize('NFKC', form).casefold(), '')
    # Where inside the building is not another place (2026-11-01: '서울시립 북서울미술관 1층 라운지 1'
    # and '서울시립 북서울미술관' were two venues). From the first such word on, the name is dropped.
    words = value.split()
    for i, word in enumerate(words[1:], start=1):
        if ROOM.fullmatch(word.rstrip(',')):
            words = words[:i]
            break
    # Whitespace and separators only. Suffixes (갤러리/화랑) and branch marks (K1, 본관) stay,
    # because removing them would merge places that are not the same.
    return re.sub(r'[\s·・\-_.,/]', '', ' '.join(words))


def related_venues(a_key, b_key):
    """Two places that may hold one exhibition: the same key, or one name extending the other.

    A branch or wing is often named after its house ('신한갤러리' and '신한갤러리_역삼', 2026-11-01:
    one exhibition was listed twice). The places stay apart; only an exhibition with the same
    period and title is taken as one across them.
    """
    if not a_key or not b_key:
        return False
    short, long = sorted((a_key, b_key), key=len)
    return short == long or (len(short) >= 3 and long.startswith(short))


PERMANENT_WORDS = re.compile(r'상설|상시')
PERMANENT_DAYS = 30


def is_permanent(item):
    """A standing or ongoing display (2026-11-01, the user): no period printed at all, or one that
    calls itself 상설/상시. It is shown for a month from the day it is seen, and every sighting
    extends that month, so one that disappears from its site leaves the list within a month.
    """
    if item.get('permanent'):
        return True
    return (not item.get('start_date') and not item.get('end_date')) or bool(PERMANENT_WORDS.search(item.get('title') or ''))


def keep_permanent_for_a_month(item, today):
    """Mark a permanent reading; without a printed end it runs to a month from today."""
    item['permanent'] = True
    if not item.get('end_date'):
        if not item.get('start_date'):
            item['start_date'], item['start_date_assumed'] = today.isoformat(), True
        item['end_date'] = (today + timedelta(days=PERMANENT_DAYS)).isoformat()


def identity(item):
    """Conservative exact metadata baseline, not general semantic deduplication.

    An assumed start is the day it was found, not the exhibition's, so it is left out; so is a
    permanent one's rolling end.
    """
    rolling = item.get('permanent') and item.get('start_date_assumed')
    return json.dumps([str((read_start(item) if k == 'start_date' else None if (k == 'end_date' and rolling)
                            else item.get(k)) or '').strip().casefold()
                       for k in ('title', 'venue', 'start_date', 'end_date')]
                      + [sorted(str(x).strip().casefold() for x in item.get('artists') or [])],
                      ensure_ascii=False)


def shared_title(a, b):
    """Whether two titles share a run of at least four characters once notation is removed."""
    core = lambda x: re.sub(r'[\[\]<>()（）"\'“”‘’]', '', display_key(x.get('title'), title=True))
    left, right = core(a), core(b)
    if not left or not right:
        return False
    match = difflib.SequenceMatcher(None, left, right, autojunk=False).find_longest_match()
    return match.size >= SHARED_TITLE_CHARACTERS


def titles(item):
    """A title judged the same exhibition elsewhere (title_aliases) counts as its own."""
    return {display_key(LEADING_TAG.sub('', t) or t, title=True)
            for t in [item.get('title'), *(item.get('title_aliases') or [])] if t}


def same_exhibition(a, b):
    """Certainly the same exhibition from metadata alone. Doubtful pairs go to the judge."""
    artists = lambda x: {display_key(v) for v in x.get('artists') or []}
    aa, bb = artists(a), artists(b)
    if aa and bb and aa != bb:
        return False
    if identity(a) == identity(b):
        return True
    # Do not guess from title alone or treat missing schedule/place as a match.
    if not all(a.get(k) and b.get(k) for k in ('title', 'end_date')):
        return False
    if not (read_start(a) and read_start(b)):
        return False
    if not a.get('venue_id') or a.get('venue_id') != b.get('venue_id'):
        return False
    if not titles(a) & titles(b):
        return False
    return read_start(a) == read_start(b) and a['end_date'] == b['end_date']


def worth_asking_same(item, other):
    """Same place, another title: only these pairs are worth asking the judge about.

    Two sites can print different start dates for one exhibition (2026-09-24: a portal's
    2024-11-01 and another's 2024-10-04 kept one show as two candidates). The same end and a
    shared piece of title are enough to ask; the judge still decides.
    """
    if not item.get('venue_id') or item.get('venue_id') != other.get('venue_id'):
        return False
    if not (read_start(item) and item.get('end_date')) or same_exhibition(item, other):
        return False
    if (read_start(other), other.get('end_date')) == (read_start(item), item['end_date']):
        return True
    return other.get('end_date') == item['end_date'] and shared_title(item, other)


def worth_asking_anywhere(item, other):
    """The very same printed period and a shared piece of title: worth asking even when the
    places read differently (2026-11-01: '노원아트뮤지엄 노원 문화예술회관 노원아트 갤러리' and
    '노원문화예술회관' held one 《시선의 결》). Both dates must be printed, not assumed; the judge decides.
    """
    if not (read_start(item) and item.get('end_date')) or same_exhibition(item, other):
        return False
    return ((read_start(other), other.get('end_date')) == (read_start(item), item['end_date'])
            and shared_title(item, other))


def venue_from_title(title):
    """'[서울공예박물관] 공예협력전시 [...]' -> '서울공예박물관': a portal's leading tag naming the place."""
    match = LEADING_TAG.match(title or '')
    return match.group(0).strip()[1:-1].strip() if match else ''


def plain_title(a, b):
    """Of two titles for one exhibition, the one to show: without a leading place tag if possible."""
    if LEADING_TAG.match(a or '') and not LEADING_TAG.match(b or ''):
        return b
    return a


def auto_register_blockers(item, *, venue_known, dismissed_before, today):
    """Why an exhibition may not go on the list unreviewed; empty when it may.

    The user chose (2026-09-24) that one whose place is known and whose period is whole and
    current joins the list at once, marked as not yet reviewed; since 2026-10-28 a place known
    by name is enough. Everything else waits for review.
    """
    blockers = []
    try:
        end = date.fromisoformat(str(item.get('end_date') or ''))
        start = date.fromisoformat(str(item['start_date'])) if item.get('start_date') else min(today, end)
        if start > end:
            blockers.append('period_out_of_order')
        elif end < today:
            blockers.append('ended')
    except ValueError:
        blockers.append('period_incomplete')
    if item.get('period_from_image'):
        blockers.append('period_read_from_a_picture')
    if not venue_known:
        blockers.append('place_unknown')
    if dismissed_before:
        blockers.append('dismissed_before')
    return blockers


def clean_item(raw):
    """Field-level checks shared by the agent path and the script path. Raises ValueError."""
    item = {k: raw.get(k) for k in ('title', 'venue', 'page_url', 'start_date', 'end_date', 'artists',
                                    'description', 'poster_url', 'period_from_image')}
    item['title'] = str(item['title'] or '').strip()
    item['venue'] = str(item['venue'] or '').strip()
    if not item['title']:
        raise ValueError('title_required')
    for key in ('start_date', 'end_date'):
        value = str(item[key] or '').strip()
        if value and not DATE.fullmatch(value):
            raise ValueError('%s_must_be_YYYY-MM-DD' % key)
        if value:
            date.fromisoformat(value)
        item[key] = value or None
    artists = item['artists'] or []
    if isinstance(artists, str):
        artists = [a.strip() for a in re.split(r'[,、/]', artists)]
    item['artists'] = [str(a).strip()[:80] for a in artists if str(a).strip()][:40]
    item['description'] = str(item['description'] or '')[:20000]
    item['poster_url'] = str(item['poster_url'] or '').strip() or None
    item['period_from_image'] = bool(item['period_from_image'])
    return item
