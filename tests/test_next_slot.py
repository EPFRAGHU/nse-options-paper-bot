from datetime import datetime

from next_slot import MAX_WAIT, next_slot, wait_seconds


def test_next_slot_in_session():
    assert next_slot(datetime(2026, 12, 15, 9, 8)) == datetime(2026, 12, 15, 9, 22)
    assert wait_seconds(datetime(2026, 12, 15, 9, 20)) == 120


def test_next_slot_after_close_and_weekend_and_holiday():
    assert next_slot(datetime(2026, 12, 15, 15, 40)) == datetime(2026, 12, 16, 9, 7)
    assert next_slot(datetime(2026, 12, 18, 15, 40)) == datetime(2026, 12, 21, 9, 7)  # Fri -> Mon
    assert next_slot(datetime(2026, 12, 24, 15, 40)) == datetime(2026, 12, 28, 9, 7)  # Christmas
    assert wait_seconds(datetime(2026, 12, 18, 15, 40)) == MAX_WAIT
