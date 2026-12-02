"""Run a bounded real-data acceptance probe without credentials or fixtures."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from alphamosaic.providers.openbb import OpenBBDataProvider
from alphamosaic.providers.sec_edgar import SecEdgarAdapter


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", default="NVDA")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--output-root", type=Path, default=Path("reports") / "acceptance")
    args = parser.parse_args()
    if not 1 <= args.days <= 365:
        raise SystemExit("--days must be between 1 and 365")
    started = datetime.now(UTC)
    run_id = started.strftime("%Y%m%dT%H%M%SZ")
    output = args.output_root.resolve() / run_id
    if output.exists():
        raise SystemExit(f"refusing to overwrite existing acceptance directory: {output}")
    output.mkdir(parents=True, exist_ok=False)
    provider = OpenBBDataProvider(output / "openbb", timeout=15)
    batch = provider.history(args.symbol.upper(), date.today() - timedelta(days=args.days), date.today())
    sec = SecEdgarAdapter(output / "sec")
    finished = datetime.now(UTC)
    payload = {
        "run_id": run_id,
        "started_at": started.isoformat(),
        "finished_at": finished.isoformat(),
        "symbol": args.symbol.upper(),
        "window_days": args.days,
        "openbb_health": provider.health().model_dump(mode="json"),
        "openbb_history_status": batch.status.value,
        "openbb_bar_count": len(batch.bars),
        "openbb_evidence": [item.model_dump(mode="json") for item in batch.evidence],
        "sec_health": sec.health().model_dump(mode="json"),
        "credentials_read": False,
        "acceptance": "REAL_DATA" if batch.status.value == "OK" and batch.bars else "DEGRADED",
        "pit_status": "RECONSTRUCTED",
    }
    (output / "acceptance.json").write_text(json.dumps(payload, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps({"status": payload["acceptance"], "run_id": run_id, "path": str(output), "bars": len(batch.bars)}))
    return 0 if payload["acceptance"] == "REAL_DATA" else 2


if __name__ == "__main__":
    raise SystemExit(main())
