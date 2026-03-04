from __future__ import annotations

import argparse
import asyncio

from .config import load_config
from .logging_utils import setup_logging
from .task_runner import TaskRunner


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="小红书数据采集器",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例：
  python -m xhs_crawler.cli                      # 使用默认 config.json
  python -m xhs_crawler.cli --config tasks.json  # 使用 tasks.json
  python -m xhs_crawler.cli --json-log            # JSON 结构化日志
""",
    )
    parser.add_argument("--config", default="config.json", help="配置文件路径（默认 config.json）")
    parser.add_argument("--log-level", default="INFO", help="日志级别（默认 INFO）")
    parser.add_argument("--json-log", action="store_true", help="输出 JSON 结构化日志")
    return parser.parse_args()


async def main_async() -> None:
    args = parse_args()
    config = load_config(args.config)
    setup_logging(level=args.log_level, as_json=args.json_log or config.log_as_json)
    runner = TaskRunner(config)
    await runner.run()


def main() -> None:
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
