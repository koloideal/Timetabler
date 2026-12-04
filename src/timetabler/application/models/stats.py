from dataclasses import dataclass, field


@dataclass
class UserStats:
    total: int
    banned: int
    notifications_off: int
    new_24h: int
    new_7d: int
    active_24h: int
    active_7d: int
    top_groups: list[tuple[str, int]]
    top_teachers: list[tuple[str, int]] = field(default_factory=list)
    top_active: list[tuple[str, int, int]] = field(default_factory=list)


@dataclass
class DashboardStats:
    users: UserStats
    delivery_errors_7d: int
    median_latency_seconds: float | None
    poller_age_seconds: float | None
