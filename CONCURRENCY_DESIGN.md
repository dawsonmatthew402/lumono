# Lumono Concurrency and GC Design

Status: **design draft; no thread/async syntax or runtime implementation yet**.

## Current Runtime Constraints

The current execution model is single-threaded and intentionally simple:

- The full Windows x64 runtime uses global GC state (`rt_gc_heads`, heap pointers, thresholds) and a conservative scan from the current native stack pointer to the entry-recorded `STACK_TOP`.
- The global variable root table (`GCROOTS`) is generated per program and assumes one mutator stack.
- Lists, maps, closures, class instances, and bound methods are GC-managed; strings and object headers are not atomics.
- The compiler and `runtime.lum` are self-hosted; any runtime change must preserve the Windows x64 self-host fixed point.
- Phase-1 backends (Windows x86, Linux/Android ARM64) have separate allocators and GC helpers; semantic parity must be established before exposing an API across targets.

Therefore threads must not simply share the existing heap and global GC roots.

## Recommended First Model: Isolated Worker Heaps

Phase 1 uses OS threads with one runtime context and one GC heap per worker thread. Workers do not share GC-managed objects.

### Ownership Rules

1. Every GC object belongs to exactly one worker heap.
2. A worker may read and mutate only objects in its own heap.
3. Crossing a worker boundary copies a value into the receiver heap:
   - scalar values (`int`, `bool`) copy by value;
   - strings copy by value;
   - lists, maps, closures, class instances, and bound methods are deep-copied or serialized/deserialized; sharing is forbidden;
   - closures capture values from the sender heap and are recreated in the receiver heap.
4. Messages and future results are immutable while in transit. A mutable result is copied again when received.
5. Cycles within one heap remain legal; cycles across heaps are rejected at transfer time.

This removes concurrent mark-sweep from the first implementation: each heap's GC runs only while its owning thread is stopped at a GC point, and roots are local to that thread.

### Thread Runtime Context

Each worker entry allocates a thread-local context containing:

- `heap_base`, `heap_ptr`, `heap_end`;
- `gc_heads`, `gc_threshold`, `gc_live_bytes`;
- `stack_low`, `stack_high` (recorded at worker entry/exit);
- `roots` table for the worker's globals;
- a pointer to the worker's shared queue handle (outside the GC heap);
- an allocation/GC error marker.

Runtime built-ins operate on the current thread context, never on global mutable state. The main thread creates the primary context; worker startup installs a new context before allocating any Lumono value.

### Futures and Scheduling

The first API should be runtime built-ins rather than syntax, so parser and compiler changes stay small:

- `spawn(closure, args...) -> Future` schedules a closure on a worker; arguments are copied into the worker heap.
- `await(future) -> value` returns a copied result when ready; a worker may block or cooperatively yield, while the main thread must not block the only scheduler thread.
- Future state: `pending`, `ready`, `failed`; the value uses the existing dynamic `Result`/`Error` shape.
- Worker pool: bounded, FIFO task queue; cancellation is best-effort before start and explicit cooperative checks later.
- No shared-memory mutation and no shared synchronization objects in phase 1. A worker that needs another task's data receives a copy through a future/message.

This gives deterministic ownership and testable semantics while leaving language syntax (`async`, channels, shared cells) for a later phase.

## GC and Root Safety

### Phase 1: Isolated Heaps

- Each worker has its own root table and conservative stack scan bounds.
- Shared scheduler/future metadata lives outside the GC heap and is protected by a runtime lock/atomic primitives; it contains no GC object pointers except ownership handles that are explicitly copied/cleared at the boundary.
- A worker runs GC only when it reaches a known safe point: explicit `gc()`, allocation threshold, or a runtime call that does not hold raw object pointers across allocation.
- A future result is stored in a transport buffer owned by the scheduler, not as a raw pointer into a worker heap. `await` copies it into the caller heap before exposing a Lumono value.
- Tests must stress: worker-local GC with live lists/maps/closures/classes, future result transfer, message deep copies, and heap cleanup after worker exit.

### Phase 2: Shared Heap (Only After Phase 1)

If shared mutable objects are required later, the runtime needs a different contract:

- per-thread `ThreadContext` registered in a global thread list;
- safepoint polls at loop back-edges and allocation calls;
- stop-the-world GC triggered only at safepoints, with all mutator threads parked;
- conservative stack scanning for every registered `stack_low`/`stack_high` while threads are parked;
- atomic allocation or per-thread allocation buffers with a global heap lock;
- write/read barriers if a moving collector is introduced;
- atomics, locks, and condition variables as explicit runtime primitives;
- memory-model documentation and race-detection tests before syntax is exposed.

This phase is explicitly out of scope until the isolated model has tests and target parity.

## Target Plan

1. Prototype thread context and isolated GC on Windows x64 only; keep the default single-threaded fixed point unchanged.
2. Add `spawn`/`await` built-ins and future objects with runtime tests on Windows x64.
3. Port the runtime primitives and scheduler to Windows x86, Linux x64, and Android/Linux ARM64 when their GC parity is ready.
4. Keep the Python interpreter single-threaded; scripts using concurrency remain compiled-only until interpreter parity exists.
5. Re-run the full regression suite, examples/templates, documentation language check, and Windows x64 self-host fixed point after every runtime increment.

## Non-Goals for the First Slice

- Shared mutable GC objects, lock-free lists/maps, parallel GC, work stealing, cancellation of arbitrary code, and `async`/`await` syntax.
- Guaranteeing deterministic `print` interleaving; only future completion semantics and per-worker heap isolation are deterministic contracts.

## Phase-1 Decisions (Resolved Task 55; replaces Open Questions)

All error codes follow the existing dotted namespace convention (`io.not_found`, `module_cache.corrupt`) and use `lib/result.lum`'s dynamic `Result`/`Error` shape (`ok(value)`, `err(code, message)` with `Error.code`/`Error.message`). No exceptions are added to the language.

1. **Worker creation failures and runtime panics without exceptions**: pool startup/worker creation failure, queue overflow, and worker runtime panics never throw. `spawn` returns a `Future` (uniform return type); if enqueueing or worker startup failed, that `Future` is immediately `failed` with `concurrency.spawn_failed` (thread creation/start failure) or `concurrency.queue_full` (bounded queue of 1024 pending tasks full). `await(f)` returns `err(code, message)`. A Lumono runtime fatal trap inside a worker (index out of range, div-by-zero, unknown method, etc.) must not call process-exiting `rt_die`/`__exit`: worker entry installs a thread-local trap landing pad in `ThreadContext` (saving `trap_rsp`/`trap_rip` around the closure call, implemented in emitted x64 without a CRT). Trap entry restores `rsp` to the pad, marks the task's Future `failed` with code `concurrency.worker_panic` and message `<original runtime code>: <detail>` copied into the transport buffer, tears down/abandons only that task's partial heap objects at the next worker-context reset, and returns the worker thread to the pool idle loop. Phase-1 messages expose per-worker error capture via this trap pad; a debug-mode config flag `concurrency.strict_abort` may instead fail-stop during bring-up tests only.
2. **`await` scheduling and pool-starvation rule**: the pool has `N = clamp(logical_cpu_count, 1, 8)` non-preemptible worker threads by default (`N` fixed for pool lifetime; configured via an optional `concurrency_init(threads, queue_cap)` builtin before first `spawn`). The main thread's `await(f)` blocks on the Future's Win32 manual-reset completion event (`CreateEventA` + `WaitForSingleObject`) — a per-Future event, so no busy-polling and no shared condition-variable convoy. **Phase-1 sound starvation-freedom rule: blocking `await` inside a worker task is rejected** — calling `await` on a pool worker thread returns `err("concurrency.await_in_worker", "await from worker requires phase-2 scheduler")` immediately without blocking. Therefore worker threads never block on other tasks, deadlock cycles of tasks waiting on queued tasks are structurally impossible, and the main thread can never starve a worker it is waiting on (main is not a pool worker). Multi-stage task graphs in phase 1 are composed by the main thread (`await` handles in dependency order). Phase 2 may replace worker-side rejection with non-blocking continuation/yield scheduling once a cooperative scheduler loop exists; that change is opt-in and does not change phase-1 code.
3. **Maximum message size and cycles**: serialized transport payload (arguments into a worker and results/errors back out) is capped at **16 MiB** (`16777216` bytes) of canonical value encoding (tagged length-prefixed binary encoding outside the GC heap). Exceeding the cap returns `err("concurrency.message_too_large", ...)` — at `spawn` time this produces an immediately `failed` Future with `concurrency.message_too_large` (so `spawn` still returns a `Future`); at result-return time it marks the Future `failed` with `concurrency.message_too_large`. **Intra-heap reference cycles are legal** in Lumono (lists/maps/classes can be cyclic), so the serializer uses a bounded **reference back-table**: each heap object visited is assigned an integer ID; on revisiting an already-on-path object the serializer emits a back-reference index rather than recursing infinitely, and the deserializer reconstructs cycles inside the receiving worker's own heap (using a pre-allocated object table indexed by ID before populating fields). Thus cyclic values are supported without infinite recursion and never produce cross-heap pointers; there is no `concurrency.cyclic_message` error for ordinary in-heap cycles. A back-table size exceeding the message byte cap (or >1,000,000 distinct objects per message) fails with `concurrency.message_too_large`. Malformed transport bytes or a back-reference ID outside the table fail safely with `err("concurrency.bad_message", ...)` on receive and drop the poisoned transport buffer.
4. **Future rooting and lifetime while pending**: Future identity lives outside any GC heap in a scheduler-owned global handle table protected by a single Win32 critical section (`SRWLOCK` or `CRITICAL_SECTION` from kernel32, no GC pointers inside). A Future handle is `{id, state, event_handle, transport_buf, transport_len, refcount}`. The scheduler holds one strong reference from enqueue until the worker publishes `ready`/`failed` and signals `event_handle`; the caller's GC-visible `Future` wrapper holds only an opaque integer `handle_id` (plus GC-rooted wrapper slot) and never a raw pointer into a worker heap. On `await` (or handle GC finalization/drop), lookup validates `handle_id` under the lock, removes the handle from the table when completed (single-consume semantics: a second `await` on the same Future after its result transport buffer was freed returns `err("concurrency.invalid_future", ...)` — or keep completed transport buffer refcounted so repeated `await` returns a fresh copy; **chosen rule: completed transport buffer is immutable and refcounted**, so repeated `await` on a completed Future is idempotent and returns an independent decoded copy each time; handle entry is freed when all wrapper references and the scheduler reference drop). Worker heaps are reclaimed/reset only after the serialized result bytes are written to the scheduler-owned transport buffer and the worker has no remaining pointer into caller memory. All critical-section holds are short (map insert/erase/state flip only, never held across deep copy or `WaitForSingleObject`).
5. **Closure capture and `var` mutation semantics**: `spawn(closure, args...)` performs a **snapshot deep copy at spawn call time in the sender thread** of the closure's captured environment values and explicit arguments, serialized into the transport buffer *before* `spawn` returns. Rebinding a captured `var` in the sender after `spawn` returns does not affect the already-queued worker copy, and worker mutations of its own copy never write back into the sender's variable. Any GC references inside the closure's code/function body reference immutable program code and (by deep-copy rule) captured class/list/map values are duplicated per worker heap. **Intentional alias-loss semantics (documented, not an error)**: two captures that aliased the same mutable object in the sender (or a capture and a separate argument that aliased it) are duplicated by value during serialization **unless** they lie within one serialization graph — **chosen rule: one graph with reference back-table preserves intra-message sharing and cycles** (using the ID back-table from decision 3, aliases *within* a single `spawn` message are preserved in the worker's copy), while **all sharing with the sender heap is intentionally severed** (no cross-heap pointer survives). No error or warning is emitted for alias loss with respect to the sender; aliasing back to sender variables is impossible by construction (there is no shared mutable reference). Closures that capture process-global mutable runtime state (e.g. mutable module globals via global variable slots `G*`) are **rejected in phase 1** at `spawn` time with a `failed` Future `err("concurrency.global_capture", ...)` unless the global is read-only/constant-folded; closure-captured locals are copied as values.

## Implementation Blocker Evidence (Verified Task 55)

Isolated worker heaps are sound on paper, but cannot be implemented safely on the current runtime/ABI without refactoring global GC and root state. Verified on disk:

- **Process-global allocator/GC state in `runtime.lum`**: `rt_gc_alloced` (`runtime.lum:520`), `rt_gc_limit` (`runtime.lum:523`), and free-list head array `rt_gc_heads` (`runtime.lum:524`, built by `rt_make_heads()`). `rt_alloc` (`runtime.lum:685`) performs non-atomic threshold check `if rt_gc_alloced + total > rt_gc_limit { rt_gc_run() }` (`runtime.lum:689`) and non-atomic increment `rt_gc_alloced = rt_gc_alloced + total` (`runtime.lum:690`). `rt_gc_run()` (`runtime.lum:540`) marks and sweeps global heap/free lists with no lock or thread list. Two OS threads calling the current allocator concurrently would race on free lists and corrupt mark bits or double-allocate blocks.
- **Single fixed stack top and single global root table in full Windows x64 codegen (`lumoc.lum` `emit_runtime`, starting line 3441)**: `__stack_top` loads fixed label `STACK_TOP` (`lumoc.lum:2634-2635`, emitted at `lumoc.lum:3920`); `__gc_roots_ptr` loads fixed label `GCROOTS` (`lumoc.lum:2640-2641`), emitted at `lumoc.lum:3930-3933` iterating `g_globals` with global slots `G<name>` at `lumoc.lum:3923-3927` and root count derived from `(len(g_globals) << 1) | 1` at `lumoc.lum:2642-2643`. Conservative stack scanning therefore assumes exactly one mutator stack (`STACK_TOP` down to current `RSP`) and one process-wide global root array. Worker threads have their own stacks, their own live register/stack roots, and (in the isolated model) their own heap's global/root slots — the current emitted scanner cannot see them and scanning a worker stack against main-thread `STACK_TOP` would scan unmapped memory or miss worker roots (use-after-free).
- **Bare-metal Windows runtime (no CRT `setjmp`/`errno` TLS)**: runtime traps terminate via `rt_die`/`__exit`, and runtime string/object headers are plain unprotected byte/word fields (`CONCURRENCY_DESIGN.md` Ownership rule 1). Any thread-aware trap handling needs explicit per-thread landing pads and heap pointers.
- **Why a minimal runtime slice cannot land silently today**: replacing global `rt_gc_*` references with `current_thread_ctx()->gc_*` and `STACK_TOP`/`GCROOTS` references with per-context fields changes emitted runtime bytes for every default user program and shifts the self-host fixed point. That is an architectural runtime ABI migration, not a safe local slice under the "default executable behavior/bytes unchanged" increment rule.
- **Minimal next implementation slice (planned, gated separately)**: (1) introduce an explicit `RtContext` structure in `emit_runtime` and `runtime.lum` (fields: `heap_start`, `heap_ptr`, `heap_end`, `gc_heads`, `gc_alloced`, `gc_limit`, `stack_low`, `stack_top`, `roots_ptr`, `roots_len`, `trap_rsp`, `trap_rip`, `is_worker`); main thread initializes `RtContext` once at startup; rewrite alloc/GC helpers to read context slots from a dedicated register or TLS slot with **single-threaded layout and behavior parity proven by tests** (FP size/SHA change explicitly logged with lead sign-off as an intentional runtime ABI change); (2) add Windows x64 OS thread creation (`CreateThread` via PEB/IAT or import descriptor) + per-worker `RtContext` + local conservative stack scan on a pure `int`-only worker prototype (no `spawn` builtin yet); (3) add scheduler-owned Future handle table + transport serializer with the 5 decisions above behind `__os_spawn`/`__os_await` runtime intrinsics (library-level `lib/concurrency.lum` wrapper first, no new syntax). Only after those three gates pass should cross-target phase-1 backends be considered.

## Acceptance Gate for P2-1 Implementation

- Isolated worker GC stress tests pass under repeated runs.
- Message transfer tests prove no cross-heap pointer survives a copy.
- Future ready/failed/cancelled states are observable and leak-free.
- Single-threaded behavior, all existing tests, and the Windows x64 self-host fixed point remain unchanged.

See `ROADMAP.md`, `SEMANTICS.md`, `TECHNICAL_DEBT.md`, and `runtime.lum` for the current single-threaded implementation.

### RtContext Layout and Step-1 Emission Patch Plan (Task 61 — design only, non-perturbing boundary)

No `RtContext` machine-code change is landed inside `emit_runtime` in this increment. Reason: every current runtime helper reads fixed global labels (`HEAP_PTR`, `HEAP_END`, `HEAP_START`, `GCROOTS`, `STACK_TOP`), so replacing any global load with a context-pointer load changes emitted runtime bytes for **all** user executables (violating default no-flag byte-identity) and moves the self-host fixed point for an untested threading ABI. Emitting dead/unused `RtContext` scaffolding into every default binary just to claim a slice would also bloat default executables without delivering a runnable thread context — explicitly rejected. Instead, the exact step-1 patch contract is recorded here so a future approved ABI migration is mechanical and reviewable:

**`RtContext` byte layout (Windows x64, 8-byte fields, total 128 bytes, allocated from non-GC OS pages or a fixed non-GC arena outside `HEAP_START..HEAP_END`):**

| Offset | Field | Replaces today (verified on current files) |
|---|---|---|
| `0` | `heap_start` | fixed `HEAP_START` label (`lumoc.lum` `set_label("HEAP_START")` at line 3918) |
| `8` | `heap_ptr` | fixed `HEAP_PTR` load intrinsic `__heap_ptr` (`lumoc.lum:2638-2639`) and `RT_ALLOC` bump pointer (`RT_ALLOC` label line 3539, `RT_ALLOC_WRITE` line 3586) |
| `16` | `heap_end` | fixed `HEAP_END` label (`lumoc.lum:3916`) and `RT_ALLOC_SIZE_OK`/`RT_ALLOC_GROW` bound checks (labels lines 3547/3554) |
| `24` | `gc_heads` | `rt_gc_heads` free-list array (`runtime.lum:524`) in interpreter-linked helpers |
| `32` | `gc_alloced` | `rt_gc_alloced` counter (`runtime.lum:520`, non-atomic read/write in `rt_alloc` lines 689–690) |
| `40` | `gc_limit` | `rt_gc_limit` threshold (`runtime.lum:523`) |
| `48` | `stack_low` | worker lower stack bound (main = captured current `RSP` baseline at startup; replaces single fixed low bound) |
| `56` | `stack_top` | `STACK_TOP` label (`lumoc.lum:3920`, intrinsic `__stack_top` lines 2634–2635) |
| `64` | `roots_ptr` | `GCROOTS` label (`lumoc.lum:3930-3933`, intrinsic `__gc_roots_ptr` lines 2640–2641) |
| `72` | `roots_len` | encoded `(len(g_globals) << 1) | 1` root count (`lumoc.lum:2642-2643`) |
| `80` | `trap_rsp` | new per-thread trap landing stack pointer (null = no active pad on main) |
| `88` | `trap_rip` | new per-thread trap landing code pointer |
| `96` | `is_worker` | `0` main, `1` pool worker (selects non-exiting trap path vs `rt_die` process exit) |
| `104` | `heap_block_cur` | current arena cursor mirroring `RT_ALLOC_GROW` arena state (labels `RT_HEAP_INIT` line 3515, `RT_ALLOC_GROWN` line 3576) |
| `112` | `gc_running` | reentrancy guard for `rt_gc_run` (`runtime.lum:540`) during nested allocation in GC hooks |
| `120` | `self_ptr` | self pointer (enables context recovery from a single register or TLS slot) |

**Step-1 mechanical patch sequence (must be run as its own explicitly approved ABI/FP increment):**
1. Reserve one callee-saved or dedicated thread-context pointer slot in emitted runtime helpers (candidate: `R15` or Windows TEB TLS slot read via `gs:[0x58 + 8*idx]` — `R15` is simpler on bare-metal x64 but must be preserved by every helper that currently uses `r15`, e.g. `RT_READFILE` saves `r12`/`r13`/`r14`/`rbx` at lines 3810–3813 — audit `RT_ALLOC`/`RT_ALLOC_GROW` register usage before choosing `R15` vs TEB TLS).
2. At entry (`RT_HEAP_INIT` line 3515 before `RT_INIT_DONE` line 3535) allocate the 128-byte main `RtContext` from static non-GC `.data` space, initialize all fields from current `HEAP_*`/`GCROOTS`/`STACK_TOP` labels and `RSP`, and install the context pointer in the chosen register/TLS slot.
3. Replace fixed `HEAP_PTR`/`HEAP_END` reads/writes inside `RT_ALLOC` (line 3539) and `RT_ALLOC_GROW`/`RT_ALLOC_GROWN` (lines 3554/3576) with context-field loads/stores, and route GC root/stack scans through `ctx->roots_ptr`, `ctx->roots_len`, `ctx->stack_low`, `ctx->stack_top` with **main-thread values identical to today's fixed labels** (main `stack_low` = exact low stack bound used by current GC so main scan set is unchanged).
4. Gate verification for step 1: (a) run full 4 gates (GC stress tests catch root-range drift immediately); (b) explicitly accept and record the new fixed-point size/SHA as an intentional runtime ABI version change (never claim byte-identical FP preservation across step 1); (c) run 200-run self-compile loop on default `lumoc.exe` to verify deterministic self-host. Only after step 1 passes may isolated worker `CreateThread` contexts and `spawn`/`await` transport (per the 5 Phase-1 Decisions above) be built.

## Non-Perturbing Cooperative Model Library (`lib/coop_future.lum`, Task 74 — not OS threads)

`lib/coop_future.lum` (`CoopPool` / `CoopFuture`) is a pure-Lumono **phase-0 cooperative** scheduler and Future-state helper added so Future lifecycle and `concurrency.queue_full` / `concurrency.not_ready` / `concurrency.await_in_worker` error semantics are testable on a single thread today. It deliberately borrows the phase-1 `concurrency.*` error codes and `in_worker` await guard, but differs from phase-1 OS-thread isolated-heap design in three explicit ways: (1) tasks run sequentially on the calling thread with no OS worker threads; (2) closures run in the same GC heap with ordinary snapshot-captured references (no deep-copy transport or message cap serializer); and (3) main-thread `await_task` cooperatively pumps `run_next()` on that single thread rather than blocking a Win32 event. Therefore Task 74 **does not close P2-1** OS-thread concurrency: `RtContext` per-thread GC/roots migration (`RtContext Layout and Step-1 Emission Patch Plan` above) still requires explicit approval to change default runtime emission bytes.
