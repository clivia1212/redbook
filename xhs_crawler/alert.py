from __future__ import annotations

import argparse
import json
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="检查采集任务失败率并返回退出码")
    parser.add_argument("--output-dir", default="./outputs", help="采集输出目录")
    parser.add_argument("--run-id", default="", help="指定 run_id，不传则使用最新")
    parser.add_argument("--threshold", type=float, default=0.3, help="失败率阈值，默认 0.3")
    return parser.parse_args()


def _load_summary(output_dir: Path, run_id: str) -> tuple[str, dict]:
    runs_dir = output_dir / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    if run_id:
        summary_path = runs_dir / f"{run_id}.json"
        return run_id, json.loads(summary_path.read_text(encoding="utf-8"))

    files = sorted(runs_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        raise RuntimeError("未找到任何 run summary 文件")
    latest = files[0]
    return latest.stem, json.loads(latest.read_text(encoding="utf-8"))


def main() -> None:
    args = parse_args()
    output_dir = Path(args.output_dir).expanduser().resolve()
    run_id, summary = _load_summary(output_dir, args.run_id)

    failed = 0
    success = 0
    skipped = 0
    for item in summary.get("keywords", []):
        failed += int(item.get("failed", 0))
        success += int(item.get("success", 0))
        skipped += int(item.get("skipped", 0))
    total_effective = success + failed
    failure_rate = (failed / total_effective) if total_effective > 0 else 0.0

    print(
        json.dumps(
            {
                "run_id": run_id,
                "status": summary.get("status"),
                "success": success,
                "failed": failed,
                "skipped": skipped,
                "failure_rate": round(failure_rate, 4),
                "threshold": args.threshold,
            },
            ensure_ascii=False,
        )
    )
    raise SystemExit(1 if failure_rate > args.threshold else 0)


if __name__ == "__main__":
    main()

