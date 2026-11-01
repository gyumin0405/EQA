from datetime import date

from eqa import domain

TODAY = date(2026, 11, 1)


def test_end_only_period_starts_today_and_ended_ones_drop():
    item = {'end_date': '2026-12-31'}
    assert domain.assume_start(item, TODAY)
    assert item['start_date'] == '2026-11-01' and item['start_date_assumed']
    assert domain.read_start(item) is None
    assert not domain.assume_start({'end_date': '2026-10-31'}, TODAY)


def test_venue_identity_drops_notation_only():
    assert domain.venue_identity('(재)아트선재 센터') == domain.venue_identity('아트선재센터')
    assert domain.venue_identity('갤러리 현대 본관') != domain.venue_identity('갤러리현대')


def test_same_exhibition_needs_same_place_and_period():
    a = {'title': '《오윤》', 'venue_id': 1, 'start_date': '2026-10-01', 'end_date': '2026-12-01'}
    assert domain.same_exhibition(a, {**a, 'title': '오윤'})
    assert not domain.same_exhibition(a, {**a, 'venue_id': 2, 'title': '오윤'})
    assert not domain.same_exhibition(a, {**a, 'title': '오윤', 'start_date_assumed': True})


def test_worth_asking_same_on_shared_end_and_title_piece():
    a = {'title': '조숙진: 지나가는 자리', 'venue_id': 1, 'start_date': '2026-10-01', 'end_date': '2026-12-01'}
    b = {'title': '2026 한국 대표 조각가전 조숙진 지나가는 자리', 'venue_id': 1, 'start_date': '2026-09-20',
         'end_date': '2026-12-01'}
    assert domain.worth_asking_same(a, b)
    assert not domain.worth_asking_same(a, {**b, 'title': '다른 전시', 'start_date': '2026-09-20'})


def test_auto_register_blockers():
    whole = {'start_date': '2026-10-01', 'end_date': '2026-12-01'}
    assert domain.auto_register_blockers(whole, venue_known=True, dismissed_before=False, today=TODAY) == []
    assert domain.auto_register_blockers({'start_date': '2026-10-01'}, venue_known=True, dismissed_before=False,
                                         today=TODAY) == ['period_incomplete']
    assert 'place_unknown' in domain.auto_register_blockers(whole, venue_known=False, dismissed_before=False, today=TODAY)
    assert 'period_read_from_a_picture' in domain.auto_register_blockers(
        {**whole, 'period_from_image': True}, venue_known=True, dismissed_before=False, today=TODAY)
    assert domain.auto_register_blockers({'start_date': '2026-12-02', 'end_date': '2026-12-01'}, venue_known=True,
                                         dismissed_before=False, today=TODAY) == ['period_out_of_order']


def test_clean_item_rejects_bad_dates():
    import pytest
    with pytest.raises(ValueError):
        domain.clean_item({'title': 'x', 'start_date': '2026.10.01'})
    assert domain.clean_item({'title': ' x ', 'artists': '가, 나'})['artists'] == ['가', '나']
