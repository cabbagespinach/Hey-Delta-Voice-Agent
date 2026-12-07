PI TEST KIT - 2026-12-05_v21 (kit 2026-12-05_v20 + design doc FINALv21: today's date in builds, date check)
==========================================================================================================

WHAT'S NEW (vs 2026-12-05_v20)   docs/ME3 Design - FINALv21.md, last section
  D1. Every build's instructions start with today's date (from the Pi's clock at each start/restart) and say to
      describe events dated before today as done and to give the date of figures that aren't current.
  D2. P1: the same date check for the voice, against the date at the start of <device_state>.
  Changed files: agent/task_agent.py, agent/design_prompts.py.
  Checked offline: build instructions start with the date (wall and no wall; a clock set to 6 December gives
  "Sunday, 6 December 2026"); P1 has the D2 sentence after S3. Real LLM: first test on the Pi.

PI TEST
  cd ~ && unzip -o pi_kit_2026-12-05_v21.zip && cd ~/pi_kit_2026-12-05_v21 && source /home/heydelta/ME3/ME3/bin/activate && cp ~/pi_kit_2026-12-05_v20/data/preferences.json data/ 2>/dev/null; cp -r ~/pi_kit_2026-12-05_v20/tasks . 2>/dev/null; python agent/me3_voice.py --start-on
  Check the Pi's clock first (date). Then ask for the Beverages web page with 7-Eleven's current store count
  (RAG Test 5 Build 2): the 5,000th store should be described as opened, not scheduled. Also ask "How many
  7-Eleven stores are in the Philippines now?"

PI TEST KIT - 2026-12-05_v20 (kit 2026-12-04_v19 + design doc FINALv20: source rule, current facts, web results)
=================================================================================================================

WHAT'S NEW (vs 2026-12-04_v19)   docs/ME3 Design - FINALv20.md, last section
  S1-S3. P1: files -> files; real world -> web_search (the files never answer it); both -> each for its part.
         Example: "How many 7-Eleven stores are in the Philippines?" -> web_search, not the directory's 88.
         Current/latest facts: always web_search again, even if answered earlier, with the month and year.
  S4. web_search no longer includes Tavily's answer: only the 8 results.
  S5. The log shows the whole web_search result (other tools: still 700 characters).
  Changed files: agent/design_prompts.py, agent/me3_agent.py, mcp_servers/tools/web.py.
  Checked offline: S1-S5 9/9 + v17 checks. Real LLM / Tavily: first test on the Pi.

PI TEST
  cd ~ && unzip -o pi_kit_2026-12-05_v20.zip && cd ~/pi_kit_2026-12-05_v20 && source /home/heydelta/ME3/ME3/bin/activate && cp ~/pi_kit_2026-12-04_v19/data/preferences.json data/ 2>/dev/null; cp -r ~/pi_kit_2026-12-04_v19/tasks . 2>/dev/null; python agent/me3_voice.py --start-on
  Then ask: "How many 7-Eleven stores are in the Philippines now?" and ask it again (expected: web_search both
  times, about 5,000), then RAG Test 5 Q1 (files only) to check the files are still used.

PI TEST KIT - 2026-12-04_v19 (kit 2026-12-04_v18 + design doc FINALv19: web_search 8 results)
=========================================================================================

WHAT'S NEW (vs 2026-12-04_v18)   docs/ME3 Design - FINALv19.md, last section
  The voice agent's web_search asks Tavily for 8 results (was 3) and gives all 8 to the LLM.
  Changed file: mcp_servers/tools/web.py (one line). Checked offline: 8 requested, 8 shown.

PI TEST
  cd ~ && unzip -o pi_kit_2026-12-04_v19.zip && cd ~/pi_kit_2026-12-04_v19 && source /home/heydelta/ME3/ME3/bin/activate && cp ~/pi_kit_2026-12-04_v18/data/preferences.json data/ 2>/dev/null; cp -r ~/pi_kit_2026-12-04_v18/tasks . 2>/dev/null; python agent/me3_voice.py --start-on
  Then ask: "How many 7-Eleven stores are in the Philippines now?" (expected: about 5,000).

PI TEST KIT - 2026-12-04_v18 (kit 2026-12-04_v17 + design doc FINALv18: 2 build fixes)
====================================================================================

WHAT'S NEW (vs 2026-12-04_v17)   docs/ME3 Design - FINALv18.md, last section
  B1. Builds are told to check every script in their pages with node --check before finishing (walled-in builds).
  B2. Builds can read earlier builds: the tasks folder is shown read-only as previous/ in the build's folder
      (without the wall: an extra include directory), and the instructions say to use it when the task refers to
      something made before.
  Changed files: agent/task_agent.py, agent/qwen_wall.py. Nothing else changed (data/me4, tools, prompts as v17).
  Checked on the dev server: the generated wall mounts and instructions (previous/ read-only, context/, node
  check text); v17 checks 8/8. Not run inside the wall here (no bwrap on the dev server): first real test on the Pi.

PI TEST
  cd ~ && unzip -o pi_kit_2026-12-04_v18.zip && cd ~/pi_kit_2026-12-04_v18 && source /home/heydelta/ME3/ME3/bin/activate && cp ~/pi_kit_2026-12-04_v17/data/preferences.json data/ 2>/dev/null; cp -r ~/pi_kit_2026-12-04_v17/tasks . 2>/dev/null; python agent/me3_voice.py --start-on
  (tasks/ is copied so the earlier builds, e.g. branch_staff_summary.xlsx, are there.) Then ask again for the
  website from the branch staff Excel file: the page should show the island totals and work.

PI TEST KIT - 2026-12-04_v17 (kit 2026-12-04_v16 + design doc FINALv17: prepared ME4 knowledge, no fallback)
=================================================================================================================

WHAT'S NEW (vs 2026-12-04_v16)   docs/ME3 Design - FINALv17.md, section "Prepared ME4 knowledge"
  K1. data/me4/ is shipped in the kit, made before demo day from the 6 ME4 files (agent/me4_prepare.py):
      me4.db (SQLite): both inventories with every Excel formula computed (no LibreOffice re-save needed), the
      other sheets with their real headers, Sales Analysis split into its 3 tables, the 88 directory branches as a
      table, courses + prerequisites, the org chart, aliases (San Juan Corner = PHB-5524 = SE7-STORE-001) and the
      2 known conflicts. text/ = the 4 text documents; files/ = the 6 originals.
      Check it:  python agent/me4_check.py      (19 numbers from RAG Tests 4 and 5; all 19 right on the dev server)
  K2. New tools: lookup(text) (exact names, e.g. both 330 ml Coca-Cola cans), query(sql) (adds a known conflict
      to any result that touches it), read_document(name). The prompt lists every table and column (<documents>).
      Try by hand:  python agent/me4_data.py lookup "coca-cola 330 ml"
                    python agent/me4_data.py query "SELECT ..."
  K3. The same tool call twice in one request is not run again ("Already done; the result is above").
      Builds (Qwen Code) get data/me4 read-only as context/ in their folder.
  K4. New P1 Documents rules (lookup first, same item in each table, every number by query, fictional files ->
      web_search for real-world facts, answer every part).
  K5. Removed: the dashboard's context folder card, ingest.py and the search index, search_docs, query_tables,
      analyze_documents, "Also in other files" and its --also-* options, design tests ITEM 6 and 7.
      Deepgram key terms: fixed list data/me4/keyterms.txt (100: store/people names, categories, branch towns).
  Checked on the dev server: me4_check 19/19; FINALv11 fake-LLM checks 20/23 (the 3 misses test the removed P1
  text and analyze_documents); v17 checks 8/8 (repeat blocked, tools, <documents>, P1, lookup, conflict note,
  read_document). Real-LLM test NOT done here (the dev server's Groq key is expired): first test is on the Pi.

PI TEST
  cd ~ && unzip -o pi_kit_2026-12-04_v17.zip && cd ~/pi_kit_2026-12-04_v17 && source /home/heydelta/ME3/ME3/bin/activate && cp ~/pi_kit_2026-12-04_v16/data/preferences.json data/ 2>/dev/null; python agent/me4_check.py && python agent/me3_voice.py --start-on
  Then RAG Test 5 (docs/rag_test_5_me4_short.md), Q1-Q10. No loading, no Clear, no re-save. In the log, check
  lookup + query for Q2, Q5, Q9; query on branches for Q3, Q4; the conflict note for Q1; web_search for Q6-Q8, Q10.


PI TEST KIT - 2026-12-04_v16 (kit 2026-12-04_v15 + design doc FINALv16: hybrid document reading)
==================================================================================================

WHAT'S NEW (vs 2026-12-04_v15)   docs/ME3 Design - FINALv16.md, section "RAG Test 5 analysis"
  H1. Text files up to about 25,000 tokens are read WHOLE (search_docs with file, no query; was 6,000), with
      "Also in other files" added. The context block shows each file's size in tokens.
  H2. Every spreadsheet sheet becomes a table in data/context/tables.db (SQLite) when the folder is loaded.
  H3. New tool query_tables(sql): one read-only SELECT, at most 50 rows; no match -> the closest names.
      The context block lists every table with its columns and 3 sample values (ME4: about 2,000 tokens).
      Try it by hand:  python agent/context_tables.py              (the table list)
                       python agent/context_tables.py "SELECT ..."  (a query)
  P1 (recommendations 2-4): real-world facts need web_search (a fictional document never answers them);
      check every part of the question is answered, else search again; never estimate numbers; spreadsheet
      data -> query_tables; sums over text entries -> analyze_documents.
  Changed files: agent/ingest.py, context_search.py, me3_agent.py, design_prompts.py; new agent/context_tables.py;
  docs/rag_test_5_me4_short.md (the test). No setup change (SQLite is part of Python).

  IMPORTANT: Clear and load ME4 again (the tables are made by the loader).

  Checked on the dev server (ME4 loaded with this loader): 15 tables; the queries for RAG Test 5 Q2 (43.41 /
  45.43), Q5 (706), Q9 (80,329.56, 28 items) and the biggest category return the expected answers; a misspelled
  name gets the closest names; non-SELECT and 2 statements refused; database read-only; the directory is read
  whole (San Juan Corner opened 2022-08-23) with the workbook's Store Info (Maria Santos) under "Also in other
  files"; 21/21 checks; FINALv11 checks 24/24; context_test 38/38. Whether the LLM picks query_tables and
  writes good SQL: Pi test.

PI TEST
  cd ~ && unzip -o pi_kit_2026-12-04_v16.zip && cd ~/pi_kit_2026-12-04_v16 && source /home/heydelta/ME3/ME3/bin/activate && cp ~/pi_kit_2026-12-04_v15/data/preferences.json data/ 2>/dev/null; python agent/ingest.py --clear && python agent/ingest.py ~/ME4 && python agent/me3_voice.py --start-on
  Then RAG Test 5 (docs/rag_test_5_me4_short.md), Q1-Q10. In the log, check which tool each answer used
  (query_tables for Q2, Q5, Q9; search_docs with file for Q1, Q6; web_search for Q6, Q7, Q8, Q10).

-------------------------------------------------------------------------------------------------
Earlier notes (2026-12-04_v15):

PI TEST KIT - 2026-12-04_v15 (kit 2026-12-04_v14 + design doc FINALv15)
=========================================================================

WHAT'S NEW (vs 2026-12-04_v14)   docs/ME3 Design - FINALv15.md = FINALv14 + these
  A. A note right under "Also in other files" in the search_docs result: "Check these too: if any of them gives
     a different value for what was asked, the files disagree; say so and give each value with its file."
     (v14 Pi test: the result had Maria Santos, the LLM still said only Glenn Borja.)
  B. Loader: a label/value sheet (first row 2 or fewer filled cells, and 80% of rows 2 or fewer) is written as
     "label: value" lines without column names, e.g. "Store Manager: Maria Santos". Other sheets as before.
  Also changed (needed after B, measured on ME4):
     - each other file: its best part by keywords is tried first, then its best part by meaning
     - default thresholds now --also-dense 0.45 --also-keywords 0.7 --also-keywords-dense 0.15
  Changed files: agent/ingest.py, context_search.py, me3_agent.py, me3_voice.py, design_tests.py, also_check.py.

  IMPORTANT: Clear the context folder and load ME4 again (B changes how sheets are read). Wait for "ready".

  Checked on the dev server (ME4 loaded with this loader): 8 wordings of the manager question, both searches
  inside the branch directory (the 2 Pi-log calls) and folder-wide, all return Glenn Borja + Maria Santos;
  10 unrelated questions get no extras (dean -> flowchart page and supplier -> Mighty Mart suppliers are
  related extras); 20 checks pass; FINALv11 checks 24/24; context_test 38/38. The LLM's use of the note is not
  testable here (no LLM key): Pi test.

PI TEST
  1. Unzip, start the dashboard and the agent as in RUN below (this kit's name). Dashboard: Clear, load ME4,
     wait for "ready".
  2. Ask: "Who is the manager of San Juan Corner" -> both names and that the files disagree.
  3. If it misses: in the log, check the tool result size (about 6,000+ characters = Store Info was added) and
     run python agent/also_check.py --file 7-11_Branch_Directory.docx "<the query from the log>".

-------------------------------------------------------------------------------------------------
Earlier notes (2026-12-04_v14):

PI TEST KIT - 2026-12-04_v14 (kit 2026-12-04_v13 + design doc FINALv14)
=========================================================================

WHAT'S NEW (vs 2026-12-04_v13)   docs/ME3 Design - FINALv14.md = FINALv13 + these
  1. "Also in other files" now runs on EVERY search_docs call, also when the LLM searches inside one file
     (then: every file except that one). In the v13 Pi test the LLM searched only 7-11_Branch_Directory.docx,
     so the workbook was never checked.
  2. Keyword cutoff 0.6 -> 0.5 (the LLM's query "San Juan Corner" gives the Store Info sheet 0.555).
  3. The three thresholds are start-up options (me3_voice.py and design_tests.py):
       --also-dense 0.45            add a file's best part if its meaning match >= this
       --also-keywords 0.5          ... or if its keyword score >= this x the folder's best keyword score
       --also-keywords-dense 0.25   ... together with meaning match >= this
     Lower = more extras (more contradictions caught, more unrelated pages). Takes effect on restart.
     With tmux: bash agent/run_detached.sh --also-keywords 0.45
  4. agent/also_check.py: prints the scores for a typed query, ADDED / dropped per file, without the agent:
       python agent/also_check.py "San Juan Corner"
       python agent/also_check.py --file "branch directory" "San Juan Corner"
       python agent/also_check.py --also-keywords 0.45 --also-keywords-dense 0.2 "San Juan Corner"
  Changed files: agent/context_search.py, me3_agent.py, me3_voice.py, design_tests.py; new agent/also_check.py.
  No reload needed if ME4 was already loaded with v13 (the loader did not change).

  Checked on the dev server (ME4): the exact call from the Pi log, search_docs(file=7-11_Branch_Directory.docx,
  query="San Juan Corner"), now returns Glenn Borja + Maria Santos; 6 wordings of the manager question all return
  both; 5 unrelated questions get no extras (the dean question adds the course flowchart, the distribution-center
  question adds the Store Info sheet: related, harmless); flags reach the search; FINALv11 checks 24/24;
  context_test 38/38. Close margin: the Store Info's meaning match for "San Juan Corner" is 0.271 (guard 0.25).

PI TEST
  1. Start as in the RUN section below (this kit's name). If ME4 was loaded with v12 or older: Clear, load again.
  2. Ask: "Who's the manager of seven Eleven San Juan Corner" -> both names, and that the files disagree.
  3. If it misses, copy the search_docs query from the log and run: python agent/also_check.py [--file ...] "<query>"

-------------------------------------------------------------------------------------------------
Earlier notes (2026-12-04_v13):

PI TEST KIT - 2026-12-04_v13 (kit 2026-12-04_v12 + design doc FINALv13)
=========================================================================

WHAT'S NEW (vs 2026-12-04_v12)   docs/ME3 Design - FINALv13.md = FINALv12 + these
  A. Loader: a small spreadsheet sheet (50 rows or fewer, about 4,000 characters or less) is one search part,
     never cut, so a name and its facts stay together (ME4: the 7-Eleven Store Info sheet with Maria Santos).
  B. search_docs (folder-wide, no file): after the 5 best parts, "Also in other files" adds the best part of
     each other file that matches well enough. Done by the code, not the LLM. Thresholds (agent/context_search.py,
     set from the ME4 tests): meaning match >= 0.45, or keyword score >= 0.6 of the folder's best with meaning
     match >= 0.25.
  ITEM 9 in design_tests.py: "Who is the store manager of 7-Eleven San Juan Corner?" (file not named).
  Changed files: agent/ingest.py, context_search.py, me3_agent.py, design_tests.py. No setup change.

  IMPORTANT: Clear the context folder and load ME4 again (fix A only applies to newly loaded files).

  Checked on the dev server (ME4 loaded with the new loader): the ITEM 9 question and "San Juan Corner branch
  manager" now return both Glenn Borja and Maria Santos; 5 unrelated ME4 questions get no extras; 12/12 new
  checks; FINALv11 fake-LLM checks 24/24; context_test 38/38. Real-LLM and voice tests pending on the Pi.

PI TEST
  1. Unzip and start as in the RUN section below (use this kit's name). Dashboard: Clear, then load ME4
     (re-saved 7-Eleven workbook, kept as .xlsx), wait for "ready".
  2. Ask by voice: "Who is the store manager of 7-Eleven San Juan Corner?"
     Expect both names (Glenn Borja in the directory, Maria Santos in the workbook) and that the files disagree.
  3. python agent/design_tests.py --only 8,9 --me4 ~/ME4 --llm groq
  4. Watch for answers that mention an unrelated file: that means the thresholds are too low.

-------------------------------------------------------------------------------------------------
Earlier notes (2026-12-04_v12):

PI TEST KIT - 2026-12-04_v12 (kit 2026-12-04_v11 + design doc FINALv12)
=========================================================================

WHAT'S NEW (vs 2026-12-04_v11)   docs/ME3 Design - FINALv12.md = FINALv11 + these
  1. P1: "If the documents disagree with each other, say so: give each value and the file it comes from."
  2. analyze_documents: Qwen Code is told the same (every analysis).
  3. P1: "The files may describe the same thing with different names (for example, a store code in one file
     and a branch name in another) and may contradict each other: before answering a fact, look for it in
     every file that could mention it, using each file's own name for it."
  4. search_docs(file + query): searches only inside that file (5 best parts, any file length). File without a
     query: the whole short file, as before. File names also match loosely ("branch directory" =
     7-11_Branch_Directory.docx).
  5. P1: "to search inside one file, use search_docs with its file and a query."
  6. design_tests.py ITEM 8 (contradicting documents, ME4 folder: --me4 <folder on the Pi or Drive link>,
     default ~/ME4).
  Changed files: agent/me3_agent.py, context_search.py, design_prompts.py, task_agent.py, design_tests.py.
  No setup change.
  Checked on the dev server: on the ME4 index, searching inside 7-11_Branch_Directory.docx for "San Juan Corner
  branch manager" finds Glenn Borja, inside the workbook "store manager" finds Maria Santos (the folder-wide
  search finds only one of them); 14/14 search + text checks; FINALv11 fake-LLM checks 24/24; context_test
  38/38. Real-LLM and voice tests pending on the Pi.

PI TEST
  1. Unzip and start as in the RUN section below (use this kit's name). Copy the ME4 folder to the Pi
     (e.g. ~/ME4) and load it on the dashboard (Pi path in the links box), wait for "ready".
     Re-save 7-11_Store_Inventory_v2_no_circular_refs.xlsx in Excel/LibreOffice first (keep .xlsx), so its
     formula results are stored.
  2. python agent/design_tests.py --only 8 --me4 ~/ME4 --llm groq   (or your usual --llm)
     Expect: both Maria Santos and Glenn Borja, and that the files disagree. In the log: a search_docs call
     with "file" set to the branch directory.
  3. By voice: RAG Test 4 (docs/rag_test_4_me4.md on the dev server).

-------------------------------------------------------------------------------------------------
Earlier notes (2026-12-04_v11):

PI TEST KIT - 2026-12-04_v11 (kit 2026-12-04_oomfix + design doc FINALv11)
============================================================================

WHAT'S NEW (vs 2026-12-04_oomfix)   docs/ME3 Design - FINALv11.md = FINALv10 + these
  A  Reply too long / reasoning / junk: the second LLM call now says what was wrong ("Your reply was 85 words;
     the limit is 60. Give the same answer in 60 words or fewer."). Also for P4 questions and P5 acks.
  B  Still too long after that: the whole sentences that fit are said, not "Done." ("Done." only when the
     second output has junk / reasoning or is empty).
  C  Word limit 100 (not 60) for a request that called search_docs or web_search.
  D  1.1.6: a new input is checked (P2) against the newest earlier request whose reply hasn't started being
     spoken (tool running, analyze_documents, reply being drafted or waiting). Related: the earlier one is
     dropped and both parts go to the LLM as one input. Not related or P2 fails: both handled as before.
     Builds and paused replies are never combined this way. Adds ~0.5-1 s while a reply is still waiting.
  E  Every P1 call lists the user's other unanswered inputs (<unanswered_inputs>); P1 says to read a cut-off
     question together with its earlier part.
  H  The device state starts with today's date and time.
  I  analyze_documents: documents can be out of date; for the latest / current fact Qwen always checks the web.
  J  analyze_documents gets the user's question word for word (tool description + P1).
  P1 web line: "If the documents don't answer the question, or the question asks for the latest or current
     fact, use web_search ..." (replaces "answer normally"). General questions while a folder is loaded may
     now get a web search (+1-2 s).
  design_tests.py: ITEM 7 (RAG Test 3 question 1 said in 3 parts with pauses). ITEM 1's note updated.
  Changed files: agent/me3_agent.py, reply_cleanup.py, design_prompts.py, task_agent.py, design_tests.py.
  No setup change.
  Checked on the dev server with a scripted fake LLM (no working LLM key there): 24/24 (A, B, C, D yes / no /
  P2 failing / waiting reply, E, H, I, J); context_test 38/38. Real-LLM and voice tests pending on the Pi.

PI TEST
  1. Unzip and start as in the RUN section below (use this kit's name). Load RAG Test 1 on the dashboard
     (all 12 files "read").
  2. python agent/design_tests.py --only 7 --llm groq        (or your usual --llm; --rag <Pi path> if you
     copied the folder to the Pi). Expect: 1 reply, no "Done.", Sentinel-2C (September 2024).
  3. By voice: RAG Test 3 Q1 and Q2 (docs/rag_test_3_complex.md on the dev server), pausing mid-question.
     In the log: "[P2 (1.1.6): ... yes]" then one combined LLM call; no "Done." after "reply cleanup".
  4. Also re-run ITEM 1 and ITEM 3 (consecutive inputs, barge-ins), since D changes how inputs combine.

-------------------------------------------------------------------------------------------------
Earlier notes (2026-12-04_oomfix):

PI TEST KIT - 2026-12-04_oomfix (kit 2026-12-04_localpaths + out-of-memory fix; design doc unchanged, FINALv10)
================================================================================================================

WHAT'S NEW (vs 2026-12-04_localpaths)
  Loader out-of-memory fix: the Pi killed the loader (kernel "Out of memory", 2.5 GB) on RAG Test 1/2404.03936v2.pdf
    (38 pages, 382 chunks). Cause: embeddings made 256 chunks at a time. Now 16 at a time (agent/embedder.py).
  Dev server, same PDF: peak memory 2.46 GB -> 353 MB, same speed. context_test 38/38. Pi test pending.
  Only change: agent/embedder.py (one line). No setup change. Your loaded context is in the OLD kit folder:
    load the folder again in this kit.

PI TEST
  1. Unzip and start as in the RUN section below (use this kit's name).
  2. Dashboard -> Clear -> paste the RAG Test 1 Drive folder link -> Load links.
  3. Wait until all 12 files say read (none waiting / reading). Check nothing was killed:
       journalctl -k -b | grep -iE "out of memory|killed process"      # expect no output
  4. Ask by voice about something in 2404.03936v2.pdf.
  Note: the top badge can say "ready" even if the loader stopped; check the file list (not fixed in this kit).

-------------------------------------------------------------------------------------------------
Earlier notes (2026-12-04_localpaths):

PI TEST KIT - 2026-12-04_localpaths (kit 2026-12-03_websearch + A6 only; design doc unchanged, FINALv10)
=========================================================================================================

WHAT'S NEW (vs 2026-12-03_websearch)   CONTEXT_FOLDER_PLAN.md step A6
  Dashboard links box also takes paths on the Pi: /home/heydelta/DemoFolder, ~/DemoFolder, file:///...
    A file or a whole folder (subfolders included) is copied from the Pi's disk into the context folder,
    then loaded like an upload (same 200 MB cap, zips unpacked, indexed, searchable).
  One path per line; folder names with spaces are fine (web links still split on spaces as before).
  Fails with the reason shown on the dashboard: not found, no read permission, over the cap, or the
    context folder itself. Hidden files and folders (.env, .git, ...) are not copied.
  Also from the terminal: python agent/ingest.py --links /home/heydelta/DemoFolder
  Changed files: agent/ingest.py, dashboard/index.html, dashboard/server.py (doc line). No setup change.
  Checked on the dev server: context_test 38/38; a local folder with a space in its name loaded via the
    dashboard endpoint and found by search; missing / unreadable / hidden / cap / context-folder cases fail
    with the right message. Pi test pending.

PI TEST
  1. Unzip and start as in the RUN section below (use this kit's name).
  2. Make a test folder:  mkdir -p "/home/heydelta/Demo Folder" && cp <some pdf/docx> "/home/heydelta/Demo Folder"/
  3. Dashboard -> links box -> /home/heydelta/Demo Folder -> Load links. Expect "saved: Pi disk: N file(s)", then ready.
  4. Ask by voice about something in those files.

-------------------------------------------------------------------------------------------------
Earlier notes (2026-12-03_websearch):

PI TEST KIT - 2026-12-03_websearch (kit 2026-12-02_quiet_docs + 3 changes; design doc FINALv10)
=================================================================================================

WHAT'S NEW (vs 2026-12-02_quiet_docs)   docs/ME3 Design - FINALv10.md = FINALv9 + these 3 (Basics 5 and 6)
  1. Reply on an analyze_documents result: word limit 100 (other replies stay at 60).
  2. web_search is offered on every LLM call (no longer left to the router).
  3. analyze_documents: Qwen Code is told to look up facts the documents don't have on the web
     (websearch command, web_fetch). Only walled in; without the wall it has no web tools.
  No setup change. Checked on the dev server with stubs only (no LLM, Qwen or Tavily key): the tool list
  always has web_search; an 80-word reply on an analysis result is kept, on anything else it is asked again.
  Pi test: RAG Test 2 questions in docs/rag_test_2_qa_pairs.md (not in this kit; on the dev server).

-------------------------------------------------------------------------------------------------
Earlier notes (2026-12-02_quiet_docs):

PI TEST KIT - 2026-12-02_quiet_docs (kit 2026-12-02_quiet + the context folder; design doc FINALv9)
=====================================================================================================

Kit 2026-12-02_quiet (talk-through + "quiet", FINALv8) plus the context folder, as in the earlier kits:
  Part A (from 2026-11-30_context): the dashboard's "Context folder" card and the loader (agent/ingest.py).
  Part B (from 2026-12-01_docs, without its "stop" changes): the agent uses the folder.
docs/ME3 Design - FINALv9.md = FINALv8 + the context folder (Basics 5 tools, Basics 8, P1 "Documents:", ITEM 6).

WHAT'S NEW (vs 2026-12-02_quiet)
  Dashboard: upload files / folders / zips, or links (Google Drive, Docs, web pages); Clear. The loader reads
    every file, uses the Groq vision model for scans and pictures, and Qwen for an overview + key terms.
  Every LLM call gets <context_folder>: ready / loading (files still being read), the overview, the file list.
  search_docs(query, file): the 5 best parts with file + page; with file, the whole short file.
  analyze_documents(question): Qwen Code goes through the whole folder (totals, summaries, comparisons); the
    answer comes when it finishes. Listed in task_status / cancel_task.
  Builds and analyze_documents see the folder read-only; builds also get the last 2 search results
    ("From the conversation").
  P1: the "Documents:" rules (nothing else in the prompts changed).
  Deepgram gets the folder's key terms (names in your documents are transcribed right).
  requirements.txt: pillow>=11.1,<13 and pillow-heif<1.9 (the versions that install without conflicts).
  design_tests.py: ITEM 6.
  Device state: an analyze_documents task is no longer listed once its answer has been spoken (fix: the
    agent repeated an earlier document answer at the end of an unrelated reply).

SETUP (once, in the venv)
    source /home/heydelta/ME3/ME3/bin/activate
    pip install pymupdf python-docx openpyxl "pillow>=11.1,<13" "pillow-heif<1.9"
  (Already done if you set up 2026-11-30_context.) Drive folder links need the Google token with Drive access
  (you made it already: /home/heydelta/.secrets/google_token.json).

RUN
    scp pi_kit_2026-12-02_quiet_docs.zip heydelta@<pi-ip>:~/
    cd ~ && unzip -o pi_kit_2026-12-02_quiet_docs.zip && cd ~/pi_kit_2026-12-02_quiet_docs
    source /home/heydelta/ME3/ME3/bin/activate
    cp ~/pi_kit_2026-12-02_quiet/data/preferences.json data/ 2>/dev/null     # your name / preferences
    python dashboard/server.py             # terminal 1, open http://<pi-ip>:8080
    python agent/me3_voice.py --start-on   # terminal 2

WHAT TO TRY
  A. python agent/context_test.py                               # expect 38/38 (the BrokenPipe lines are harmless)
  B. python agent/context_mock_folders.py, copy results/context_mock/ to the laptop, then on the dashboard:
     Clear, upload 1_scanned_pdf and 3_spreadsheet, wait for "ready", and ask by voice:
       "When is the final exam?"  "Which page is that on?"  "What is the capital of Japan?"
       "How much do the hardware items in the budget add up to?"  (going through the documents, then the total)
       "Make me a simple web page announcing the final exam date"
  C. Text level: python agent/design_tests.py --only 6 --llm groq   (and --only 5 for quiet)
  D. Quiet and talk-through as in 2026-12-02_quiet (below).

WHAT TO SEND BACK
  results/me3_voice_<date>_<time>.txt, results/design_tests_<date>_<time>.txt, results/task_logs/.

TESTED
  Dev server only: context_test.py 38/38; the quiet and build-stage checks of 2026-12-02_quiet (fake LLM) pass
  again; search_docs and analyze_documents are offered, search_docs answers on an empty folder. Not run with the
  real LLM, Qwen, Deepgram or bwrap.

The context folder's own README (2026-11-30_context) is in docs/KIT_README_2026-11-30_context.txt.

Below: the 2026-12-02_quiet README.

PI TEST KIT - 2026-12-02_quiet (kit 2026-11-07_web + talking through speech + "quiet"; design doc FINALv8)
==========================================================================================================

Kit 2026-11-07_web plus docs/ME3 Design - FINALv8.md (= FINALv4 + the changes below). No context folder,
no "stop" changes. Prompts P1-P5 are unchanged from 11-07_web.

WHAT'S NEW
  - While the agent speaks a reply, your speech no longer stops it. The transcript goes to the LLM and the
    agent keeps talking:
      IGNORE (chatter)          -> keeps talking
      a tool call or a reply    -> pauses then (paused, latest number, 3 words or fewer left = spoken),
                                   then handles it
  - "quiet" / "quiet please" (the whole input; case and punctuation ignored) is matched by the program,
    never sent to the LLM, in every state:
      stops the voice at once and removes the reply being spoken plus every paused or waiting reply
      (the spoken part goes into the history). Builds and requests still being worked on keep going.
      Nothing is said afterwards. Nothing speaking or waiting -> ignored.
      It never mutes, stops music or the alarm, or does anything else. Fixed messages (alerts,
      "Sorry, that request failed", "Okay, cancelled.") are not stopped.
  - stop_speaking is no longer one of the LLM's tools. "Stop", "be quiet" etc. are normal requests.
  - Build questions / acknowledgment: also talk through. Your words go to P2 while the voice keeps going:
      <no> (unrelated)   -> keeps talking; after the acknowledgment the build launches
      <yes> (added)      -> stops; a new acknowledgment with your addition, then the launch
      <cancel>           -> stops; "Okay, cancelled."
      "quiet"            -> stops without the P2 check (can't cancel the build); the build launches as planned
  - design_tests.py: new ITEM 5 (chatter is ignored, a question pauses, then "Quiet" clears everything).

SETUP
  None. Same packages as 2026-11-07_web.

RUN
    scp pi_kit_2026-12-02_quiet.zip heydelta@<pi-ip>:~/
    cd ~ && unzip -o pi_kit_2026-12-02_quiet.zip && cd ~/pi_kit_2026-12-02_quiet
    source /home/heydelta/ME3/ME3/bin/activate
    cp ~/pi_kit_2026-11-07_web/data/preferences.json data/ 2>/dev/null

WHAT TO TRY
  A. python agent/design_tests.py --only 5,3,4 --llm groq
  B. python agent/me3_voice.py --start-on
     1. "Explain to me how Evolution works". While it answers: chatter (keeps talking), then a question
        (pauses after a moment, answers), then "quiet" (stops, nothing said, the paused answer doesn't return).
     2. Play music, ask something long, say "quiet": only the voice stops, the music keeps playing.
     3. "Quiet" with nothing being said: nothing happens.
     4. "Make me a website for my bakery", say "quiet" during a question and during the acknowledgment:
        the voice stops and the build still launches. Chatter during a question: it keeps asking.

WHAT TO SEND BACK
  results/design_tests_<date>_<time>.txt and results/me3_voice_<date>_<time>.txt.

TESTED
  Dev server only, with a fake LLM (no real LLM, Deepgram or speaker): ITEM 5 flow, "Quiet please." with
  nothing speaking, "Be quiet" going to the LLM; during a build: chatter during a question (<no>, kept
  talking), "quiet" during a question (stopped, no P2 call), an addition during the acknowledgment (<yes>,
  stopped, new acknowledgment, launched with it).

Below: the 2026-11-07_web README.

PI TEST KIT - 2026-11-07_web (kit 2026-11-07_github + Qwen Code can search the web + gets your saved preferences)
====================================================================================================================

Kit 2026-11-07_github with TWO changes to the builds (the conversation logic and the prompts P1-P5 are unchanged):

1. QWEN CODE CAN USE THE WEB (only when it runs walled in, the normal mode: "walled in, shell on" in the log)
   - websearch "query": a shell command inside the wall. It asks the agent's key relay (outside the wall), which
     adds TAVILY_API_KEY and calls Tavily. The Tavily key never enters the wall. (Qwen Code's own web_search only
     works with Alibaba DashScope, so it stays off.)
   - web_fetch: Qwen Code's own tool, reads a page by its URL.
   - Its instructions say: search only when the task needs facts it doesn't have, a few searches at most; the
     finished page must still work offline. Searches count toward its 60 tool calls / 14 minutes.
   - In the fallback mode ("own sandbox, no shell") there is no web, as before.
2. QWEN CODE GETS ALL YOUR SAVED PREFERENCES, after your words:
       <your inputs>

       About the user (their saved preferences): The user's name is ...; Likes ...; ...
   Same file the main LLM uses (data/preferences.json). All of them, every build (not only personal websites);
   it is not told to leave any out. Remember the sites are published publicly on GitHub Pages.
   The questions, acknowledgments and task_status still show only your own words.

Changed files: agent/task_agent.py (web tools, instructions, preferences), agent/qwen_wall.py (the search route
in the key relay, the websearch mount), agent/wall_tools/websearch (new). Design-doc note: rule 3.2.1.d (Qwen gets
only the user's inputs) now also includes the saved preferences.

SETUP: same as 2026-11-07_github. TAVILY_API_KEY must be in /home/heydelta/ME3/.env (it already is for the
web_search tool; check with python docs/check_tokens.py -> "Tavily (web search)").

    scp pi_kit_2026-11-07_web.zip heydelta@<pi-ip>:~/
    cd ~ && unzip -o pi_kit_2026-11-07_web.zip && cd ~/pi_kit_2026-11-07_web
    source /home/heydelta/ME3/ME3/bin/activate
    cp ~/pi_kit_2026-11-07_github/data/preferences.json data/ 2>/dev/null   # your saved name / preferences
    bash agent/run_detached.sh --start-on --save-turns

WHAT TO TRY
  "Make me a personal website based on a web search on my name"
  The build log (results/task_logs/<name>.jsonl) shows run_shell_command with websearch "..." and web_fetch calls;
  the agent log shows "[#1 published: https://...github.io/...]" at the end.
  Check the published page for wrong-person facts or private preferences before showing it.

Below: the 2026-11-07_github README.

PI TEST KIT - 2026-11-07_github (kit 06c_dashboard + every website build published on GitHub Pages)
=====================================================================================================

Kit 06c_dashboard with ONE addition: when a build ends (not cancelled) and its folder has an index.html,
the agent pushes it to GitHub and it is hosted on GitHub Pages (github.io). No question first.
  - One repo for all sites, GITHUB_PAGES_REPO in /home/heydelta/ME3/.env (yours: cabbagespinach/Hey-Delta-Full-Duplex).
  - Each site in its own folder:  sites/<build folder>/  ->  https://cabbagespinach.github.io/Hey-Delta-Full-Duplex/sites/<build folder>/
    Only sites/<build folder>/ is written; nothing else in the repo is touched. The first publish turns
    GitHub Pages on (branch main, root) if it is off (it is off now).
  - The push is done by the agent (agent/github_publish.py), outside Qwen Code's wall: Qwen Code never sees the token.
  - The result goes into the build's tool result, so the "build finished" reply can say it's on GitHub
    (the voice never reads the URL out). task_status also gives the URL.
  - Dashboard: a green "on GitHub Pages" link next to the build (red "GitHub publish failed", hover = why).
  - If the push fails (bad token, no internet...), the build itself is unaffected; the reply says publishing failed.
  - Slide decks / builds without index.html: not published.
Changed files: agent/me3_agent.py (the publish step after a build, and task_status), agent/github_publish.py (new),
dashboard/server.py + index.html (the link). Prompts (agent/design_prompts.py) are unchanged.

1. THE TOKEN (in /home/heydelta/ME3/.env, already there)
    GITHUB_TOKEN=...
    GITHUB_PAGES_REPO=cabbagespinach/Hey-Delta-Full-Duplex
  The token needs, for that repo:
    classic token: the "repo" scope (enough for everything), or
    fine-grained:  Contents: Read and write, Pages: Read and write, and Administration: Read and write
                   (Administration only for the first publish, which turns Pages on).
  Check it:  python ~/check_tokens.py   (the "GitHub Pages" line; new copy in docs/check_tokens.py)

2. COPY, EXTRACT, RUN (same as 06c)
    scp pi_kit_2026-11-07_github.zip heydelta@<pi-ip>:~/
    cd ~ && unzip -o pi_kit_2026-11-07_github.zip && cd ~/pi_kit_2026-11-07_github
    source /home/heydelta/ME3/ME3/bin/activate
    bash agent/run_detached.sh --start-on --save-turns
  Dashboard, by hand in a second terminal:  python dashboard/server.py

3. TEST THE PUSH FIRST, WITHOUT A BUILD (uses the same code as the agent)
    mkdir -p tasks/hello-test && echo '<h1>Hello from Hey Delta</h1>' > tasks/hello-test/index.html
    python agent/github_publish.py tasks/hello-test
  It prints the URL (https://cabbagespinach.github.io/Hey-Delta-Full-Duplex/sites/hello-test/). Open it after
  a minute or two (the very first Pages deploy can take a few minutes). "Not published: ..." says what's wrong.

4. WHAT TO TRY
  "Build a website for a bakery" -> after "finished", the log shows:
      [#1 publishing tasks/<name> to GitHub Pages]
      [#1 published: https://cabbagespinach.github.io/Hey-Delta-Full-Duplex/sites/<name>/]
  The reply should say it's done and on GitHub; the dashboard's Builds list shows "on GitHub Pages".
  "How's my website?" -> task_status includes the link (not read aloud).

Below: the 06c_dashboard README, unchanged.

PI TEST KIT - 2026-11-06c_dashboard (kit 06c + the dashboard; nothing else changed)
====================================================================================

Kit 06c (your final kit) with ONE addition: the dashboard folder (dashboard/server.py, dashboard/index.html),
taken from kit 06d without the Phone card. Every file in agent/, mcp_servers/, the prompts and
agent/run_detached.sh is exactly as in 06c.

The dashboard is a separate, read-only program. It reads the files 06c already writes (data/*.json,
tasks/, results/task_logs/) and never talks to the agent; if it stops, the agent keeps running.

1. COPY TO THE PI AND EXTRACT
    scp pi_kit_2026-11-06c_dashboard.zip heydelta@<pi-ip>:~/
    ssh heydelta@<pi-ip>
    cd ~ && unzip -o pi_kit_2026-11-06c_dashboard.zip
    cd ~/pi_kit_2026-11-06c_dashboard
    source /home/heydelta/ME3/ME3/bin/activate

2. RUN THE AGENT (same as 06c)
    bash agent/run_detached.sh --save-turns

3. RUN THE DASHBOARD (by hand, in a second terminal / SSH session)
    ssh heydelta@<pi-ip>
    cd ~/pi_kit_2026-11-06c_dashboard && source /home/heydelta/ME3/ME3/bin/activate
    python dashboard/server.py
  It prints the address. Open http://<pi-ip>:8080 on a laptop on the same Wi-Fi (or http://localhost:8080
  on the Pi). Ctrl+C stops it. Other port: --port 8090.

4. WHAT IT SHOWS (updates every second)
  Thermostat, volume / mute, music (playing / paused, the song), lights per room (in their color), alarms
  (set / ringing), timers with time left, reminders, saved preferences, and the BUILDS in tasks/, newest
  first (building / finished / failed / cancelled) with their files as links: index.html opens the website
  in a new tab, a .pptx downloads. Only files inside tasks/ can be opened.
  If the agent isn't running, a banner says so and music / alarm ringing show as unknown; the rest still shows.

5. WHAT TO TRY
  a. "Turn the kitchen lights blue", "set a 2-minute timer", "set the thermostat to 22" -> the cards change.
  b. Build a website, watch it go from building to finished, then click index.html.

Below: the 06c README, unchanged.

PI TEST KIT - 2026-11-06c (kit 06b + fixes from the 13:20 Pi run, "ME3 Design - FINALv4")
==========================================================================================

NEW IN 06c:
  - Default LLM: OpenRouter, Cerebras first, Groq as the backup (no other providers). Needs
    OPENROUTER_API_KEY in /home/heydelta/ME3/.env. The log's first lines say
    "model openai/gpt-oss-120b (openrouter, providers cerebras then groq)".
    Groq direct as before: add --llm groq. Cerebras only: LLM_PROVIDER_ORDER=cerebras.
  - "Create a website ..." failed in the 13:20 run: the model called start_task without its "goal" field
    and Groq refused the call ("Sorry, that request failed"). start_task now only has the folder name;
    the task is your own words, as before. Qwen Code was never reached in that run.
  - An IGNORE now logs what the model actually sent: [IGNORE] raw: '...' (finish: ...).

FROM 06b (PLAN 17n): Qwen Code runs walled in (bubblewrap) and has a shell.
  - It sees only its build folder tasks/<name>/ (writable) and the system files it needs. /home (so
    /home/heydelta/ME3 and the keys), ~/.ssh and the rest of the kit are not there.
  - Its Qwen API key stays outside: the agent runs a small local relay that adds the key. Inside the wall
    the key is a dummy.
  - Shell on, in its folder only; network tools (curl, wget, ssh...), installs (pip, npm, apt) and sudo
    are refused. The network itself is still open (it needs the relay); closing it is a later step.
  - PowerPoint: it writes and runs a python-pptx script; slides.json stays as the fallback.
  - If the wall can't start (e.g. bwrap missing), builds run as before: Qwen Code's own sandbox, no shell.
    The log line says which: "qwen code launched in ... (walled in, shell on)" or "(own sandbox, no shell;
    wall: <why>)".

Same as kit 2026-11-05e, plus your kit e feedback (docs/ME3 Design - FINALv4.md has the changes):
  - qwen code acknowledgment comes BEFORE the launch and can be interrupted. Words stop it, then P2:
      <yes>    added to the build, a new acknowledgment on everything, then the launch
      <no>     ignored, the build launches as it was
      <cancel> "Okay, cancelled.", no build (also works during the questions)
    3 inputs still ends the questions, but you can keep adding inputs until the launch.
  - A change after the launch: it asks if you want to restart. Yes -> the build is cancelled, a new
    acknowledgment, then it builds again with everything + your change (same number, folder <name>-2).
    No -> it keeps the build. Two builds and unclear which -> it asks which one.
  - cancel_task takes the build number; with two builds and no clear one it asks which.
  - task_status / "how's my website?" lists every build with the inputs it was given.
  - Speech a little slower: Piper length_scale 1.15 (1.0 before, same as ME2). TTS_LENGTH_SCALE in
    /home/heydelta/ME3/.env changes it (e.g. 1.25 slower, 1.0 the old speed).
  - Per-minute limit: no wait, "Sorry, that request failed." at once.
  - Keeps running when SSH drops: start it with agent/run_detached.sh (tmux), reconnect with tmux attach.

1. COPY TO THE PI AND EXTRACT (any folder, here the home folder)
    scp pi_kit_2026-11-06c_design.zip heydelta@<pi-ip>:~/
    ssh heydelta@<pi-ip>
    cd ~ && unzip -o pi_kit_2026-11-06c_design.zip
    cd ~/pi_kit_2026-11-06c_design
    source /home/heydelta/ME3/ME3/bin/activate

2. CHECK WHAT IS INSTALLED (once)
    python -c "import openai, mcp, fastembed, dotenv, piper, pipecat, sounddevice, pptx; print('python ok')"
        If only pptx is missing: pip install python-pptx
        Otherwise: pip install openai fastembed python-dotenv piper-tts sounddevice python-pptx "pipecat-ai[silero,groq,deepgram,mcp]==1.13.0"
    tmux -V                 # if missing: sudo apt install -y tmux
    bwrap --version         # if missing: sudo apt install -y bubblewrap   (the wall around Qwen Code)
    Check the wall once (should print "ok" and an empty line for /home):
        bwrap --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --proc /proc --dev /dev \
              --tmpfs /home --unshare-pid /bin/sh -c 'echo ok; ls -A /home'
    node --version          # must be v22.x       (Qwen Code)
    qwen --version          # must be 0.25.1

3. KEYS: in /home/heydelta/ME3/.env: DEEPGRAM_API_KEY, OPENROUTER_API_KEY (the default LLM), QWEN_BASE_URL,
   QWEN_API_KEY, QWEN_MODEL; GROQ_API_KEY only for --llm groq. Optional: TTS_LENGTH_SCALE=1.15
   If a tts server from an older kit is still running, stop it first (pkill -f mcp_servers/tts/server.py) so
   the new speed is used.

4. RUN (keeps going if SSH drops)
    bash agent/run_detached.sh                  # add --save-turns etc. as before
  It opens tmux with two windows: "agent" (me3_voice.py) and "live" (live_view.py).
    Ctrl+B then N        switch window
    Ctrl+B then D        leave it running and go back to the shell
    tmux attach -t delta after an SSH drop / reconnect: back to the agent
    Ctrl+C               in the agent window: stop the agent (as before)
    tmux kill-session -t delta    close everything
  Running without tmux still works (python agent/me3_voice.py), but then an SSH drop stops it.

5. WHAT TO TRY
  a. "Write me a website for my business", answer the questions, then while the acknowledgment plays say
     "Also make it for young professionals" -> it stops, says a new acknowledgment with it, then launches.
  b. Same, but say something unrelated during the acknowledgment -> it stops and launches without it.
  c. "Write me a website for my cat cafe", then during a question "Never mind, cancel that" -> "Okay, cancelled."
  d. After a launch: "No, not a floating brand, I said a clothing brand" -> it asks to restart; say yes.
  e. Two builds running, "Cancel the website" -> it asks which one.
  f. "How's my website?" -> its progress and what it was told.
  g. "Create a PowerPoint presentation about why I should go to Cebu" -> tasks/<name>/<file>.pptx
     (look for "(walled in, shell on)" in the launch line; results/task_logs/<name>.jsonl shows the commands)

6. WHAT YOU SEE (new lines)
    [words heard: acknowledgment stopped]
    [P2 (qwen code task): yes, added | no, IGNORE | cancel]
    [input added during the acknowledgment: a new acknowledgment]
    [qwen code task cancelled before launch: ...]          AGENT (announce): Okay, cancelled.
    [#1 restart: cancelling the build, then again with '...']
    [LLM refused (rate limit): ...]                       then AGENT (sorry): Sorry, that request failed.

7. SEND ME
    results/me3_voice_<date>_<time>.txt, results/task_logs/, and the tasks/<name>/ folders you want me to see
    (the website / deck files are in tasks/, not in results/).

8. TESTED
  On the dev server only, with a fake LLM and a fake Qwen Code: a-f above, the rate limit, slides.json -> .pptx
  (also opened with python-pptx), and the Test Cases ITEM 1-4 (as before). The wall: the real Qwen Code 0.25.1
  inside bwrap 0.9 with a fake model behind the relay; its shell saw the dummy key, an empty /home, no kit;
  writes outside failed; its python-pptx script made a deck; curl was refused; the model got the real key.
  Without bwrap it fell back to the old mode. The tmux launcher was checked to
  keep running after its terminal was killed. Piper speed checked: a sentence went from 3.7 s to 4.1 s.
  Not run on the Pi, with the real LLM, the real Qwen Code or the speaker.
