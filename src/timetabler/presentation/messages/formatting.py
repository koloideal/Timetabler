def fmt_age(seconds: float) -> str:
    minutes = int(seconds // 60)
    if minutes < 1:
        return f"{int(seconds)} с"
    if minutes < 60:
        return f"{minutes} мин"
    return f"{minutes // 60} ч {minutes % 60} мин"


def section(title: str, rows: list[str]) -> str:
    if not rows:
        return ""
    body = "\n".join(
        f"{'└' if index == len(rows) - 1 else '├'} {row}"
        for index, row in enumerate(rows)
    )
    return f"<b>{title}</b>\n{body}"
