# Multiquine (`mqc`)

A **general $O(N)$ Multiquine DSL compiler**, a **verified 5-way Pentaquine** running live in WebAssembly inside your browser, an **extended 7-way Heptaquine** (including a 33-line `recordlang` esolang), and an honest audit of all **9,502 languages** from [Blood Ouroboros](https://github.com/ghuntley/blood-ouroboros).

- **Live 3D Pentagram & In-Browser Wasm Visualiser:** [https://labs.ghuntley.com/art/multiquine/](https://labs.ghuntley.com/art/multiquine/)
- **Blood Ouroboros (9,502-Language Quine Relay):** [https://labs.ghuntley.com/art/quine/](https://labs.ghuntley.com/art/quine/)
- **Inspiration & Challenge:** David Madore's [multiquine definition](http://www.madore.org/~david/computers/quine.html), Rijnard van Tonder's [`rvantonder/pentaquine`](https://github.com/rvantonder/pentaquine) & [challenge post](https://x.com/rvtond/status/2138641195903619506), and Yusuke Endoh's [`mame/quine-relay`](https://github.com/mame/quine-relay).

## Why a General DSL (`mqc`)?

In a classic hand-crafted multiquine (like the 2013 `pentaquine`), each of the $N$ programs contains $N$ separate emitter functions — so total source size grows as **$\Theta(N^2)$**.

`mqc` solves the scaling problem programmatically in **$\Theta(N)$**:

1. Every compiled $N$-way multiquine shares **one single pure-ASCII payload string `P`** matching `^[0-9a-z:,]+$` — zero quotes, zero backslashes, zero newlines.
2. `P` holds comma-separated records:
   ```text
   id:prefix_hex:suffix_hex:body_hex
   ```
3. Every program $L_j$ is simply `prefix_j + P + suffix_j + body_j`.
4. Each language's `.mq` spec defines an **$O(1)$-size `universal_body`** (independent of $N$!) that reads a short target selector (`argv[1]` or short `stdin` line, defaulting to itself for pure self-quine mode), finds the matching record inside `P`, hex-decodes the three fields, and prints `dec(prefix_hex) + P + dec(suffix_hex) + dec(body_hex)`.

No cheating: no full source passed as arguments, no file reads, no network access, no `argv[0]` self-reading.

## Verified Results (Wasmer `7.6.0`, Strictly Offline)

### 1. Core 5-Way Pentaquine (`K_5` — Live in Browser via Wasm)
Languages: **Lua**, **JavaScript (QuickJS)**, **Ruby**, **PHP**, **Python** (`argv[1]` selector; empty arg = pure self-quine).

| Check | Result |
| --- | --- |
| Shared payload `P` | `2,493` bytes (`^[0-9a-z:,]+$`) |
| Total `K_5` size (`5` files) | `13,696` bytes (`2,739` B/lang avg) |
| Pure self-quines (no arg) | **5 / 5 PASSED** |
| Direct `K_5` directed edges | **25 / 25 PASSED** (byte-exact SHA-256) |
| Two-hop oracle checks ($5 \times 25$) | **125 / 125 PASSED** (byte-exact SHA-256) |
| Live chained Eulerian circuit (`26` vertices) | **25 / 25 PASSED** |

### 2. Extended 7-Way Heptaquine (`K_7`)
Adds **`pyon`** and **`recordlang`** — where `recordlang` implements a pure $O(1)$ high-nibble-routed hex decoder and `\1`-backreference ID matcher using only Record's 4 instructions (`D`, `CO`, `R`, `RE`).

- Shared payload `P`: `11,459` bytes (`85,916` bytes total across `7` files)
- Self-quines: **7 / 7 PASSED**
- Direct `K_7` directed edges: **49 / 49 PASSED**
- Live chained Eulerian circuit (`50` vertices): **49 / 49 PASSED**

### 3. Scaled 13-Way Multiquine (`K_13` — All Verified Capable Languages from the 9,502 Corpus!)
Expands `mqc` across **13 distinct, genuinely selector-capable languages** (`lua`, `js`, `rb`, `php`, `py`, **`janet`**, **`c`**, **`cpp`**, `pyon`, `recordlang`, **`arble77027`**, **`rprogn`**, **`smurf`**):
- Shared pure-ASCII payload `P`: **`36,271` bytes** (`489,605` bytes total across all `13` files, `37,661.9` B/lang avg)
- **Standalone Wasm additions (`mqc/standalone_verify.py`, Wasmer `7.6.0`):**
  - `janet` (`janet.wasm`, `selector_mode = "env"`, `stdin_program = true`) — `K_6` w/ core 5 passed **`6/6` self-quines, `36/36` direct edges, `36/36` chained Eulerian circuit**
  - `c` (C11, `clang.wasm` + `wasm-ld.wasm`, `413 ms` compile) & `cpp` (C++17, `604 ms` compile) — combined `K_8` passed **`8/8` self-quines, `6/6` `L_i ↔ lua`, `9/9` direct `K_3` edges across `{janet, c, cpp}`**
- **Corpus-hosted esolang additions (`mqc/scale_corpus.py`, Wasmer `7.6.0`):**
  - `arble77027` (ARBLE, `qjs`), `rprogn` (RProgn stack machine, `lua`), and `smurf` (10-command string machine `" + h t q i o p g x` with 8×-unrolled branchless byte decoder, `qjs`) — `K_4` w/ `lua` passed **`4/4` self-quines + `16/16` direct edges = `20/20` byte-exact SHA-256**

### 4. Honest 9,502-Language Blood Ouroboros Audit
Not every language/runner in a 9,502-language quine relay can act as a full $K_N$ multiquine node — most esolang runners consume all of `stdin` as program source with no separate selector channel, or lack string indexing / `getenv` / `argv` (e.g., `bloodc`, `wren`, `berry`, `squirrel`, `tcl`, `basic`, `bracmat`, `bc`, `brainfuck`). See `dist/multiquine_manifest.json`, `dist/standalone_report.json`, and `dist/corpus_scale_report.json` for the complete itemized audit:

- **Tier A — Verified $K_N$ Multiquine Nodes:** **`13`** (`5` core standalone `argv[1]` browser nodes + `3` standalone `env`/`clang` nodes + `2` preexisting hosted `stdin`-selector nodes + `3` newly unlocked corpus-hosted esolangs)
- **Tier B — Relay-Only / Non-Selector Corpus Languages:** **`9,489`** (`13 + 9,489 = 9,502`, exact!)

## Repository Layout

- `mqc/` — `dsl.py`, `compiler.py`, `verify.py`, `corpus.py`
- `specs/` — declarative `.mq` language specifications (`lua`, `js`, `rb`, `php`, `py`, `pyon`, `recordlang`)
- `src/` — compiled `pentaquine.{lua,js,rb,php,py}` and `hepta7/` outputs
- `dist/` — `penta5.json`, `hepta7.json`, `multiquine_manifest.json`, `languages.txt`, `verify-report.json`
- `runtimes/` — standalone `.wasm` language runtimes (WASI)
- `web/` — 3D WebGL2 Pentagram / $K_N$ Hypergraph visualiser, live browser Wasm worker, `NET STREAM`, C64 SID synth, `og-preview.png`, and 30s trailers (`web/trailer/`)
- `trailer/` — pure **Blood `0.0.24`** 30-second announcement trailer generator (142 BPM SID mega-bass, 3D pentagram, `5×5` matrix drop)

## Quick Start

### Verify with Wasmer `7.6.0`
```bash
python3 bootstrap.py
python3 verify.py
```

### Run the Live Wasm Visualiser Locally
```bash
python3 web/serve.py 8765
# Open http://127.0.0.1:8765/
```

### Run with Docker
```bash
docker build -t multiquine .
docker run --rm -p 8765:8765 multiquine
```

To run the full offline Wasmer oracle suite inside Docker:
```bash
docker run --rm multiquine python3 verify.py
```

## Credits & Greetz
- **David Madore** — formal definition of multiquines
- **Rijnard van Tonder (`@rvtond`)** — [`rvantonder/pentaquine`](https://github.com/rvantonder/pentaquine) & the general DSL challenge
- **Yusuke Endoh (`@mametter`)** — [`mame/quine-relay`](https://github.com/mame/quine-relay)
- **Blood Ouroboros** — 9,502-language corpus & Wasm runtime engineering

License: MIT
