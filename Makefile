PYTHON  := .venv/bin/python
PORT    := 8080

.DEFAULT_GOAL := help

.PHONY: help setup web clean

help:
	@printf "%-18s %s\n" "目标"      "说明"
	@printf "%-18s %s\n" "----"      "----"
	@printf "%-18s %s\n" "make setup" "一键安装（等同 ./install.sh）"
	@printf "%-18s %s\n" "make web"   "启动 Web → http://localhost:$(PORT)"
	@printf "%-18s %s\n" "make clean" "清理缓存"

setup:
	python3 -m venv .venv
	$(PYTHON) -m pip install --upgrade pip
	$(PYTHON) -m pip install -r requirements.txt
	$(PYTHON) -m playwright install chromium
	@echo "✅ 安装完成，执行 make web 或 ./run.sh 启动"

web:
	@echo "🌸 小红书内容工坊 → http://localhost:$(PORT)"
	$(PYTHON) app.py

clean:
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -name "*.pyc" -delete 2>/dev/null || true
