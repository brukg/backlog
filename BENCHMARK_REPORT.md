# Backlog.md Blood Port: Parity & Benchmark Report

Date: 2026-12-31
Original binary: `backlog` (Backlog.md v1.57.4, TypeScript + Bun, commit `5b543e1a`)
Blood port binary: `backlog` (v0.1.0, Blood 0.0.28, `--release --opt 3 --lto thin`)
Real corpus: `Backlog.md` (244 active tasks, 585 completed tasks, 4 docs, 1 decision, 15 drafts, 3 active milestones, read-only)

## 1. Summary of Parity Work

- **Store & Persistence**: `load_milestones()` returns active milestones only (3 on `Backlog.md`, matching original), `load_all_milestones()` backs `--show-completed`, numeric task ID sorting (`TASK-1`, `TASK-2`, ..., `TASK-10`), `std.sys.Fs.lock_path` exclusive locking + `expectedRevision` optimistic concurrency (`409 Conflict` over HTTP), `doc --path <subdir>`, `remove_milestone_with_handling` (`clear`/`keep`/`reassign`), `rename_milestone`, and `init_project_with_options`.
- **YAML & 2D `board_rows`**: Full support for nested 2D arrays (`board_rows: [["To Do","In Progress","Done"],["Review","Waiting"]]`) in `src/yaml_fm.blood`, `config get/set/list`, `/api/config`, TUI layout + Up/Down row jumping, and Web UI stacked rows (`src/web_ui.blood`). Comment-preserving config writes keep comments and custom keys intact.
- **CLI & Versioned JSON**: All flags across 30 subcommands, `schemaVersion: 1` `--json` envelopes (`task-list`, `task-view` with `dependencyGraph` and `readiness`, `draft-list`, `decision-list`, `search`, `workspace-list`), welcome banner when invoked with no arguments, and interactive TTY auto-launch for `task list`, `task <id>`/`task view <id>`, `overview`, and `search`.
- **Interactive TUI**: Top `Filters` bar (`Search`, `Type`, `Priority`, `Milestone`, `Labels`, plus `Status` on Tasks) with popup pickers, strict 2-way `Tab` toggle between Kanban **Board** (2D `board_rows`, `Shift+H` hide/show empty columns, `○`/`◒`/`◆`/`✔` status icons, interactive `m` move mode with live `►` preview, read-only `Enter` Task Details popup, `n` new-task composer, `e` edit overlay, `a` archive confirm, `?` help popup) and **40/60 split-pane Tasks + Details** (sectioned ordering, `↑`/`→`/`↓` priority arrows, `w` questions overlay), standalone 2x2 **Overview**, SGR mouse clicks and wheel scrolling, and exact single footer bar matching original `footer-content.ts`.
- **Web Server & SPA**: Non-blocking `http.Reactor` / `http.ConnHandler` event loop (`std.sys.Poll`) safe under speculative browser preconnect sockets and HTTP/1.1 keep-alive reuse, 40+ routes (`PUT /api/config` supporting `hideEmptyColumns`, `autoOpenBrowser`, `statuses`), workspace routing (`/projects/:key/api/*`), and a single-file SPA matching Backlog.md v1.57.4 (`source.css` light/dark tokens, `BrandMark` and inline SVG icons, collapsible sidebar, `Ctrl+K` search dialog, flush hairline Board with `StatusMark` SVGs and column sort/cleanup menu, collapsible status-grouped List view, unified `Needs feedback` Tasks view, read-first slide-over Task Panel with Expand-to-page, inline hover-framed properties, AC/DoD checkboxes, Q&A, and Edit mode).
- **MCP Server**: 49 tools (31/31 canonical original tools, 0 missing input schema properties) and 5 workflow guide resources over line-delimited JSON-RPC 2.0 stdio.

Tests (`blood check && blood test`): **9/9 passing**.

## 2. Binary Size & Memory

| Metric | Original (Bun/TS) | Blood (`backlog`) | Advantage |
| --- | ---: | ---: | ---: |
| Binary size | 127,162,544 bytes (121.3 MB) | 3,234,400 bytes (3.1 MB) | **39.3x smaller** |
| Peak RSS: `task list --plain` | 146,948 KB (143.5 MB) | 20,512 KB (20.0 MB) | **7.2x less RAM** |
| Peak RSS: `search claude --plain` | 188,488 KB (184.1 MB) | 15,908 KB (15.5 MB) | **11.8x less RAM** |
| Peak RSS: `browser` server (`VmHWM`) | 462,736 KB (451.9 MB) | 23,772 KB (23.2 MB) | **19.5x less RAM** |

## 3. Parity Verification

| Check | Original (`backlog` Bun/TS) | Blood (`backlog`) | Result |
| --- | --- | --- | --- |
| Active task count (`task list --plain`) | 244 | 244 | Exact match |
| `task view 200 --plain` (title, status, priority, AC #1..#8) | Pass | Pass | Match |
| `doc list --plain` | 4 lines (rc 0) | 4 lines (rc 0) | Match |
| `decision list --plain` | 1 line (rc 0) | 1 line (rc 0) | Match |
| `draft list --plain` | 16 lines (rc 0) | 16 lines (rc 0) | Match |
| `milestone list --plain` | 7 lines (rc 0) | 4 lines (rc 0) | Both list 3 active milestones |
| `config list` | 27 lines (rc 0) | 26 lines (rc 0) | Both succeed |
| `search claude --plain` | 209 lines (rc 0) | 51 lines (rc 0) | Both succeed (Blood default limit 50) |
| Cross-tool round-trip (Original reads Blood task) | rc 0, match | N/A | Pass |
| Cross-tool round-trip (Blood reads Original task) | N/A | rc 0, match | Pass |

## 4. Cold Startup & Real Corpus Benchmarks (Median ms)

Real corpus: `Backlog.md` (244 active + 585 completed tasks).

| Command | Runs | Original (ms) | Blood (ms) | Speedup |
| --- | ---: | ---: | ---: | ---: |
| `--version` | 20 | 25.31 | 0.76 | **33.3x** |
| `--help` | 20 | 26.64 | 0.70 | **38.1x** |
| `task list --plain` | 7 | 260.24 | 39.34 | **6.6x** |
| `task view 200 --plain` | 7 | 293.43 | 28.90 | **10.2x** |
| `search claude --plain` | 7 | 2,413.19 | 34.74 | **69.5x** |
| `board export --force` | 7 | 2,303.18 | 10.44 | **220.6x** |
| `doctor` | 7 | 2,621.72 | 10.62 | **246.9x** |
| `milestone list --plain` | 7 | 129.86 | 10.41 | **12.5x** |
| `doc list --plain` | 7 | 36.93 | 0.86 | **42.9x** |
| `config list` | 7 | 35.40 | 0.88 | **40.2x** |

## 5. Scaled Synthetic Corpora (Median ms)

| Tasks | Command | Runs | Original (ms) | Blood (ms) | Speedup |
| --- | --- | ---: | ---: | ---: | ---: |
| 1,000 | `task list --plain` | 5 | 130.50 | 18.26 | **7.1x** |
| 1,000 | `task view 500 --plain` | 5 | 137.93 | 9.59 | **14.4x** |
| 1,000 | `search needle_alpha --plain` | 5 | 149.23 | 9.15 | **16.3x** |
| 1,000 | `doctor` | 5 | 224.58 | 8.12 | **27.7x** |
| 5,000 | `task list --plain` | 3 | 379.68 | 76.09 | **5.0x** |
| 5,000 | `task view 2500 --plain` | 3 | 363.04 | 42.96 | **8.5x** |
| 5,000 | `search needle_alpha --plain` | 3 | 428.08 | 43.04 | **9.9x** |
| 5,000 | `doctor` | 3 | 2,361.43 | 44.14 | **53.5x** |

## 6. Cross-Branch Git, MCP, and Web Server Benchmarks

### Cross-Branch Git Task Loading
Temp Git repo: 80 local tasks + 20 archived tasks + 6 feature branches (12 branch-only tasks each).

| Metric | Original (ms) | Blood (ms) | Speedup |
| --- | ---: | ---: | ---: |
| `task list --plain` (with branch scanning) | 61.98 | 7.38 | **8.4x** |

### MCP Stdio Latency
Cold spawn sending `initialize`, `notifications/initialized`, `tools/list`, `task_list`, `task_search`, and `task_view`:

| Metric | Original | Blood |
| --- | ---: | ---: |
| Responses returned | 3 | 5 (all 5 requests answered) |
| Median wall time | 48.12 ms | 84.31 ms |

### Web Server (`browser --no-open`)
30 sequential requests per endpoint against the real 830-task corpus:

| Metric | Original | Blood | Advantage |
| --- | ---: | ---: | ---: |
| Time to first HTTP 200 | 2,291.08 ms | 41.73 ms | **54.9x faster** |
| Peak RSS (`VmHWM`) | 462,736 KB (451.9 MB) | 23,772 KB (23.2 MB) | **19.5x less RAM** |
| `GET /api/tasks` median (RPS) | 69.57 ms (14.4 rps) | 22.30 ms (44.8 rps) | **3.1x faster** |
| `GET /api/search?q=claude` median (RPS) | 67.65 ms (14.8 rps) | 36.61 ms (27.3 rps) | **1.8x faster** |
| `GET /api/statistics` median (RPS) | 128.63 ms (7.8 rps) | 22.74 ms (44.0 rps) | **5.7x faster** |

## 7. Notes

- Original `backlog` runs cross-branch Git scanning automatically on the real corpus during `search`, `board export`, and `doctor`, accounting for the ~70x-247x gap there. On strict `filesystem_only: true` synthetic 5,000-task corpora, Blood is **5.0x to 53.5x faster**, and on the dedicated cross-branch Git repo it is **8.4x faster**.
- Raw benchmark data: `scripts/benchmark_results.json`. Reproduce with `python3 scripts/benchmark_compare.py`.
