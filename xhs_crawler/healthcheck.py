from __future__ import annotations

import argparse

from sqlalchemy import text
from sqlmodel import Session

from .config import load_config
from .storage import Storage


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="小红书采集器健康检查")
    parser.add_argument("--config", default="config.json", help="配置文件路径")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    config = load_config(args.config)
    storage = Storage(config.database_url)
    try:
        with Session(storage.engine) as session:
            session.exec(text("SELECT 1"))
        print("ok")
        raise SystemExit(0)
    except Exception as exc:
        print(f"unhealthy: {exc}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()

