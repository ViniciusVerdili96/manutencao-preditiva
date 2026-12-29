"""Textos de data e fuso horário, para comparar o horário do cliente com o deste computador."""

from datetime import datetime, timedelta

WEEKDAYS = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")


def format_clock(moment: datetime) -> str:
    return moment.strftime("%H:%M:%S")


def format_date_time(moment: datetime) -> str:
    return moment.strftime("%d/%m/%Y %H:%M:%S")


def format_weekday_and_date(moment: datetime) -> str:
    return f"{WEEKDAYS[moment.weekday()]}, {moment.strftime('%d/%m/%Y')}"


def format_utc_offset(offset: timedelta) -> str:
    total_minutes = round(offset.total_seconds() / 60)
    hours, minutes = divmod(abs(total_minutes), 60)
    sign = "+" if total_minutes >= 0 else "−"
    return f"UTC{sign}{hours:02d}:{minutes:02d}"


def format_zone_name(moment: datetime) -> str:
    """Abreviação do fuso, como IST. Alguns fusos só têm a versão numérica, como "-03"."""
    name = moment.tzname()
    return name if name.isalpha() else format_utc_offset(moment.utcoffset())


def format_zone(moment: datetime) -> str:
    name = format_zone_name(moment)
    offset = format_utc_offset(moment.utcoffset())
    return offset if name == offset else f"{name} ({offset})"


def describe_difference(site_offset: timedelta, local_offset: timedelta) -> str:
    total_minutes = round((site_offset - local_offset).total_seconds() / 60)
    if total_minutes == 0:
        return "Mesmo horário que o seu"
    hours, minutes = divmod(abs(total_minutes), 60)
    amount = f"{hours}h{minutes:02d}" if minutes else f"{hours}h"
    return f"{amount} {'à frente do' if total_minutes > 0 else 'atrás do'} seu horário"
