"""Khoảng ngày thuộc về ô Kỳ: có ngày thì kỳ là "custom", không có kỳ ghi một đằng số tính một nẻo."""

from datetime import date
from typing import Literal

import pytest
from pydantic import ValidationError

from barista.kernel.fields import Day, PeriodInput, field, spans


class In(PeriodInput):
    period: Literal["month", "custom"] = field("Kỳ", "month", options={"month": "Tháng này", "custom": "Tuỳ chọn"})
    from_day: Day | None = field("Từ ngày", None, span="from")
    to_day: Day | None = field("Đến ngày", None, span="to")


def test_a_date_makes_the_period_custom() -> None:
    assert In().period == "month"
    assert In(from_day=date(2026, 12, 1)).period == "custom"
    assert In(period="month", to_day=date(2026, 12, 31)).period == "custom"


def test_dates_in_the_wrong_order_are_refused() -> None:
    with pytest.raises(ValidationError, match="Đến ngày phải sau từ ngày"):
        In(from_day=date(2026, 12, 31), to_day=date(2026, 12, 1))


def test_the_form_knows_which_fields_belong_to_the_period() -> None:
    assert spans(In) == {"from": "from_day", "to": "to_day", "pick": "period"}
