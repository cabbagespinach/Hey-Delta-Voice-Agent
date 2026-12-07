# Literature review: answering questions over mixed files (Excel with varied layouts + text documents) with a small LLM

Written 2026-12-04, after RAG Test 5 (docs/rag_test_5_results.md). Goal: the voice agent (gpt-oss-120b, short
spoken answers, a few seconds per turn) answers exact questions over files that plain RAG handles badly.

## 1. Our files (the ME4 demo-day folder)

| File | Kind | Size (text) | What makes it hard |
|---|---|---|---|
| 7-11_Store_Inventory_v2_no_circular_refs.xlsx | Excel, 10 sheets | ~225,000 tokens | Formulas without stored results (totals, margins, statuses, Dashboard/Categories empty unless re-saved); Inventory: 1,555 rows × 35 columns (~550 characters per row); look-alike names (Coca-Cola Can 330ml vs Coca-Cola Matcha Can 330ml); sheet layouts differ (below) |
| Mighty_Mart_Inventory.xlsx | Excel, 5 sheets | ~252,000 tokens | Same layouts as above; 1,395 rows × 34 columns; 80% of products shared with 7-Eleven under the same names |
| 7-11_Branch_Directory.docx | Word | ~18,000 tokens | 2 tables (island summary, 88-row quick reference) + 88 semi-structured text profiles (manager, staff, sqm, opened, DC); sums/max over profiles need counting 88 records |
| BS_Applied_Intelligence_Curriculum.pdf | PDF, text + tables | ~2,800 tokens | Prerequisite chains across pages; unit tables |
| BS_Applied_Intelligence_Course_Flowchart.pdf | PDF, diagram | ~1,100 tokens | Layout/diagram; text order scrambled when extracted |
| UAI_Org_Chart.pdf | PDF, chart | ~600 tokens | Boxes; extracted text order jumbled |

Sheet layouts found in the two workbooks (all in one folder):

| Layout | Example | Plain "first row = header" reading |
|---|---|---|
| Normal table, header in row 1 | Inventory, Suppliers, Deliveries, Reorder Report | Works |
| Title + notes, then label/value pairs | Store Info, Dashboard | Wrong (title becomes the header) |
| Title rows, then the real header | Cycle Count (header in row 3), Categories | Wrong (title becomes column names) |
| Several tables in one sheet, separated by blank rows | Sales Analysis (category table, top-20, 30-day trend) | Wrong (read as one table or as label/value) |
| Data dictionary | Field Guide | Works if treated as a table |

Other traits: all data is fictional (marked so), but questions mix it with real-world facts (7-Eleven's first
store, store count, CMU, RAG's authors); facts conflict across files (store manager Maria Santos vs Glenn
Borja); files link to each other (Store Info names the directory's branch 007; Mighty Mart names 7-Eleven as its
rival); questions need exact numbers (prices, sums, counts, max).

## 2. What the literature says

**A. Small text files: read them whole, don't chunk.** When a corpus fits in the context window, long context
generally beats chunk-based RAG on QA; chunk retrieval lags, summary-based retrieval is close to long context
(Li et al. 2024/2025). Retrieval wins mainly on cost and latency at large scale (Elastic). Our four text files
total ~22,000 tokens: whole-file reading (FINALv16 H1) matches this.

**B. Tables: execute a program (SQL/Python), don't retrieve text.** Program-aided methods (Binder, text-to-SQL)
and table-reasoning chains (Chain-of-Table) beat answering from table text, especially for aggregation; SQL
fails on messy cells (mixed values in one cell). Chain-of-Table's lead over Binder is small with GPT-3.5 (59.9
vs 56.7 on WikiTQ) and large with a weaker model (42.6 vs 30.9 with Llama 2), so smaller models gain more from
structured step-by-step operations. "Text2SQL is not enough" (TAG, CIDR 2025): RAG baselines struggle on all
query types over tables; SQL covers only part of the questions. SemEval-2025 Task 8 (DataBench, QA over
tables): LLM code generation dominated; larger models did considerably better than small ones, but prompting
strategy mattered as much as size; a hybrid of text-to-SQL + text-to-code + RAG reached 80% (13th of 38), with
pandas misuse a common failure.

**C. Large tables: retrieve the schema and the cell values the question mentions.** TableRAG (Google, NeurIPS
2024): instead of the whole table, give the LLM the relevant columns (schema retrieval) and the matching
distinct cell values (cell retrieval), found by expanding the question into queries. Beats other table-prompting
methods and uses fewer tokens. Directly relevant to the Coca-Cola mistake: the LLM needs to see that both
"Coca-Cola Can 330ml" and "Coca-Cola Matcha Can 330ml" exist before writing the query.

**D. Messy spreadsheets need a structure step first.** SpreadsheetLLM (Microsoft, EMNLP 2024): real sheets hold
several tables, titles, notes and hierarchical headers; detecting each table's range first (SheetCompressor)
improves table detection by 25.6% with GPT-4 and cuts tokens by 96%. TableSense: one sheet can hold several
tables with different structures. A 2026 multi-agent spreadsheet paper prompts the model to find all tables,
split adjacent tables, and treat merged cells as higher-level headers. Practical tools do the same with rules
(messy-table: skip title/metadata rows, find the header by cell density, handle multi-row headers) or with an
LLM pass that maps the sheet's structure first. A spreadsheet survey notes that sheets mix tables with notes and
comments, a weak spot for pure SQL.

**E. Routing is the bottleneck in mixed text + table QA.** HybGRAG (ACL 2025): with perfect routing (always the
right retriever) accuracy is much higher, so choosing the source is a main error. ATR / agentic routing for
table QA (EMNLP 2026): split each question into ordered sub-questions and send each to one of four actions:
read text, retrieve cells, run SQL, or cell grounding + SQL. A rule-driven router (2025) and an enterprise
planner over "hybrid data lakes" (A.DOT, 2026) argue the same: plan which source answers which part, rather than
search everything and merge. Our Q2 failure is exactly this: query_tables was offered but the LLM kept calling
search_docs.

**F. Spreadsheet agents (plan, execute code, check) are the most accurate and the slowest.** SheetAgent (WWW
2025; planner + informer + retriever, iterative reflection: +20-40% over baselines) and SheetBrain (AAAI;
understand → execute in a code sandbox → validate). Benchmarks stay hard (DSBench: GPT-4o 28% on spreadsheet
tasks; MiMoTable: 1,719 questions over 428 real sheets). This is our analyze_documents path (Qwen Code), good
for builds and hard analysis, too slow (~20 s+) for every spoken question.

**G. Validate generated SQL.** Text-to-SQL work checks a query before trusting it, e.g. back-translating SQL to
text and comparing with the question (GBV-SQL). On easy benchmarks (Spider) most methods pass 80%; on realistic
ones (BIRD) open 70B-class models were ~41% zero-shot vs GPT-4 ~48% (DB-GPT-Hub comparison), so a check step
matters for a small model.

## 3. What this means for our agent

| Our failure | Literature cause | Fix from the literature |
|---|---|---|
| Rows / profiles cut into search pieces (Q2, Q6 run 1) | Chunk RAG on tables and records (A, B) | Whole small files (done, H1); tables as data, not text (done, H2) |
| LLM never used query_tables (Q2 run 2) | Routing (E) | Route in code, not only in the prompt: search_docs on a spreadsheet → redirect to tables; or one "ask the documents" step that plans sub-questions (ATR) |
| Mixed up Coca-Cola Can and Matcha Can | No cell retrieval (C) | Before querying, show the LLM the matching values: a "find values" lookup returning every product name that matches the question's words, per table |
| Sales Analysis, Cycle Count read with wrong headers | No table detection (D) | Structure step at load: skip title rows, find the header row, split tables at blank rows; small LLM pass only when rules are unsure |
| Formula columns empty | Not covered by the papers (a file-format issue) | Re-save in Excel/LibreOffice, or compute formulas at load (LibreOffice headless recalculation) |
| Estimates instead of sums (Q5 run 1) | RAG can't aggregate (B) | SQL/code for every number (done, H3 + P1) |
| Small model's SQL mistakes | Model size (B, G) | A check step (does each row match the same item in both files?), or a stronger model only for document turns |

## 4. Recommendation (best fit for a small LLM and voice latency)

A "structured hybrid" with code-side routing, in this order of value:

1. **Make the router deterministic where it can be (E).** search_docs on a spreadsheet file returns the
   spreadsheet's tables instead of text pieces; any question whose answer is a number from a spreadsheet is
   steered to query_tables. Repeated identical calls are stopped. The LLM still decides, but can't stay on the
   wrong tool.
2. **Cell retrieval before SQL (C, TableRAG).** A lookup step returns, for the words in the question, the matching
   distinct values in each table (for example both Coca-Cola 330 ml cans in both stores), so the LLM writes the
   right WHERE clause and compares the same item.
3. **Structure detection at load (D).** Rules first (title rows, header by density, blank-row splits, label/value
   blocks), one table per detected block (Sales Analysis → 3 tables); formulas recalculated at load.
4. **Keep whole-file reading for small text (A)** and analyze_documents for the hard multi-step cases (F).
5. **Optional: a check step or a stronger model for document turns (G).** Only if the Pi test still shows wrong
   pairings or bad SQL after 1-3.

**Correction (user, 2026-12-04): the ME4 files ARE the demo-day files, known in advance.** So everything above
that happens "at load" can instead be prepared ahead of time and checked by hand:
- Clean tables made once: the directory's 88 profiles as a table (branch, island, staff, sqm, POS lanes, opened,
  DC, manager); Sales Analysis split into its 3 tables; Cycle Count with its real header; formula results stored.
  Q3, Q4 and Build 4 become simple SQL.
- A name map: SE7-STORE-001 = 7-Eleven San Juan Corner = PHB-5524 = branch 007; look-alike products
  (Coca-Cola Can 330ml vs Coca-Cola Matcha Can 330ml) and the known contradiction (Maria Santos vs Glenn Borja)
  marked in advance.
- A knowledge graph / ontology is feasible (built and checked once), not ruled out by time.
Still not recommended: sending everything to a spreadsheet agent (too slow for voice), or putting the two
inventories in the prompt (~475,000 tokens, past the model's 131,000 window).

## Sources

- SpreadsheetLLM: https://arxiv.org/abs/2407.09025 (EMNLP 2024: https://aclanthology.org/2024.emnlp-main.1154.pdf)
- TableRAG: https://arxiv.org/abs/2410.04739 (NeurIPS 2024: https://proceedings.neurips.cc/paper_files/paper/2024/hash/88dd7aa6979e352fda7c4952ca8eac59-Abstract.html)
- Chain-of-Table: https://arxiv.org/abs/2401.04398 ; Binder: https://ar5iv.labs.arxiv.org/html/2210.02875 ; WikiTQ comparison: https://arxiv.org/pdf/2401.15555
- TAG (Text2SQL is not enough): https://vldb.org/cidrdb/papers/2025/p11-biswal.pdf
- SemEval-2025 Task 8 (DataBench): https://aclanthology.org/2025.semeval-1.324/ ; hybrid system: https://arxiv.org/pdf/2506.09657
- Spreadsheet survey: https://orbilu.uni.lu/bitstream/10993/67962/1/Spreadsheet_Survey.pdf
- Long context vs RAG: https://arxiv.org/abs/2501.01880 ; Elastic: https://www.elastic.co/search-labs/blog/rag-vs-long-context-model-llm
- HybGRAG: https://aclanthology.org/2025.acl-long.43.pdf ; ATR agentic routing: https://aclanthology.org/2026.emnlp-main.1589/ ; rule-driven routing: https://arxiv.org/pdf/2510.02388 ; A.DOT: https://arxiv.org/pdf/2603.14229 ; Mixture-of-RAG: https://arxiv.org/pdf/2504.09554
- TableSense: https://arxiv.org/pdf/2106.13500 ; multi-agent spreadsheet reasoning: https://arxiv.org/pdf/2604.12282 ; messy-table: https://pypi.org/project/messy-table/ ; LLM normalisation: https://towardsdatascience.com/effortless-spreadsheet-normalisation-with-llm/
- SheetAgent: https://arxiv.org/abs/2403.03636 ; SheetBrain: https://ojs.aaai.org/index.php/AAAI/article/download/40671/44632 ; SpreadsheetBench: https://arxiv.org/html/2406.14991v2
- Text-to-SQL: GBV-SQL https://arxiv.org/pdf/2509.12612 ; DB-GPT-Hub https://arxiv.org/pdf/2406.11434 ; survey https://arxiv.org/pdf/2407.15186
