# AGENTS.md

This is a Blood package (`package.blood` + `src/*.blood`) implementing a native port of Backlog.md v1.57.4 (`feat/board-rows`).

## Blood Tooling

- Run `blood guide` for language syntax and laws, `blood guide std` for stdlib signatures, and `blood guide list` for all topics.
- Run `blood check` and `blood test` after edits (both auto-sync disk).
- Build release binary: `blood build --release --opt 3 --lto thin -o backlog`.

## Repository Layout

- `src/`: Blood source modules (`types`, `yaml_fm`, `markdown`, `store`, `search`, `analysis`, `git_ops`, `guidelines`, `mcp_server`, `tui_app`, `web_server`, `web_ui`, `cli`, `main`) and unit tests (`*_tests.blood`).
- `docs/`: Architecture documentation and Excalidraw architecture diagram (`docs/diagrams/architecture.excalidraw.svg`).
- `scripts/`: Verification and benchmark suites (`verify_e2e.py`, `verify_diff.py`, `verify_live.py`, `benchmark_compare.py`, `benchmark_results.json`).

## Verification Suites

- Unit tests: `blood check && blood test`
- E2E tests (CLI, PTY TUI, Chrome preconnect HTTP reactor, MCP stdio): `python3 scripts/verify_e2e.py`
- Head-to-head differential parity vs original `backlog`: `python3 scripts/verify_diff.py`
- Real Chrome DOM/CDP + real PTY mouse/scroll + 2D `board_rows` tests: `python3 scripts/verify_live.py`
- Benchmarks: `python3 scripts/benchmark_compare.py`
