# Backlog.md (Blood Port)

A native [Blood](https://github.com/blood-lang/blood) implementation of **Backlog.md v1.57.4** (`feat/board-rows`), delivering CLI, interactive TUI, non-blocking HTTP/1.1 browser UI, and MCP stdio server parity in a single ~3.1 MB native binary with zero runtime dependencies.

![Backlog Blood Architecture](docs/diagrams/architecture.excalidraw.svg)

## Why Blood: Measured & Engineering Improvements

Measured head-to-head against the original compiled TypeScript + Bun binary (`v1.57.4`, `121.3 MB`) on the real `Backlog.md` corpus (244 active tasks, 585 completed tasks, 4 docs, 1 decision, 15 drafts, 3 active milestones). Raw data lives in [scripts/benchmark_results.json](scripts/benchmark_results.json) and full breakdowns in [BENCHMARK_REPORT.md](BENCHMARK_REPORT.md).

### Performance & Footprint

| Metric | Original (Bun/TS) | Blood (`backlog`) | Advantage |
| --- | ---: | ---: | ---: |
| Binary size | 121.3 MB | 3.1 MB | **39.3x smaller** |
| Cold startup (`--version`) | 25.31 ms | 0.76 ms | **33.3x faster** |
| Cold startup (`--help`) | 26.64 ms | 0.70 ms | **38.1x faster** |
| Peak RSS: `task list --plain` | 143.5 MB | 20.0 MB | **7.2x less RAM** |
| Peak RSS: `search claude --plain` | 184.1 MB | 15.5 MB | **11.8x less RAM** |
| Peak RSS: `browser` server | 451.9 MB | 23.2 MB | **19.5x less RAM** |
| Web server ready time | 2,291.08 ms | 41.73 ms | **54.9x faster** |
| Real corpus `task list --plain` | 260.24 ms | 39.34 ms | **6.6x faster** |
| Real corpus `task view 200 --plain` | 293.43 ms | 28.90 ms | **10.2x faster** |
| Real corpus `search claude --plain` | 2,413.19 ms | 34.74 ms | **69.5x faster** |
| Real corpus `board export --force` | 2,303.18 ms | 10.44 ms | **220.6x faster** |
| Real corpus `doctor` | 2,621.72 ms | 10.62 ms | **246.9x faster** |
| Real corpus `doc list --plain` | 36.93 ms | 0.86 ms | **42.9x faster** |
| Real corpus `config list` | 35.40 ms | 0.88 ms | **40.2x faster** |
| 5,000 synthetic `doctor` | 2,361.43 ms | 44.14 ms | **53.5x faster** |
| Cross-branch Git load | 61.98 ms | 7.38 ms | **8.4x faster** |
| Web `GET /api/tasks` (median / RPS) | 69.57 ms (14.4 rps) | 22.30 ms (44.8 rps) | **3.1x faster** |

### Language & Architectural Improvements

- **Static capability isolation (`needs { ... }`)**: Core modules (`types`, `yaml_fm`, `markdown`, `search`, `analysis`, `guidelines`) require zero OS capabilities. The compiler guarantees they cannot touch the filesystem, network, clock, or spawn processes.
- **Linear resource safety**: Sockets (`std.os.Fd`), poll reactors (`http.Reactor`), file locks (`std.sys.Fs.Lock`), and TUI wake channels (`terminal.WakeChannel`) are explicitly consumed and released on every exit path via `defer`.
- **Compile-time checked error sets (`fails { ... }`)**: All fallible I/O, JSON decoding, and store operations declare their exact error types explicitly.
- **Zero-subprocess native primitives**: Uses `std.sys.Clock.wall()` for UTC timestamps, `std.sys.Fs.write_atomic` and `lock_path` for safe concurrent persistence, `git` for direct `.git` object/ref scanning, `fuzzy` for subsequence search, `tui`/`terminal` for the interactive TUI, and `http.Reactor` (`std.sys.Poll`) for non-blocking HTTP/1.1 serving.
- **Single self-contained binary**: No Node.js, Bun, or runtime dependency needed to ship or run.

## Feature Parity Overview

- **CLI**: Full command surface (`init`, `task`, `draft`, `doc`, `decision`, `milestone`, `board`, `browser`, `search`, `config`, `doctor`, `cleanup`, `overview`, `agents`, `workspace`, `completion`, `instructions`, `mcp`), versioned `schemaVersion: 1` `--json` envelopes, no-args welcome banner, interactive TTY auto-launch (matching original `backlog`), numeric task ID sorting, and 2D `boardRows` config support.
- **Interactive TUI (`src/tui_app.blood`)**: Top `Filters` bar (`Search`, `Type`, `Priority`, `Milestone`, `Labels`, plus `Status` on Tasks) with popup pickers, strict 2-way `Tab` toggle between Kanban **Board** (2D `board_rows` with Up/Down row jumping, `Shift+H` hide/show empty columns, `○`/`◒`/`◆`/`✔` status icons, interactive `m` move mode with live `►` preview, read-only `Enter` Task Details popup, `n` new-task composer, `e` edit overlay, `a` archive confirm, `?` help popup) and **40/60 split-pane Tasks + Details** (sectioned ordering, `↑`/`→`/`↓` priority arrows, `w` questions overlay), standalone 2x2 **Overview**, SGR mouse clicks and wheel scrolling, and exact single footer bar matching original `footer-content.ts`.
- **Web UI & REST API (`src/web_server.blood`, `src/web_ui.blood`)**: Non-blocking `http.Reactor` HTTP/1.1 server safe under speculative browser preconnect sockets and keep-alive reuse, 40+ routes with `409 Conflict` optimistic concurrency, `403` path-traversal rejection, `PUT /api/config` (`projectName`, `defaultStatus`, `defaultEditor`, `hideEmptyColumns`, `autoOpenBrowser`, `statuses`), workspace routing (`/projects/:key/api/*`), and a self-contained SPA matching Backlog.md v1.57.4 (`source.css` light/dark tokens, `BrandMark` and inline SVG icons, collapsible sidebar, `Ctrl+K` search dialog, flush hairline Board with `StatusMark` SVGs and column sort/cleanup menu, collapsible status-grouped List view, unified `Needs feedback` Tasks view, read-first slide-over Task Panel with Expand-to-page, inline hover-framed properties, AC/DoD checkboxes, Q&A, and Edit mode).
- **MCP Stdio Server (`src/mcp_server.blood`)**: 49 tools (all 31 canonical original tools with 0 missing input schema properties) and 5 workflow guide resources.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for module-level details.

## Project Structure

```text
.
├── package.blood                 # Blood package manifest and first-party deps
├── package.lock                  # Locked dependency graph
├── backlog                       # Compiled release binary (gitignored)
├── README.md                     # Project overview, benchmarks, and usage
├── BENCHMARK_REPORT.md           # Detailed benchmark and parity report
├── AGENTS.md                     # Coding and verification instructions
├── docs/
│   ├── ARCHITECTURE.md           # Layered architecture and guarantees
│   └── diagrams/
│       ├── architecture.excalidraw.md
│       └── architecture.excalidraw.svg
├── src/
│   ├── main.blood                # Entry point
│   ├── types.blood               # Domain structs and enums
│   ├── yaml_fm.blood             # Comment-preserving YAML + 2D board_rows
│   ├── markdown.blood            # Task/doc/decision/milestone parser & writer
│   ├── store.blood               # Filesystem CRUD, locking, OCC, ID sort
│   ├── search.blood              # Weighted full-text + fuzzy search
│   ├── analysis.blood            # Cycles, dep graph, stats, JSON v1, board export
│   ├── git_ops.blood             # Zero-subprocess .git branch scanner
│   ├── guidelines.blood          # Workflow guides and shell completions
│   ├── cli.blood                 # CLI dispatcher and TTY auto-TUI
│   ├── tui_app.blood             # Interactive TUI (Board, Split Tasks, Overview)
│   ├── web_server.blood          # Non-blocking http.Reactor REST API
│   ├── web_ui.blood              # Embedded v1.57.4-style SPA
│   ├── mcp_server.blood          # JSON-RPC 2.0 MCP stdio server (49 tools)
│   └── *_tests.blood             # Unit test suites (git, markdown, mcp, store, tui, web)
├── packaging/
│   ├── nfpm.yaml                 # deb/rpm/archlinux/apk package spec
│   └── build-packages.sh         # Reproducible Linux package builder
└── scripts/
    ├── verify_e2e.py             # CLI, PTY TUI, HTTP preconnect/keep-alive, MCP E2E
    ├── verify_diff.py            # Head-to-head differential parity vs original backlog
    ├── verify_live.py            # Real Google Chrome DOM/CDP + PTY mouse/scroll + 2D board_rows
    ├── benchmark_compare.py      # Reproducible benchmark suite
    └── benchmark_results.json    # Raw benchmark measurements
```

## Build & Verify

```bash
# Type-check and run unit tests (9/9)
blood check && blood test

# Build release binary
blood build --release --opt 3 --lto thin -o backlog

# Run E2E, differential parity, and real Chrome/PTY live suites
python3 scripts/verify_e2e.py
python3 scripts/verify_diff.py
python3 scripts/verify_live.py

# Reproduce benchmarks (optional env overrides: BACKLOG_BIN, BACKLOG_ORIG_BIN, BACKLOG_CORPUS_DIR)
python3 scripts/benchmark_compare.py
```

## Install

Download the package for your distro from [GitHub Releases](https://github.com/brukg/backlog/releases). Each package installs `/usr/bin/backlog` plus bash, zsh, and fish shell completions.

```bash
# Debian / Ubuntu
sudo apt install ./backlog_0.1.0_amd64.deb

# Fedora / RHEL / openSUSE
sudo dnf install ./backlog-0.1.0-1.x86_64.rpm

# Arch Linux
sudo pacman -U ./backlog-0.1.0-1-x86_64.pkg.tar.zst

# Alpine Linux
sudo apk add --allow-untrusted ./backlog_0.1.0_x86_64.apk
```

To build all four packages locally (requires `nfpm`):

```bash
./packaging/build-packages.sh
```

## Quick Usage

```bash
backlog                      # Welcome banner
backlog init "My Project"    # Initialize backlog/ project
backlog board                # Interactive Kanban TUI (2D board_rows + mouse)
backlog task list            # Interactive task viewer in TTY (or plain when piped)
backlog task list --json     # Versioned schemaVersion:1 JSON output
backlog browser              # Non-blocking Web UI server on http://127.0.0.1:6420
backlog mcp start            # MCP stdio server (49 tools)
```
