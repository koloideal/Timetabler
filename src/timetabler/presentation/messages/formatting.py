def fmt_age(seconds: float) -> str:
    minutes = int(seconds // 60)
    if minutes < 1:
        return f"{int(seconds)} с"
    if minutes < 60:
        return f"{minutes} мин"
    return f"{minutes // 60} ч {minutes % 60} мин"



def humanize_seconds(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds} сек"
    minutes, secs = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    parts = []
    if hours:
        parts.append(f"{hours} ч")
    if minutes:
        parts.append(f"{minutes} мин")
    if secs:
        parts.append(f"{secs} сек")
    return " ".join(parts)


def section(title: str, rows: list[str]) -> str:
    if not rows:
        return ""
    body = "\n".join(
        f"{'└' if index == len(rows) - 1 else '├'} {row}"
        for index, row in enumerate(rows)
    )
    return f"<b>{title}</b>\n{body}"


def format_time(seconds: int) -> str:
    return f"{seconds // 3600:02}:{seconds % 3600 // 60:02}"


def format_time_ceil(seconds: int) -> str:
    return format_time(-(-seconds // 60) * 60)


def format_range(start: int | None, end: int | None) -> str:
    if start is None or end is None:
        return "—"
    return f"{format_time(start)}-{format_time_ceil(end)}"
