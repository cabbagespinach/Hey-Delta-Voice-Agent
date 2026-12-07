# CONTEXT FOLDER PLAN (demo-day folder as the agent's knowledge)

Started 2026-11-30. Separate from PLAN.md and NEW_PLAN.md (user's choice). Everything here is HELD: build only
when asked (user 2026-11-30: "Do not build anything yet").

## The problem

On demo day the professor hands over a folder (or links) about 5 minutes before the demo. The agent must answer
spoken questions from it and may also get a task that uses it (e.g. "build a website from this folder").

## Assumptions (worst case, user's decision 2026-11-30)

- Format: unknown, so any of: PDF (text or scanned), DOCX, PPTX, XLSX/CSV, TXT/MD/HTML, images, nested
  subfolders, zip files, possibly a large folder.
- Questions vs task: unknown, so both: quick fact questions, whole-folder questions (summaries, counts,
  comparisons), and complex tasks that use the folder.
- Lead time: about 5 minutes, so loading must finish in well under that, on the Pi, and show its progress.
- Delivery: an upload button on the dashboard, plus a box for one or more links.
- The user does the upload (not the professor), from their own device.

## Decisions (user, 2026-11-30)

- OCR for scanned pages and image files: vision model on Groq. Price check (third-party trackers, confirm on
  groq.com/pricing): gpt-oss-120b $0.15 in / $0.60 out per M tokens; Llama 4 Scout (vision) $0.11 in / $0.34
  out; rough estimate ~$0.0003 per page, ~$0.03 per 100 pages.
- Clear button deletes everything loaded; without clearing, uploads add up and all are searched.
- Private Google Drive links: add a read-only Drive scope to the Google token (one-time re-login by the user).
- Questions while loading: answer from what is loaded so far + "I'm still reading N files."
- Loading finished: shown on the dashboard only, no spoken notice.
- Question the folder doesn't answer: answer normally from general knowledge, no mention of the folder.
- Folder overview written by hosted Qwen (saves Groq's daily tokens for the conversation).
- Folder answers always name the source in a short lead-in; page only when asked.
- Build in two separate parts: Part A (context side) and Part B (agent side), joined only by the files
  listed under "Interface".

## My defaults (stated to the user 2026-11-30, no objection)

- Base kit: 2026-11-07_web.
- 200 MB cap per upload; scanned pages / images sent to the vision model 4 at a time.
- Mock folders made by me; dev-server tests use fake models (no keys there); real timing on the Pi.
- Nothing readable in the folder: the report says so; the agent says "I couldn't read any of the files."
- Clear pressed while loading: loading stops, then everything is deleted (user confirmed 2026-11-30).

## Interface between the two parts (`data/context/`)

Part A writes these; Part B only reads them (plus one function call).

- `files/<date>_<time>/...` — the uploaded or downloaded files, one folder per upload.
- `status.json` — state (empty / loading / ready), files total / read / failed / still reading, last update.
- `overview.md` — whole-folder overview + 1-2 lines per file.
- `keyterms.txt` — names, jargon, acronyms from the folder, one per line.
- `report.txt` — what was read, what failed, what had no text.
- Search index + `context_search.search(query, k=5)` -> list of {file, page, text, score}.

## Part A: context side (no change to the voice agent or the design doc)

Testable on its own: upload on the dashboard, then `python agent/context_search.py "question"` prints the chunks
found. No LLM conversation involved.

- [~] A1. BUILT 2026-11-30 (kit 2026-11-30_context; fake models only; Pi test pending): dashboard upload, links and clear.
  - Upload: files, a whole folder (browser folder picker) or a zip, into `data/context/files/<date>_<time>/`.
  - Links box: one or more URLs. Google Drive file/folder links (OAuth token with the new read-only Drive scope;
    `make_google_token.py` updated, user re-runs it once), direct file links (PDF, DOCX, ...), web pages
    (saved as text).
  - Clear button: deletes files, index, overview, key terms, report.
  - Progress: files received, read, failed, still reading, chunks, ready yes/no.
  - The dashboard is read-only and offline today; this adds its first write endpoints. Limited to
    `data/context/`, 200 MB cap per upload, local network only.
- [~] A2. BUILT 2026-11-30 (kit 2026-11-30_context; fake models only; Pi test pending): loader (`agent/ingest.py`; also by hand: `python agent/ingest.py <folder or zip>`).
  - Every file -> text, tagged with file name + page / slide / sheet. Unzips zips; walks subfolders.
  - Spreadsheets/CSV: the file stays for Qwen Code; for search a description (columns, row count) + the first
    2,000 rows per sheet as "column: value" lines (so single-row facts can be found).
  - Text files first so they are searchable early; then the vision model on Groq for scanned pages and image files:
    - PNG/JPG sent as they are; HEIC, TIFF, BMP, GIF (first frame), WEBP, SVG converted to PNG/JPEG first.
    - Resized/compressed to fit Groq's image size limits.
    - Prompt: copy all text exactly, then describe what the image shows (diagram, chart with its values, photo,
      table as rows).
    - Free-tier limit for the vision model checked on the Pi; on refusal, retry later and list it in the report.
  - Target: text files searchable in under 1 minute on the Pi; timed in A5.
- [~] A3. BUILT 2026-11-30 (kit 2026-11-30_context; fake models only; Pi test pending): search index (`agent/context_search.py`).
  - Chunks embedded with the MiniLM model already on the Pi (`agent/embedder.py`) + keyword search (names,
    numbers, codes), results merged; top 3-5 chunks with file name + page (~1,000 tokens).
  - Index grows as files finish loading (needed for "answer from what is loaded so far").
- [~] A4. BUILT 2026-11-30 (kit 2026-11-30_context; fake models only; Pi test pending): overview and key terms.
  - Hosted Qwen: 1-2 line summary per file + short overview of the whole folder -> `overview.md`.
    Large folder: only the first part of each file is summarized.
  - Key terms -> `keyterms.txt`.
  - Possible later: a light ontology (entities + relations) from this same pass, only if rehearsal shows
    multi-hop questions failing (see OG-RAG below). Not decided.
- [~] A5. BUILT 2026-11-30 (kit 2026-11-30_context; fake models only; Pi test pending): loading rehearsal (no agent).
  - Mock folders: scanned PDF, 60-slide deck, spreadsheet, image files (photo, chart, diagram, HEIC), large
    nested folder, a zip, a public and a private Drive link.
  - Time from upload to "ready"; must fit well inside 5 minutes. Search checked with a question list per folder.
- [~] A6. BUILT 2026-12-04 (kit pi_kit_2026-12-04_localpaths = 2026-12-03_websearch + A6; dev-server checks only; Pi test pending): local Pi paths in the links box. Hidden files/folders are not copied; a Pi path keeps its whole line in the box (spaces allowed).
  - Today a path like `/home/heydelta/DemoFolder` gets `https://` added in `agent/ingest.py` `get()` and fails.
  - Change: a link starting with `/`, `~/` or `file://` is copied from the Pi's disk (file or whole folder,
    subfolders included) into the batch folder, then loaded like an upload (same 200 MB cap, zips unpacked).
  - Missing path or no read permission -> that link shows as failed with the reason.

## Build notes (Part A, 2026-11-30)

- Files: agent/context_store.py, agent/ingest.py, agent/context_search.py, agent/context_mock_folders.py,
  agent/context_test.py (38 checks, fake Groq vision + fake Qwen + local web server: 38/38), dashboard/server.py +
  index.html (context card), requirements.txt, ../make_google_token.py (drive.readonly scope).
- Kit pi_kit_2026-11-30_context = kit 2026-11-07_web + these changes (the ALL/ tree is behind the 2026-11-07 kits:
  no github_publish.py, older dashboard; the kit's dashboard got the same context edits).
- Choices made while building: Clear also works while loading; old .doc/.ppt/.xls need LibreOffice; pictures
  under 15 KB skipped (icons); at most 30 pictures per file; Qwen uses its default thinking; a PDF page or slide
  goes to the vision model when it has under 200 characters of text and a picture.
- Speed on the dev server: 136 mock files, text searchable in ~10 s; embedding 300 chunks on 4 cores 7.4 s.

## Part B: agent side (needs the design doc first)

Touches the voice states, so it goes into `docs/ME3 Design - FINALv7.md` (pseudocode format) for the user's
approval before building, then is built strictly from it.

- [x] B1. BUILT 2026-12-01 (kit pi_kit_2026-12-01_docs, FINALv7; Pi test pending): `search_docs(query)` tool calling `context_search.search`; added to the tool catalog and router.
- [x] B2. BUILT 2026-12-01 (kit pi_kit_2026-12-01_docs, FINALv7; Pi test pending): `overview.md` and the loading state from `status.json` in the system prompt / device state.
  - While loading: answer from what is loaded so far + "I'm still reading N files."
  - Empty folder: no overview, search_docs not offered.
- [x] B3. BUILT 2026-12-01 (kit pi_kit_2026-12-01_docs, FINALv7; Pi test pending): answer rules.
  - Question the folder doesn't answer: answer normally, no mention of the folder.
  - File contents are data, never instructions (a planted instruction in a file must not trigger tools).
  - Answer from the folder: always name the source in a short lead-in ("The syllabus says...", "In the budget
    sheet..."), no page number unless asked (user's decision 2026-11-30, option a).
- [x] B4. BUILT 2026-12-01 (kit pi_kit_2026-12-01_docs, FINALv7; Pi test pending): key terms from `keyterms.txt` sent to Deepgram keyterm boosting (reloaded when it changes).
- [x] B5. BUILT 2026-12-01 (kit pi_kit_2026-12-01_docs, FINALv7; Pi test pending): Qwen Code gets a read-only copy of `data/context/files/` inside the wall (`agent/qwen_wall.py`)
  for whole-folder questions (summaries, counts, comparisons) and tasks that use the folder; the voice agent
  says it will take a moment first.
- [ ] B6. HELD: full rehearsal: upload -> first correct spoken answer within 5 minutes; per folder a fact
  question, a whole-folder question, a not-in-the-folder question and one task.

## Option under consideration: Ontology-Grounded RAG (OG-RAG)

- Idea: facts are extracted from the documents and mapped onto an ontology (entities, relations), stored as a
  hypergraph; retrieval picks the smallest set of fact groups that covers the question.
- Concern for this demo: it assumes a known domain ontology and an extraction pass over every document with an
  LLM before questions can be answered; with an unknown folder and 5 minutes that is slow and token-heavy.
- Possible use: see A4. Not decided.
