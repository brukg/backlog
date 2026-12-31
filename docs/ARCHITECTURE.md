# Architecture

`backlog` is a native Blood port of Backlog.md v1.57.4 (`feat/board-rows`) organized into four explicit layers so pure domain logic is statically separated from filesystem, network, process, and terminal I/O.

![Backlog Blood Architecture](diagrams/architecture.excalidraw.svg)

## Layer Breakdown

### 1. Entry Surfaces

- **`src/cli.blood`**: Dispatches all CLI subcommands and options (global `--workspace-project` and `--workspace-file`, `init`, `task`, `draft`, `doc`, `decision`, `milestone`, `board`, `browser`, `search`, `config`, `doctor`, `cleanup`, `overview`, `agents`, `workspace`, `completion`, `instructions`, `mcp`). Automatically launches the interactive TUI when stdin and stdout are TTYs (`std.sys.Stdio.is_tty(0) && std.sys.Stdio.is_tty(1)`) unless `--plain`, `--json`, or `--count` is specified.
- **`src/tui_app.blood`**: Terminal UI matching Backlog.md v1.57.4 (`Board`, split-pane `Tasks + Details`, and standalone `Overview`) built on Blood's `tui` and `terminal` packages. Features the top `Filters` bar (`Search`, `Type`, `Priority`, `Milestone`, `Labels`, plus `Status` on Tasks) with popup pickers, strict 2-way `Tab` toggle between Board and Tasks, status icons (`○`, `◒`, `◆`, `✔`), priority arrows (`↑`, `→`, `↓`), 2D `board_rows` with Up/Down row jumping, `Shift+H` hide/show empty columns, interactive `m` move mode with live `►` ghost preview, read-only `Enter` Task Details popup, `n` new-task composer, `e` edit overlay, `a` archive confirm, `w` questions overlay, `?` help popup, SGR mouse clicks and wheel scrolling, and a single footer bar matching `footer-content.ts`.
- **`src/web_server.blood` & `src/web_ui.blood`**: Non-blocking HTTP/1.1 server built on Blood's `http.Reactor` and `http.ConnHandler` (`std.sys.Poll` event loop). Handles speculative browser preconnect sockets, HTTP/1.1 keep-alive reuse, `HEAD`, CORS preflight, percent-decoding, optimistic concurrency (`409 Conflict`), path traversal rejection (`403 Forbidden`), `PUT /api/config` (`projectName`, `defaultStatus`, `defaultEditor`, `hideEmptyColumns`, `autoOpenBrowser`, `statuses`), workspace routing (`/projects/:key/api/*`), and serves the self-contained single-file SPA matching Backlog.md v1.57.4 (`source.css` light/dark tokens, `BrandMark` and inline SVG icons, collapsible sidebar, `Ctrl+K` search dialog, flush hairline Board with `StatusMark` SVGs and column sort/cleanup menu, collapsible status-grouped List view, unified `Needs feedback` Tasks view, read-first slide-over Task Panel with Expand-to-page, inline hover-framed properties, AC/DoD checkboxes, Q&A, and Edit mode).
- **`src/mcp_server.blood`**: Line-delimited JSON-RPC 2.0 stdio server implementing 49 tools (100% of the original 31 canonical tools and their input schema properties) plus 5 workflow guide resources.

### 2. Pure Core Domain

These modules require zero OS capabilities (`needs` is empty), enforced by the Blood compiler:

- **`src/types.blood`**: Domain structs and enums (`Task`, `AcceptanceCriterion`, `TaskComment`, `TaskQuestion`, `Document`, `Decision`, `Milestone`, `BacklogConfig`, `WorkspaceConfig`, `SearchResult`, `ProjectStats`, `DoctorReport`). `BacklogConfig.board_rows` is typed as `Vec<Vec<str>>`.
- **`src/yaml_fm.blood`**: Backlog.md-compatible YAML frontmatter and `config.yml` parser/serializer, supporting multiline block scalars (`>`, `>-`, `>+`, `|`, `|-`, `|+`), 2D `board_rows` (`parse_board_rows_2d`, `serialize_board_rows_json`, `push_yaml_board_rows`), and `serialize_config_preserving` (keeps comments, blank lines, and unknown top-level keys intact).
- **`src/markdown.blood`**: Task, document, decision, and milestone parser/serializer handling fenced code blocks, structured sections, AC/DoD checklists, comments, `## Questions & answers`, and FNV-1a revision hashes.
- **`src/search.blood`**: Weighted full-text and fuzzy search backed by Blood's `fuzzy.Matcher`.
- **`src/analysis.blood`**: Iterative 3-color DFS cycle detection, `repair_doctor` (`doctor --fix`), explicit-stack transitive dependency graphs (`Depends on` + reverse `Dependents`), `arrange_board_rows`, project statistics, Kanban/milestone board export, `update_readme_board`, Web API JSON serializers, and versioned CLI `--json` envelopes (`schemaVersion: 1`).
- **`src/guidelines.blood`**: Embedded workflow instruction guides, managed agent nudge updater (`AGENTS.md`/`CLAUDE.md`/`GEMINI.md`/Copilot), and bash/zsh/fish completion scripts.

### 3. Capability-Gated Storage & Git

- **`src/store.blood`**: Explicit `needs { std.sys.Fs, std.sys.Clock }`. Project root discovery (`BACKLOG_CWD` or `std.sys.Fs.resolve(".")`), atomic writes (`write_atomic`), exclusive advisory locking (`lock_path`), optimistic concurrency checks (`save_task_checked`), numeric task ID sorting (`TASK-1`, `TASK-2`, ..., `TASK-10`), and full CRUD across tasks, drafts, docs (including `--path` subdirectories), decisions, milestones (including `remove_milestone_with_handling` and `rename_milestone`), and workspaces.
- **`src/git_ops.blood`**: Native zero-subprocess `.git` reader using Blood's `git` package (`git.open`, `git.refs`, `git.object.Store`) to scan `tasks`, `drafts`, `completed`, and `archive/tasks` across active local and remote branches.

### 4. Blood Runtime & First-Party Packages

Everything compiles into one self-contained native binary (~3 MB) linked only to standard OS libraries:

- **`std.sys.Host`**: Capability layers for `Fs`, `Net`, `Poll`, `Clock`, `Process`, `Env`, `Stdio`, and `Tty`.
- **`http`**: Non-blocking event-loop HTTP/1.1 reactor (`http.Reactor`, `http.ConnHandler`, `http.DateCache`).
- **`tui` & `terminal`**: Retained/immediate hybrid terminal UI engine with alt-screen, SGR mouse, focus, and resize handling.
- **`fuzzy`**: Fast subsequence matcher.
- **`git`**: Native Git object and ref reader.

## Key Engineering Guarantees

1. **Compiler-Enforced Purity**: Domain parsers, search, cycle detection, and serializers cannot accidentally touch the filesystem, spawn subprocesses, or read clocks.
2. **Linear Resource Safety**: Sockets (`std.os.Fd`), poll reactors (`http.Reactor`), file locks (`std.sys.Fs.Lock`), and TUI wake channels (`terminal.WakeChannel`) are explicitly released via `defer` and move semantics.
3. **Optimistic Concurrency & Atomic Persistence**: Task mutations write to a temp file and atomically rename under a file lock while checking `expectedRevision`, returning HTTP `409 Conflict` on stale updates.
4. **Zero-Subprocess Hot Paths**: UTC timestamps (`std.sys.Clock.wall()`), file removals (`std.sys.Fs.remove`), atomic writes, locking, and cross-branch Git scanning avoid shelling out.
