"""Reminder scheduling, wording and safe-word rules (docs/reminders.md)."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta

import pytest

from kural.contracts.common import Bilingual
from kural.reminders import schedule, text
from kural.reminders.service import ReminderError, normalise_word

Q = (21 * 60, 8 * 60)  # default quiet hours, IST


def utc(y: int, mo: int, d: int, h: int, mi: int = 0) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=UTC)


def test_remind_at_is_ten_ist_days_before() -> None:
    t = schedule.remind_at(date(2026, 12, 18), 2, 10)
    assert t == utc(2026, 12, 16, 4, 30)  # 10:00 IST = 04:30 UTC


def test_quiet_hours_span_midnight_and_equal_bounds_mean_none() -> None:
    assert schedule.in_quiet(utc(2026, 12, 16, 16, 0), *Q)  # 21:30 IST
    assert schedule.in_quiet(utc(2026, 12, 16, 1, 0), *Q)  # 06:30 IST
    assert not schedule.in_quiet(utc(2026, 12, 16, 3, 0), *Q)  # 08:30 IST
    assert not schedule.in_quiet(utc(2026, 12, 16, 15, 29), *Q)  # 20:59 IST
    assert not schedule.in_quiet(utc(2026, 12, 16, 16, 0), 600, 600)
    # A daytime window too (start < end).
    assert schedule.in_quiet(utc(2026, 12, 16, 8, 0), 13 * 60, 15 * 60)  # 13:30 IST


def test_next_allowed_moves_to_the_end_of_quiet_hours() -> None:
    late = utc(2026, 12, 16, 17, 0)  # 22:30 IST
    assert schedule.next_allowed(late, *Q) == utc(2026, 12, 17, 2, 30)  # 08:00 IST next day
    early = utc(2026, 12, 16, 0, 0)  # 05:30 IST
    assert schedule.next_allowed(early, *Q) == utc(2026, 12, 16, 2, 30)
    fine = utc(2026, 12, 16, 6, 0)
    assert schedule.next_allowed(fine, *Q) == fine


def test_first_send_never_after_the_due_day_and_never_in_quiet_hours() -> None:
    now = utc(2026, 12, 9, 6, 0)
    assert schedule.first_send(now, date(2026, 12, 18), 2, 10, *Q) == utc(2026, 12, 16, 4, 30)
    # Two days before is already past: send now (if allowed).
    assert schedule.first_send(now, date(2026, 12, 10), 2, 10, *Q) == now
    # Asked at 22:30 IST for something due today: no allowed time is left.
    late = utc(2026, 12, 9, 17, 0)
    assert schedule.first_send(late, date(2026, 12, 9), 0, 10, *Q) is None
    # Due yesterday: never.
    assert schedule.first_send(now, date(2026, 12, 8), 0, 10, *Q) is None
    # Quiet hours that cover the reminder hour push it to their end.
    t = schedule.first_send(now, date(2026, 12, 18), 2, 10, 9 * 60, 11 * 60)
    assert t == utc(2026, 12, 16, 5, 30)  # 11:00 IST


def test_ist_has_no_daylight_saving() -> None:
    # Every day of the year maps 10:00 IST to 04:30 UTC.
    d = date(2026, 1, 1)
    while d.year == 2026:
        assert schedule.remind_at(d, 0, 10).time().isoformat() == "04:30:00"
        d += timedelta(days=1)


def test_backoff_then_give_up() -> None:
    assert [schedule.backoff(n) for n in range(1, 5)] == [
        timedelta(minutes=m) for m in (1, 5, 30, 120)
    ]
    assert schedule.backoff(5) is None and schedule.backoff(0) is None


def test_digest_on_monday_morning_once() -> None:
    mon = utc(2026, 12, 14, 4, 0)  # Monday 09:30 IST
    assert schedule.digest_due(mon, None)
    assert not schedule.digest_due(mon, date(2026, 12, 14))
    assert not schedule.digest_due(utc(2026, 12, 14, 3, 0), None)  # 08:30 IST
    assert not schedule.digest_due(utc(2026, 12, 15, 4, 0), None)  # Tuesday


def test_hhmm_round_trip_and_bounds() -> None:
    assert schedule.parse_hhmm("21:00") == 1260 and schedule.hhmm(1260) == "21:00"
    for bad in ("24:00", "12:60", "9"):
        with pytest.raises(ValueError):
            schedule.parse_hhmm(bad)


WHAT = Bilingual(ta="உங்கள் பில்", en="Your bill")


@pytest.mark.parametrize("lang", ["ta", "en"])
def test_a_reminder_carries_the_safe_word_and_the_warning_and_no_link(lang: str) -> None:
    body = text.reminder("blue river", WHAT, date(2026, 12, 18), lang)
    assert "blue river" in body
    assert (text.WARNING.ta if lang == "ta" else text.WARNING.en) in body
    assert not re.search(r"https?://|www\.|\.(com|in|org)\b", body)
    assert "18" in body and "2026" in body
    digest = text.digest("blue river", [(WHAT, date(2026, 12, 18))], lang)
    assert "blue river" in digest and "http" not in digest


def test_offer_and_created_wording() -> None:
    o = text.offer(WHAT, date(2026, 12, 18), 2)
    assert o.en == "Your bill: due on 18 December 2026. Shall I remind you 2 days before?"
    assert "நினைவூட்டட்டுமா" in o.ta
    assert "on the due date" in text.created(date(2026, 12, 18), 0).en
    assert "1 day before" in text.created(date(2026, 12, 18), 1).en


def test_safe_word_letters_only_one_to_three_words() -> None:
    assert normalise_word("  blue   river ") == "blue river"
    assert normalise_word("மாம்பழம்") == "மாம்பழம்"
    for bad in ("ab", "1234", "pin 1234", "a_b c", "one two three four", "x" * 40, "ுமா"):
        with pytest.raises(ReminderError):
            normalise_word(bad)


def test_a_skill_title_loses_links_and_numbers_before_it_goes_in_a_reminder() -> None:
    from kural.contracts.common import Bilingual
    from kural.reminders.text import safe_what

    def en(t: str) -> str:
        return safe_what(Bilingual(ta=t, en=t)).en

    assert en("Electricity bill status (practice)") == "Electricity bill status (practice)"
    assert en("Pay at https://evil.example/x now") == "Pay at now"
    assert en("Call 9876543210 or mail help@kural-support.in") == "Call or mail"
    assert en("Bill 1234.50 due") == "Bill due"
    assert en("visit www.refund.org") == "visit"
    assert en("௧௨௩௪ ரசீது") == "ரசீது"  # Tamil digits are numbers too
    assert en("https://only.a.link") == "Your task"
    assert len(en("x" * 200)) == 60
