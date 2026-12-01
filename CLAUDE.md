# AskNick (guidebot)

AI chat bot for mortgage guidelines and LTV matrices, shown to users as AskNick (code and folder stay `guidebot`). Built for Derrick, Loan Set-Up and Bank
Statement Analyst at Revolution Funding (Nations Direct Mortgage). Started in a claude.ai chat, continued here.

## How to work with Derrick

* Never use em dashes. Use commas, periods, or rewrite the sentence.
* Casual and direct. No formal or AI-sounding phrasing.
* Execution over previews: build it, test it, then summarize briefly.
* He's on Windows (PowerShell), Python 3.11, Ollama 0.40+. Give PowerShell commands, not bash.
* Explain new commands in one line each when he's running them for the first time.

## Hard rules for this project

* Accuracy is the whole point. A wrong LTV is worse than no answer.
* The AI never produces LTV numbers. It maps a scenario to a matrix row/column and identifies overlays.
Python does the lookup and math (`matrix\_lookup.py`).
* LTV numbers are blocked for any document not approved on the Verify Documents page.
* A number for a specific deal only comes from the matrix lookup (`looks_like_deal` routes it there whatever
the toggles say). In Guidelines mode with no program picked, a deal gets "Pick a program" / "Review all"
buttons instead (`choices` event; Review all resends it in Scenario mode). A deal that names a program
("Freddie Mac: 700 FICO...") runs on that one with All picked; two named are compared (`chat.named_programs`,
not FHA/VA). With an Express + Ignite pair picked, a question naming one of the two answers that one only. A guideline question with no program picked that names 1-3 programs ("...on Ignite Bank Statements?") answers from those only, each under its heading; it used to read every sheet in the tab. A program whose overlay rules aren't approved stops at the matrix cell, no final number.
* A rule question that names a purpose ("Are temporary buydowns allowed on a cash-out refi?") is not a deal
(`asks_rule`), even in Scenario mode. A message stating 3 of FICO/amount/occupancy/purpose is a new deal and
borrows nothing from history (`said_scenario`, `fresh`). The deal reader tells loan from price/value
(`_amount`: "$850k with 20% down" is $680k, "value is $1M ... $650k cash-out" is $650k; a price or value alone is
no loan amount, so it asks).
* "Max LTV for X" with no deal (no FICO + loan amount) in Guidelines mode: `guidebot/ltv_overview.py` reads the
approved grids in Python (rows that fit the stated occupancy/purpose/units/DSCR, top cell and where, marked chips,
matching sheet footnotes first). It used to dead-end in "switch to Scenario mode". With no table to show (FHA/VA
today) the guideline answer runs as before.
* Chat runs on the Claude API (Derrick chose this 2026-11-12, replacing "Ollama only"). Questions and guideline
text go to Anthropic; embeddings and the local fallback stay local. Otherwise free/open tools only.
* Sandbox phase on his personal machine and personal Anthropic account. Real borrower data never goes in here.

## Stack

* Models (`guidebot/llm.py`, picked in `config.py`): `claude-sonnet-5-5` (Sonnet, Haiku and Opus all scored 22/22 in the race; Sonnet was fastest) when `ANTHROPIC_API_KEY` is in `.env`
(git-ignored; key lives in the AskNick workspace of his Claude Console, 90-day expiry), else `gemma4:26b`.
If Claude is down or the key is bad, answers fall back to `gemma4:26b` at 64K context (`LOCAL_MODEL`, `LOCAL_CTX`).
Picked 2026-11-13 by `tools/backup_race.py` (answer keys from Sonnet's checked run in `tools/backup_keys.py`, report
`data/stress/backup.md`): on 37 guideline questions gemma4 33 right, qwen3.6:35b-a3b 33 (but 71 dead/ungrounded
citations vs 39), gpt-oss:20b 24, old qwen3:14b 22 (its 16K context cut the 20K-41K section-wide prompts; it said
"84 months" for NonQM foreclosure). Deal race 56/56. Gemma QAT no faster; qwen3.8/3.6 27B dense, granite4:small-h and
nemotron-3-nano too slow on 16 GB (147-593 s an answer) or wrong. About 70 s an answer, partly on the CPU. Speed notes (2026-11-13): the question embedding runs on the CPU (`embed_query`, num_gpu 0), since nomic on the GPU evicted gemma and it reloaded every question; local output is capped (`LOCAL_MAX_ANSWER` 4096, `LOCAL_MAX_JSON` 1024) after gemma looped to 40,504 tokens twice on one question (the Verdict step; a capped JSON reply isn't retried). Leave Ollama's flash attention and KV cache type at defaults: with them on, prompt reading fell from ~1,500 to ~200 tok/s and writing from 86 to 9 tok/s (gemma is ~23% on the CPU). Trimming each sheet to the question's lines for the local model cut all-NonQM answers to ~21 s but it then called four Ignite reserve tables "Not specified": reverted. Today: one program ~10 s, all of NonQM 55-115 s. Kimi K3 /
GLM / DeepSeek are cloud only on Ollama, not tried. `GUIDEBOT_MODEL` / `GUIDEBOT_EFFORT` in `.env`
override. `nomic-embed-text` (embeddings, Ollama). When the fallback answers, the chat shows nothing about it: the server strips
`FALLBACK_SHOWN` and sends `{"fallback": true}`, and the bottom-left label reads "Model: backup (Claude unavailable)" (not
shown on a phone). The page shows only the progress line until an answer is done, then the whole answer at once; "credit balance is too low" counts as down (`_down`).
* Fallback order: Claude, then the local model. Gemini (google-genai, 2026-11-14) was removed 2026-11-18 when the
  Revo Claude Console org got credits; `GEMINI_API_KEY` in `.env` is ignored now. Rows before that in
  `data/usage.jsonl` still say engine "gemini".
  * Status (`guidebot/claude_status.py`): a free `messages.count_tokens` call fails with the credit-balance error when
    credits are out. Cached 5 minutes; any answer that falls back resets it (`stale`). While it says Claude is down,
    answers go to the local model with no failed Claude call first. Admin's "Check now" resets the cache.
  * Model line (sidebar footer, polled from `/api/status` every 5 minutes and after each answer): "Model: Claude
    Sonnet 5.5" when Claude answers; in orange (#e0a060) "Model: local backup (Claude credits out)" or
    "(Claude unavailable)". Under it "This month: $X.XX · N runs" (everyone's for admin, your own for others).
  * Spend (`guidebot/usage.py`, `data/usage.jsonl`): one row per answer with the engine that answered (claude or
    local, the furthest down the line any call went), model, tokens and dollars. No question or answer text. Prices
    per million tokens in `PRICES`. Python-only answers (deal lookups, calculators) aren't recorded.
  * Tests: `tests/conftest.py` answers the status check "ok" without a call and sends spend to a temp file.
    `tests/test_claude_status.py` runs the fallback with fakes, no real calls.
  * Claude API billing: Revo's Claude Console org (Vanessa has the Billing role), $200 with auto-reload at $40 back to
    $200, set up 2026-11-18.
* pdfplumber, pandas, ChromaDB + BM25 (hybrid search), Streamlit UI.
* GPU (RTX 5070 Ti, 16 GB): torch cu128 in `.venv` (Docling's install swapped it to CPU once; reinstall cu128 with
`--force-reinstall --no-deps` if `torch.cuda.is_available()` is False). Reranker `guidebot/rerank.py`
(BAAI/bge-reranker-v2-m3, fp16, about 0.7 s per 40 pages) reorders the agency handbook pool; `GUIDEBOT_RERANK=0` turns
it off (tests run with it off). Search eval (`tools/search_eval.py`, 60 gold cases in `tools/search_cases.py`): best
hit is gold nomic 45, bge-m3 47, qwen3-embedding:4b 48, any of them + reranker 50; gold in top 3 is 56-58 for all.
Kept nomic (no reindex) plus the reranker; section headers skipped, recall was already 60/60.
* Calculators (`guidebot/calculators.py`): the site's DSCR, VA IRRRL (NTB, recoupment, seasoning), FHA Streamline
(NTB, seasoning, max loan) and buydown math ported to Python, cross-checked against the site's JS through node in
`tests/test_calculators.py`. `guidebot/calc_chat.py` answers "DSCR on $3,200 rent..." questions: the model only reads
the numbers, regexes fill what it drops, any number not in the question is thrown out, Python does the math, and a
missing input gets asked for, never guessed.
* Loan limits (`guidebot/loan_limits.py`, data in `limits/`: FHFA county xlsx + ZIP to county csv). Conventional
deals with a county or ZIP get a county limit check (over it is "Not eligible", the sheet's jumbo/high balance
column otherwise). NDM's sheets already use early 2027 limits ($845,000 baseline); FHFA 2027 comes out late
November, so drop `fhfa_2027.xlsx` into `limits/` then. The sheet's number wins in baseline counties. FHA gets the
national floor/ceiling only (HUD's county file wasn't downloadable).
* Added 2026-11-15:
  * "Copy for notes" under each answer: plain text with its citations, the viewer's mark coordinates stripped (`notesText`).
  * Scenario form ("Fill in a form" over the box, Scenario mode only): builds the sentence a person would type, so the deal reader takes it as is.
  * Section-wide deals lead with "**Best fit: X% max LTV** on ..." and rank programs by LTV (`comparison_md`).
  * The money line ("Max LTV/CLTV: 75%", "Best fit: ...") shows as a big gold headline (`heroize`).
  * Pinned chats (`chats.pinned`, POST `/api/chats/pin`) sit under "Pinned" at the top of the sidebar.
  * Attachments: a + in the question box (like Claude's) opens Camera (touch screens only), Photos, Files; paste and drop work too. Up to 5, PDFs and photos, 10 MB each; photos are redrawn as JPEG at most 2000 px on the page (iPhone HEIC included). `guidebot/attachments.py` turns each into text before anything else: a PDF with a text layer is read in Python (pypdfium2), photos and scans go to `llm.transcribe` (Claude, then local; told to copy text exactly, never summarize). The text is appended to the question after `

[Attachment: name]`, so routing, the deal reader and the lookup run unchanged; the server sends `{"asked": full question}` so follow-ups see it and saves that. Bubbles hide everything after the marker and show name chips. Derrick chose this with no warning in the UI (2026-11-15), knowing attachments can carry borrower data. Tests in `tests/test_attachments.py`.
  * "What's new" banner (`guidebot/updates.py`, GET `/api/updates?section=`): NDM sheets new or changed since the server's first look (baseline 2026-11-15 in `data/sheets_seen.json`) and agency files after their first load, last 30 days, dismissed per browser.
  * The page never scrolls, only the chat and the chat list, so the header and sidebar stay put.
* Added 2026-11-16 (Derrick: "do them all"):
  * Answer cache (`guidebot/answer_cache.py`, `data/answer_cache.db`): a chat's first question (no history, no attachments) on the same tab/program/mode/model replays its last answer, marked "Saved answer". The key includes a fingerprint (size + mtime of every file in docs/, verified/, overlays/, agency/, guidebot/ and `revo_overlays.json`), so any guide, approval or code change misses. Backup-model and errored answers aren't saved. "This is wrong" drops that question's entries. Stress/regression runs send no chat id and are never cached. Hits trace with model "cache".
  * Revo rules (`guidebot/revo_rules.py`, `revo_overlays.json` at the repo root, admin "Revo rules" tab): Derrick's own rules on top of NDM's. Python adds a matching rule under the answer word for word as "**Revo overlay**" (scope = tab, program or program prefix, or *; a keyword must be in the question, whole words). No model picks or rewords them. Claude doesn't write rules; Derrick does.
  * Regression check (`guidebot/regress.py`, `data/regress/`): a server thread looks hourly (first 15 min after start) for new NDM sheet events and agency updates and reruns that tab's stress cases through the server, graded by `stress_check.check`; a case clean last time with a problem now is "newly broken" on the admin Updates tab. Deal cases only (Python, free) unless `GUIDEBOT_AUTO_REGRESS_PAID=1` or the "include guideline cases" box. First look is the baseline. Conventional baseline 2026-11-16: 44/44 clean.
  * Usage tab (`guidebot/analytics.py`, admin): questions, people, cache hits, backup-model answers, marked wrong, median/p90 seconds, asked most (grouped by normalized question), possible gaps (guideline answers with no citation), by person and program. Real chats only (traces with a chat id).
  * Share (`guidebot/shares.py`, table `shares` in chats.db, page `ui/share.html` at `/s/<token>`): freezes the question, answer and chips; behind Cloudflare Access like the app. Phones use the share sheet, computers copy the link.
  * What if… under a deal answer: `/api/deal-facts` (Python's `said_scenario` plus value, ZIP and property from the words) fills the Scenario form; scenario chats carry a "Deal" tag in the sidebar.
  * Clear a condition (+ menu): the next message is sent as `Clear this condition: "..."` plus a fixed ask (which documents satisfy it, what each needs, what won't clear it), in Guidelines mode, so it uses the same guides and citations.
  * Loan file (MISMO) (+ menu, `guidebot/mismo.py`): a MISMO 3.x XML is read in Python into the scenario form's sentence (qualifying score = each borrower's middle score, then the lowest; loan, price/value, occupancy, purpose, property, units, ZIP). Names, SSNs and income never leave the file. DOCTYPE/ENTITY rejected. Fannie 3.2 (.fnm) and live LOS APIs (Encompass, Arive) aren't done: those need credentials.
  * The What's new banner also lists the tracker's releases (`updates.changes`, from `data/agency_changes.jsonl`) with "What changed (N)" folded under each and the effective date.
* Answers that aren't deals end with "*Checked: ...*" naming every sheet/guide page cited (`chat.checked_line`).
* "This is wrong" button under each answer saves to `feedback` in `data/chats.db` (admin Feedback tab);
`tools/stress_bank.py` turns each report into a stress case (`fb-N`). Every answer also writes a trace row
(question, model, fallback, seconds) via `history.save_trace`.
* Audits (read only): `tools/page_audit.py` (approved vs fresh read, image-only pages; `data/audit/pages.md`),
`tools/docling_check.py` (Docling as a third reader of every grid; `data/audit/docling.md`, 1 of 1,569 cells
differs, the Express 1099 cell below), `tools/chip_check.py` (Playwright clicks every chip with the viewer's own
code; 93.9% land on a marked line), `tests/test_properties.py` (Hypothesis: FICO/loan monotonic, no bracket gaps).
`tools/stress_run.py --model X --out Y` plus `tools/stress_check.py a b` compares models;
`tools/stress_grade.py` has Opus grade a run (needs credits). The server only honors a test `model` from this PC.
* Nightly: scheduled task "AskNick nightly" (Derrick registers it, command in the script's header) runs `scripts/nightly.ps1` at 2 AM (tests, page audit, Docling, stress
check, chip check), report in `data/nightly/<date>.md`. The paid stress run only with `GUIDEBOT_NIGHTLY_STRESS=1`.
  Registered 2026-11-23 (by Claude at Derrick's OK).
* Backups (`tools/backup.py`, first step of the nightly run, 2026-11-23): the repo sits in OneDrive, and OneDrive
  syncing a live SQLite/Chroma file can break it. Each night a snapshot of data/ (minus search_eval), verified/,
  overlays/, revo_overlays.json and db/ goes to `D:\Backups\AskNick\<date>` (`GUIDEBOT_BACKUP_DIR` overrides; refuses
  any OneDrive path), last 14 kept, about 170 MB each. SQLite files (chats.db, chroma.sqlite3, answer_cache.db) go
  through SQLite's backup API, safe while the server runs, and each copy is integrity-checked. docs/, agency/ and
  archive/ go to `mirror/`, copied when changed, never deleted. Restore: stop the server and its task, copy the
  folders back. Tests in `tests/test_backup.py`.
* Main UI: `ui/guidebot.html` served by `python -m guidebot.server` on 127.0.0.1:8600. A Windows scheduled
task "Guidebot server" runs `scripts/run_server.ps1` at login, which relaunches the server if it ever exits
(log in `%LOCALAPPDATA%\guidebot\server.log`, with restart markers). To restart by hand, kill the python
`-m guidebot.server` process; the loop brings it back in 5 to 30 seconds. The task runs it through
`conhost.exe --headless` (since 2026-11-12: `-WindowStyle Hidden` still opened a Windows Terminal window, and closing
it killed the loop), plus a trigger every 5 minutes (IgnoreNew) that restarts a dead loop. The cloudflared
service tunnels it to asknick.derrickgarcia.dev and guidebot.derrickgarcia.dev, both behind Cloudflare Access
(policy "Derrick Access": his Gmail, garciad@, nwilson@ and calderon@revofunding.com; chat only, admin is his Gmail and garciad@ (`admin.ADMIN_EMAILS`)).
* Citation chips open the PDF in a right-side panel (`ui/viewer.js`, PDF.js 3.11.174 from cdnjs, works on
iPhone). It finds the cited line on the page by word overlap and marks it; if the cited page has no match it
tries one page either side and says "closest match on p. X". Falls back to the browser's PDF viewer on error. A quote in the answer ("Per DU") is
looked for word for word first; short quotes scored nothing as words and the mark landed on the wrong row.
`ui/md.js` is the shared markdown/citation renderer for both pages.
* Program colors (`PROGRAMS` in `ui/md.js`) come from the Revo site's `scripts/pages/accents.json` (the lifted
"hero" tones; FHA Teal lightened; VA's dot is a tiny US flag, an SVG in `md.js`). Express and Ignite share a product's color. Dots show on
citation chips, table program cells, "Term:" rows, the picker and the viewer title. The header button toggles a
wide chat column (remembered per browser).
* Phone (<= 760px, 2026-11-15): the same sidebar as on a computer (footer and account row included), collapsed into a slide-out panel (toggle top left, tap outside or pick a chat to close; `body.drawer`, not saved). The header row is the toggle and a new-chat +, like Claude's app. It used to stack the whole sidebar over the chat.
* Settings (account row, bottom left; header gear on a phone or with the sidebar hidden): text size (scales chat
messages via `--ts`; sizes inside messages are in em), chat width, program colors on/off. The sidebar collapses
(panel icon by the logo). All kept per browser in localStorage (`asknick.*`).
* Badge: Nick on every tab but VA, which shows Uncle Sam (Derrick's art `art/uncle-sam.png`). One ring, two people:
  `tools/make_badge.py` builds `ui/badge/` ring, mask, nick (lifted off `logo.png`, whose disc is flat 26,24,22) and
  sam layers in Nick's geometry (center 128,159, radius 96, pop-out above y 125), plus the still `ui/logo-va.png`.
  The page stacks the ring and a masked stage, so a figure leaving the circle is cut off by it. Clicking VA plays the
  2 s takeover inside the ring (Sam strides in, shoulder-checks Nick out, wobbles, jabs the point, ends on the still;
  CSS `sam-in`/`nick-out`, `showBadge` in `guidebot.html`); leaving VA, Nick hops back in. Meanwhile a red pen
  strikes NICK in the wordmark (two SVG strokes) and writes SAM over it in Caveat (`pen`/`write`, on `.brand`). Off with reduced motion.
  Favicon and admin stay `logo.png`.
* Fonts: Lato everywhere (both pages), Bodoni Moda only for the AskNICK wordmark (browser tab reads AskNICK too). Matte page: soft vignette plus
an SVG grain; flat translucent answer cards; the sidebar casts a shadow over the chat; section tabs centered.
* Admin console: `/admin` (`ui/admin.html`, `guidebot/admin.py`) replaces the Streamlit Verify page: doc
statuses, PDF page beside editable matrix/text, re-read, approve docs and overlay rules. Only his Gmail or garciad@revofunding.com via
Cloudflare Access, or direct from this PC. Claude never clicks Approve. Documents list folds by section
(NonQM Express/Ignite/Shared, Conventional Fannie/Freddie, FHA, VA) with a filter and "Needs you" on top. With no document open the right side is an Overview (tiles for docs, Claude, agency updates, feedback, chats; every program by section). Tabs: Documents, Chats (every user's
chats, read only), Index (Update index, admin only now), Updates (agency guide changes, below). Claude never
clicks Mark reviewed either.
* Agency guides (`guidebot/agency.py`, files in `agency/`, git-ignored): the general guideline under NDM's FHA,
VA and Conventional sheets. HUD 4000.1 + single family Mortgagee Letters from this year and last; VA Pamphlet
26-7 (moved to KnowVA, pulled one chapter at a time from its public JSON API and printed to PDF with headless
Edge; only the copy in force today) + active VA Circulars; Fannie Mae Selling Guide. The server checks weekly
(thread started in `server.main`, first look 10 min after start, then hourly for a week-old `last_check`); the
admin Updates tab has Check now. New/changed files: old copy to `archive/agency/<date>/`, text re-read
(pypdfium2 under `PDFIUM_LOCK`), a write-up of lines added/removed (running headers ignored), index updated
inside the server (indexer `_lock`). Files the agency stops listing are archived. Answers use new text right
away; cited unreviewed guides get a "hasn't been reviewed yet" line from Python. A Mortgagee Letter or Circular
newer than the handbook wins over it; NDM's sheet wins over all (`RULES`). Fannie blocks automated downloads
(the classifier stopped a workaround, rightly): the check only posts a notice, Derrick saves the PDF into
`agency/Conventional/Fannie Mae/` and the next check reads it. Loaded 2026-11-12: Selling Guide published 11/4/2026, 1,199 pages, from the link Derrick found (`singlefamily.fanniemae.com/media/48416/display`; the page's own Download link 403s). Its pages are the general guideline for Fannie programs only (Fannie Mae, HomeReady, RefiNow); Freddie programs (`chat.FREDDIE`) get Freddie's Seller/Servicer Guide instead (`agency_folder`): the whole current guide in one PDF (3,433 pages as of Bulletin 2026-15), link `guide.freddiemac.com/ci/okcsFattach/get/1002095_2` from Derrick. guide.freddiemac.com's robots.txt disallows bots, so nothing fetches it: from the 10th of each month the Updates tab asks for a fresh copy until one dated that month is saved in `agency/Conventional/Freddie Mac/`. Its servicing chapters (Series 7000-9000 and
1000-3000, about 1,800 pages) rank last (`agency.off_topic`), like HUD's non-origination pages. Indexed as program "<Section> Agency".
`chat._agency_hits` takes 6 handbook pages and 3 letter/circular pages separately (ML 2026-11 crowded the
handbook out and the 500 MDCS floor went missing), and each handbook page brings the next one along (that rule
starts on p. 176, the standard is on p. 177). A newer letter is flagged "Newer agency guidance (supersedes
handbook)", never "Overlay". The top 3 handbook hits also bring the previous page (FHA gift donor list starts a page early); HUD pages outside forward origination rank last (`agency.off_topic`, Title I/HECM answered a gifts question once). A Mortgagee Letter whose title passes but whose "To:" line is multifamily/healthcare/HECM only (ML 2026-12 Build-To-Rent) is archived, unindexed and remembered in `state.json` `not_single_family` (`addressed_elsewhere`, 2026-11-17). Every VA Circular loaded is in force and beats the Pamphlet chapter (Ch. 8 fee table predates Circular 26-23-6), and a circular brings its exhibits (`_exhibits`). Shortened citations get their full filename back (`_fix_agency_cites`); filenames carry no commas (`_safe`). First load 2026-11-12: 127 files, 2,551 pages (4000.1 Update 18 is 1,872).
* Change tracker (`guidebot/tracker/`, 2026-11-16): agency releases as plain rule changes in `data/agency_changes.jsonl`
(one JSON object a release: id, agency FHA/Fannie/Freddie/VA, title, url, published, effective, summary,
changes [{topic, old, new, section, effective}], fetched_at; the in-app "What changed" feed reads it, keep it exact).
`agency.check()` hands every file it read to the tracker after the index update and outside its lock: a new
Mortgagee Letter or Circular is summarized whole, a new 4000.1 / 26-7 chapter / Freddie guide from its page diff.
Fannie's Selling Guide announcements (SEL-) and Lender Letters (LL-) come from singlefamily.fanniemae.com's sitemap
(robots.txt allows it, the PDFs download). Announcements are feed only. Lender Letters from this year and last are
also saved by agency source "fannie-ll" into `agency/Conventional/Fannie Mae/Lender Letters/` and indexed (Fannie
programs only, by folder), minus servicing-only titles (`LL_SERVICING`) and letters the tracker skipped; their
label tells the model a letter newer than the Selling Guide wins. `agency.source_of` picks the deepest folder, so
they never answer the Selling Guide's notice (2026-11-17). Freddie's bulletins sit on guide.freddiemac.com,
whose robots.txt bars bots, so Freddie changes arrive with the guide PDF Derrick saves monthly. Model via
`llm.ask_json` (Claude, then local); releases with nothing for origination go to `data/tracker_state.json`
"skipped", failures to "errors" and retry next check. `python -m guidebot.tracker --days N` runs it standalone (reads
agency/, never writes it or the index); `scripts/run_tracker.ps1` has the Task Scheduler line. Tests in
`tests/test_tracker.py`, fixtures in `tests/fixtures/tracker/`. Design: `guidebot/tracker/DESIGN.md`, steps: `guidebot/tracker/SOP.md`.
* Chat history: `guidebot/history.py`, SQLite at `data/chats.db` (git-ignored), keyed to the Cloudflare Access
email ("local" on this PC). The server saves each turn after the answer finishes; people see only their own.
* Search index (ChromaDB in `db/`): update it only through the admin Index tab, never from a second process
while the server runs. Since 2026-12-01 approving a document updates it by itself (`guidebot/auto_index.py`): each
approval restarts a 2-minute timer, then one `sync_index` runs in the server for the whole batch; the Index tab shows
what's waiting and the last run (GET `/admin/api/index`). Don't restart the server while one is running. Two processes corrupted it on 2026-11-12 (broken copy in `db.broken-2026-11-12/`, rebuilt).
* Mode names on the page: Guidelines and Scenario (was "Deal check"; the radio value is still `deal`). Since 2026-11-15 Guidelines has no button (it is the default); Scenario is a word chip in the question box's bottom row, right next to the + like Claude's model name (grey pill, gold when on). Not in use, the box folds to one row: +, text, send (`.composer.folded`); a tap inside opens it and it stays open until a tap lands outside (the Scenario form counts as inside). While you're typing, +, Scenario and Fill in a form don't take focus from the text (Scenario is a plain button, `#scen` with aria-pressed, over the hidden mode radios; a tap on a box button cancels touchstart and clicks on touchend, a mouse press cancels mousedown), so the phone keyboard stays up and nothing moves. The page is sized to the area above a phone keyboard, so the box rides up like Claude's: viewport meta `interactive-widget=resizes-content` (Android Chrome) plus `--app-h` from `visualViewport` (iPhone Safari) (`.tools`, where Claude's model picker sits; it was in the sidebar), off means Guidelines. "Fill in a form" sits beside it in Scenario. No voice button: phones' own dictation covers it.
* Streamlit (old): `streamlit run ui/app.py`. Tests: `.venv\Scripts\python.exe -m pytest` (system Python lacks ollama).
Model race: `python -m tools.compare_models <model> ...`.

## Layout

* `docs/<Program>/` source PDFs. Folder name = program. Folders mirror how NDM lists products:
Conventional (one folder per sheet since 2026-11-12: `Conventional Fannie Mae`, `Conventional HomeReady`, ... grouped Fannie Mae /
Freddie Mac in the picker); FHA (`FHA Standard`, `FHA Streamline`), VA (`VA Standard`, `VA Cash-Out`, `VA IRRRL`). Approvals moved
with the files. A FHA/VA deal with no program picked runs every sheet in the tab through `gov_matrix`; Express 1099 / 2nd / Bank Statements / DSCR / Full Doc / P\&L (renamed from
"NonQM ..." 2026-11-12, approvals moved with them; `NonQM Shared` keeps its name),
Ignite 1099 / Bank Statements / Express DSCR / Full Doc / P\&L.
* `guidebot/extract\_pdf.py` PDF to clean pages. `parse\_matrix` rebuilds NDM matrices: compacts pdfplumber's
None/empty cells, fills merged loan amount cells down, combines header rows ("Investment Property / Cash Out").
Non-matrix tables become `cell | cell` rows; text outside tables extracted separately.
* `guidebot/library.py` programs, duplicate detection (by file hash), verified storage in `verified/\*.json`
keyed to the source file hash (file changes flip status to "changed").
* `guidebot/matrix\_lookup.py` range dims (loan amount brackets), tier dims (FICO rounds down), text dims.
`apply\_adjustments`: caps take the lower value, reductions subtract, ineligible wins.
* `guidebot/answer.py` scenario mode (criteria JSON, Python lookup, overlay JSON with quotes checked word for
word against the doc) and full-document Q\&A mode (whole program in context, not chunks).
* All-programs guideline questions (`chat._broad_answer`): every program sheet up to `BROAD_SHEET_MAX` (20k chars,
the Express/Ignite sheets) is read whole in one cached system block, the shared guide is routed to its sections,
and longer guides (FHA, VA, 2nds) are searched. Before 2026-11-12 it read only the shared guide and missed
program-sheet rules like Ignite DSCR's 660 first time investor minimum. Never states LTVs.
* A program sheet is an overlay. If it doesn't state a requirement, there's no overlay and the general guideline
(shared NonQM guide, or the program's own UW guide like 2nds) applies: answers say "No overlay, general guideline
applies" with that rule, never "not addressed on the sheet" (rule in `RULES`/`BROAD_SYSTEM`). When the sheet's
rule differs from the general guideline, answers flag "Overlay (supersedes general guideline)" and show the general
rule it replaces, cited. Broad questions also
search the shared guide's pages, since the TOC router can miss the section holding the default rule.
* `guidebot/retrieval.py` + `ingest/indexer.py`: search for the long guides above. Page-level chunks.
* Shorthand (`TERMS` in `section_reader.py`: NOD, DIL, BK, FTHB...) is spelled out after the question for routing,
search and the answer prompt; deal lookups still get the original words. "NOD" used to route to condo HOA pages and
miss §7.5 (2026-11-12). A follow-up also reloads the shared guide sections earlier answers cited (`cited_pages`),
so the bot no longer calls its own earlier citation wrong.
* `ui/app.py` chat. `ui/pages/1\_Verify\_Documents.py` PDF page image beside editable extracted content.

## Why it's built this way (his past problems)

1. Matrices are real tables, and older tools mangled them (merged cells, stacked headers). Fixed with
`parse\_matrix` plus human verification.
2. Older tools pulled the first matching snippet, not the full answer. Fixed by reading the whole program
(Ignite 1099 is \~12k chars) and making overlays an explicit, checked step.

## Current status

* 307 tests passing (48 are Hypothesis property runs). Every Express/Ignite matrix parses with clean headers; one test per layout shape.
* Overlay rules live in `overlays/<Program>.json` for all five Ignite programs (quotes checked word for word by a
test) and must be approved on the Verify page before Python applies them. None approved yet, so deal answers stop
at the matrix cell. Express programs have no rules files yet. The race (`tools/compare_models.py`) has hand-worked
answers per Ignite program; DSCR is Q\&A only until its matrix is re-read.
* Section tabs across the top: NonQM, Conventional, FHA, VA (`SECTIONS` in `ui/guidebot.html` and `chat.py`).
A tab narrows the picker and the chat server side (no program picked = every program in that tab only; the shared
NonQM guide only with NonQM). NonQM's picker groups Express + Ignite / Express / Ignite; one-program tabs pick it.
Switching tabs mid-chat starts a new chat; a section-wide chat is saved under the section name.
* Revo's own v9 matrices (`../Matrices/Revo Matrices/v9`) extract cleanly; the Ignite 1099 grid matches
guidebot's 234/234. Possible later use as a reading copy (split Express/Ignite halves first); NDM PDFs stay
the source for numbers.
* The Ignite pairs (`X.pdf` and `X Expanded.pdf`) are byte-identical. App skips exact duplicates automatically.
* `guidebot/crosscheck.py` checks every parsed grid against a second source. First `guidebot/site_grids.py`: the
built HTML matrices in the GitHub site repo (`config.SITE_REPO`, `revo-funding-site/assets/matrices`, tables
classed `grid pg-ex|pg-ig`), compared by position only when both effective dates match. The old hand-typed
grids (`../site/tools/matrices/build_*.py`, matched by PDF hash) answer only where the HTML has nothing.
A mismatch blocks numbers and approval. Every Express/Ignite grid matches except (2026-11-12):
  * Express 1099 row $2,000,001-$3,000,000 / 700, Primary Cash Out: settled 2026-11-17 as 65% (NDM's PDF; the site's
    original copy had 60%, below the 680 row's 65%). Site fixed in revo-funding-site#598. Re-read and approved with 65%
    2026-11-18 (by Claude at Derrick's explicit instruction; see the 2026-11-18 approvals note below).
  * Express DSCR Units+: the approved JSON was mangled (FICO is the merged cell there, the parser used to fill loan
    amount instead). Parser fixed (`_fill_lead`); Derrick needs to "Re-read the PDF" and re-approve.
  * Express DSCR (2026-11-17): since site v6 the site shows its two DSCR bands side by side in one table; `site_grids.split_bands` splits it and `compare_keyed` checks every PDF row by band top + FICO (site-only rows ignored). Before this, "2 matrices vs 1" blocked Express DSCR numbers.
  The site's Express "originals" are Revo-branded copies, not NDM's files, so the site is a check, never the source.
* `header_problems` blocks numbers from matrices with shifted/numbered headers. Approved JSONs saved by the old
parser (Ignite Express DSCR, Express P\&L) need re-verifying with "Re-read the PDF".
* Unverified programs: full-doc answers are told not to state any LTV (`NO\_LTV\_RULE`).
* Express Full Doc was the 2023 Premier matrix; replaced with Express Full Doc 3.2.2026 (old one in `archive/`).
* FHA (Standard, Streamline) and VA (Standard, Cash-Out > 90%, IRRRL) LTV tables: `guidebot/gov_matrix.py`. These
sheets are rows (purpose, min FICO, max loan amount, max LTV, sometimes DTI/AUS), not grids, so cells are placed by
position on the page. Lookup is Python only: every row the deal fits, best LTV first, all the sheet's footnotes
shown (funding fee, 203(h), AZ/UT). "96.5%, 100%³" headlines 96.5 (100% is the footnoted case). IRRRL/Streamline
rows say NA (no LTV limit). Stops at the matrix: the sheets' credit/property pages aren't applied. All five match
the site's HTML tables (`site_grids.gov_check`). All five re-read with their table and approved 2026-11-18.
* Conventional LTV tables: `guidebot/conv_matrix.py` (2026-11-12). Each sheet's page 1 table: occupancy, purpose,
  min FICO, units, Conforming and High Balance (Freddie: Super Conforming) columns, plus the per-unit loan limits that
  pick the column. Tried before the gov parser (HomeOne's one-column table also reads as gov). Footnotes stop at the
  "Matrix Updates" legend. Lookup is Python only; "Fixed 97%" notes fixed rate only, ">95%" points to the sheet's
  95.01-97% rules. A picked program reads its sheet; section-wide deals go through `_compare` per program. All nine
  sheets re-read and approved 2026-11-12 by Claude at Derrick's explicit instruction, after checking every row and
  footnote against the PDF pages (an exception to "Claude never clicks Approve", not a change to it). Footnotes in a
  right-hand box (refi sheets' "*Minimum Fico") are read apart from the left column (`footnotes`). Each row's place
  on the page is saved (`marks`, `colx` attrs) and the answer's chip carries it ("mark x0 y0 x1 y1 ..."), so the
  viewer marks that exact row and cell: word matching can't tell "1 | 75% | 75%" under Second Home from Investment.
  "Limited cash-out" / "no cash-out" read as Rate/Term (`_PURPOSE`; they used to read as cash-out). Tests in `tests/test_conv_matrix.py`.
* NonQM grid chips are marked too: `extract_pdf.grid_mark` finds the row on the page by its FICO and LTV cells in
  order (identical rows under two loan amounts told apart by order), at answer time, so approved JSONs didn't
  change. A row it can't line up gets a chip with no mark, never a wrong one. `answer.matrix_cite` builds the chip.
* Stress test (2026-11-12): `tools/stress_bank.py` (266 AE/UW questions), `tools/stress_run.py` (posts to the
  server, no chat id so nothing is saved), `tools/stress_check.py` (route, deal read, cell vs the grid, citations
  open, numbers and quotes on the cited pages; report in `data/stress/report.md`). Chip highlights were checked in
  the page with the viewer's own `findMarks`. Answers quote the decisive rule's own words so the viewer lands on it;
  `chat._unquote_unfound` drops the quote marks from any quote whose words aren't on the cited pages (about 1.5%
  were paraphrases or a sibling sheet's line).
* 2026-11-18 approvals (by Claude at Derrick's explicit instruction "index and approve each", the same exception as
  the 2026-11-12 Conventional approvals): every doc's fresh read was compared to its approved copy. Approved the 7 that
  changed for the better, each with no problems and matching the site: Express 1099 (one cell 60% to 65%), Express
  Bank Statements (page 1 credit section now read), FHA Standard/Streamline and VA Standard/Cash-Out/IRRRL (tables
  now read). Then Update index. Not approved: Ignite 1099, Bank Statements, Full Doc. Their fresh reads are the same
  content reformatted (### headings, - bullets) but drop the Texas 50(a)(6)/50(a)(4) labels, and 3-4 of each one's
  approved overlay rule quotes would no longer be found. Their current approved copies stay.
* Express 2nd (Express 8.15.2026, Premier 3.2.2026) parses as text only, no LTV grid yet.
* NonQM Shared guide: v18.0 (October 1, 2026, 89 pages) swapped in 2026-11-30 under the old filename; v17.0
  (6/1/2026) in `archive/docs/2026-11-30/NonQM Shared/`. Indexed (168 chunks) through the server's Update index.
  Still needs Derrick's re-check on the admin page. What changed: new §2.4 ITIN (so §2.4 Ineligible is now §2.5,
  First Time Home Buyers §2.6, Non-Occupant §2.7), §5.5.4 Express DSCR Units+, a full condotel section (§9.4.2),
  credit report good 120 days (was 90), 5% minimum contribution with the <= 70% LTV primary purchase exception gone,
  30 or 40 year terms by product, condos always a Fannie full review (limited review table gone), business bank
  statements' 25% ownership line removed, CDA/second appraisal "could" (was "should"), LLCs on any first-lien doc
  type (investment, business purpose only), "NDM Matrices" renamed "NonQM Matrices". v18 starts with a cover
  page; the TOC offset handles it. Its §7.0 intro (credit report age) sits alone on p. 54 and the router picks
  subsections, so a routed subsection now brings its one-page chapter intro along (`_with_chapter_intros`).
* 2026-11-23 new NDM sheets (Derrick's OK): all 9 Conventional (10.26.2026), FHA Standard and Streamline
  (11.03.2026), VA Standard and IRRRL (10.26.2026), VA Cash-Out (11.06.2026), from the (RF) copies he saved 11/17,
  swapped in under the old filenames; old copies in `archive/docs/2026-11-23/`. All 14 read "changed", so no numbers
  until Derrick re-reads and approves each, then Update index. NonQM ITIN (10.15.2026) left out on purpose.
  What the sheets changed: Conventional "Min Score Per DU / Per LPA" replaces 620 (VantageScore allowed, one scoring
  model for all borrowers), so `conv_matrix.per_aus` lets any score through the table and the row says "min score
  per DU"; Fannie Second Home Manufactured 85% to 90%. FHA/VA add credit report notes (Classic FICO only on
  Streamline/IRRRL/Cash-Out). Reader fixes: a footnote with no space after its number ("3Minimum", "4Only") is
  spaced off; a footnote's wrapped line no longer reads as a header line; a note boxed twice (VA Cash-Out's note 2)
  is kept once. FHA Standard's Purchase 100% still says ³ on NDM's PDF after the renumbering (should be ⁴, 203(h));
  the site points it to ⁴, and `site_grids.GOV_SITE_EDITS` lets that one known difference pass the cross-check.

## Open questions to confirm with underwriting (flagged in answers, not guessed)

* Loan amount exactly $1,000,000: matrix says "< $1,000,000" and next bracket starts at $1,000,001.
* Property overlays marked \* ("Reduce LTV by 5% from maximum on Investment Properties"): applied as a
separate 5% reduction. Confirm interpretation.
* Whether multiple "5% reduction" items stack.

## Next steps

1. Derrick re-verifies the flagged docs and verifies the new ones, then tests scenarios with overlays.
2. Calculators are ported (`calculators.py`). Still to do: have a DSCR deal pick its DSCR tier/matrix from the
computed ratio. Once credits are back: Sonnet vs Opus stress baseline, Opus grader, then route hard question types
to Opus if it wins.
3. Use the site's `pdf\_rows.py` to keep green NDM-overlay and yellow recent-update highlights from FHA/VA sheets.
4. LTV grid for 2nds (doc-type columns), with a test, or a vision fallback.
5. Optional: Express vs Ignite comparison sheets and the Loan Setup SOP as programs; a scenario form.

## Related, parked

* `rev-ai` bank statement analyzer (separate project, built earlier). Not the current focus.


## Lessons and the 1-hour cache (2026-11-19)
- Lessons (`guidebot/lessons.py`, `data/lessons.json`): admin Feedback tab "Make a lesson" has Claude draft a short general rule from a "This is wrong" report; Derrick edits and saves it on the Lessons tab. Saved lessons go into the instructions of every answer on their scope (same scope rules as Revo rules). `save()` refuses email, phone, SSN, street address and loan number patterns. Claude never saves a lesson on its own.
- Cache: the fixed block (instructions, lessons, program docs) has its own cache point at `config.CACHE_TTL` = 1h, the longest Anthropic offers. It never holds a question: on the program tab the agency pages and yes/no lead go in a second, uncached block. Question and history keep the 5-minute top-level cache. A 1h write costs 2x input (`usage.PRICES["write1h"]`).
