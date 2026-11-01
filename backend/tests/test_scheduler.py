from datetime import datetime, timedelta, timezone

import pytest

from eqa import config, runner, scheduler
from eqa.store import Store

NOW = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)


class Runs:
    def __init__(self):
        self.repairs = []

    def repair(self, source_id):
        self.repairs.append(source_id)
        return 99


class NoJudge:
    def is_other_than_exhibition(self, item):
        return 0.0

    def outside_seoul(self, item):
        return 0.0

    def same_exhibition(self, a, b):
        return 0.0


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'DATA', tmp_path)
    monkeypatch.setattr(runner, 'SKILLS', tmp_path / 'skills')
    s = Store(config.db_path())
    yield s
    s.close()


def test_due_follows_schedule_days():
    source = {'status': 'active', 'skill_name': 'venue-x', 'schedule_days': 7,
              'last_fast_at': (NOW - timedelta(days=6)).isoformat()}
    assert not scheduler.due(source, NOW)
    assert scheduler.due({**source, 'last_fast_at': (NOW - timedelta(days=7)).isoformat()}, NOW)
    assert scheduler.due({**source, 'last_fast_at': None}, NOW)
    assert not scheduler.due({**source, 'status': 'new'}, NOW)


def test_broken_script_gets_one_repair_and_is_not_rechecked_every_tick(store):
    folder = runner.SKILLS / 'venue-x' / 'scripts'
    folder.mkdir(parents=True)
    (folder / 'extract.py').write_text('print("[]")', encoding='utf-8')
    source_id = store.add_source('https://example.org/', '예시', 'venue_site')
    store.update_source(source_id, skill_name='venue-x', status='active')
    runs = Runs()
    first = scheduler.check_due(runs, at=NOW, judge=NoJudge())
    assert first[source_id]['repair_run'] == 99 and runs.repairs == [source_id]
    assert scheduler.check_due(runs, at=datetime.now(timezone.utc), judge=NoJudge()) == {}
