"""Local, non-secret settings shared by console and MCP entry points."""

import os
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class MarketSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    source: Literal["auto", "yahoo", "market_history", "market_history_extended", "openbb"] = "market_history"
    timeout: float = Field(default=8, ge=1, le=60)
    cache_ttl: int = Field(default=900, ge=0, le=86400)
    fundamentals: bool = False


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    home: Path
    market: MarketSettings = MarketSettings()

    @classmethod
    def load(cls, home: Path | None = None) -> "Settings":
        explicit = os.getenv("ALPHAMOSAIC_CONFIG")
        # Workers pass an explicit home and intentionally have no user profile.
        selected = home or os.getenv("ALPHAMOSAIC_HOME")
        root = Path(selected).expanduser().resolve() if selected else Path.home() / ".alphamosaic"
        path = Path(explicit).expanduser().resolve() if explicit else root / "config.toml"
        raw = {}
        if explicit or (home is None and path.exists()):
            try:
                with path.open("rb") as stream:
                    raw = tomllib.load(stream)
            except (OSError, ValueError) as exc:
                raise ValueError(f"Cannot load AlphaMosaic TOML configuration at {path}") from exc
        if selected:
            raw["home"] = Path(selected).expanduser().resolve()
        else:
            configured = raw.get("home", root / "runtime")
            if not isinstance(configured, (str, Path)) or not configured:
                raise ValueError("home must be a nonempty directory path")
            raw["home"] = (path.parent / Path(configured).expanduser()).resolve()
        market = raw.setdefault("market", {})
        if not isinstance(market, dict):
            raise ValueError("market must be a TOML table")
        for field in MarketSettings.model_fields:
            key = "ALPHAMOSAIC_" + field.upper()
            if key in os.environ:
                market[field] = os.environ[key]
        try:
            return cls.model_validate(raw)
        except ValidationError as exc:
            fields = [".".join(map(str, error["loc"])) for error in exc.errors()]
            raise ValueError("Invalid AlphaMosaic settings for " + ", ".join(fields)) from None
