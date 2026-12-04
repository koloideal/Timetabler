from dataclasses import dataclass
from urllib.parse import quote


@dataclass
class PostgresConfig:
    host: str
    port: int
    user: str
    password: str
    name: str

    @property
    def dsn(self) -> str:
        return (
            f"postgresql+asyncpg://{quote(self.user, safe='')}:"
            f"{quote(self.password, safe='')}@{self.host}:{self.port}/{self.name}"
        )


@dataclass
class BotConfig:
    token: str
    creator_id: int


@dataclass
class GoogleConfig:
    credentials_path: str


@dataclass
class Config:
    postgres: PostgresConfig
    bot: BotConfig
    google: GoogleConfig
