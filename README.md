# Brévane 2.0 — Company Brain & 6-Agent Operations OS

> **One-line pitch:** A zero-hire, zero-fire AI Operations OS unifying Paris (`Sellsy`/`Sage 100`) and Lyon (`EBP`/paper slips) via a 174k-edge DuckDB Graph Ontology, 6 transcript-driven LangGraph HITL agents on Vertex AI EU, and a no-code Gradio drag-and-drop workflow canvas — unlocking **€133,838** in immediate December profit recovery and **€1.90M** in structured collections.

| Field | Details |
|---|---|
| **Team Name** | Kaoly FDE Builders (Dhruv Malik & Nisma) |
| **Live Staging Desk (1-Click Testable)** | **[https://brevane-orchestrator-v01-staging-761248109462.europe-west9.run.app/](https://brevane-orchestrator-v01-staging-761248109462.europe-west9.run.app/)** *(Public Cloud Run `europe-west9` — NO login wall)* |
| **No-Code Visual Workflow Canvas** | **[https://brevane-orchestrator-v01-staging-761248109462.europe-west9.run.app/workflow](https://brevane-orchestrator-v01-staging-761248109462.europe-west9.run.app/workflow)** *(17-node Gradio `gr.Workflow` drag-and-drop canvas)* |
| **API Health & Tool Catalog** | [`/health`](https://brevane-orchestrator-v01-staging-761248109462.europe-west9.run.app/health) · [`/ontology/kpis`](https://brevane-orchestrator-v01-staging-761248109462.europe-west9.run.app/ontology/kpis) · [`/ontology/tools`](https://brevane-orchestrator-v01-staging-761248109462.europe-west9.run.app/ontology/tools) |
| **AI Agent Orchestration Chart** | **Embedded in Section 5 below** |

> **Judge 1-Click Access:** **No login required.** Open either live Cloud Run link above (incognito or mobile works immediately). Every preset transcript and table runs live against Brévane's real 273k-row dataset.

---

## 1. The Problem & Who This Is Built For

- **Target Human Users (Existing 150 Staff — Zero Hiring, Zero Firing):**
  - **SAV & Dispatch** (11 SAV reps + 4 planners across Paris/Lyon) checking 3 unmerged tools per call while 15% of calls go unanswered.
  - **Field Technicians & Billing** (62 vans: 43 refrigeration + 19 kitchen techs) losing 7–8% of Lyon paper job slips and suffering a **20.7% repeat-visit rate** because the 2019 van kit covers only **5.8%** of missing parts.
  - **Collections & Sales Admin** (1 collections specialist chasing **2,339 overdue invoices = €1.94M**, and 3 quote admins with **34 unsent quotes = €527,645 HT**).
- **Verified Contradictions & Cash Leaks Uncovered in Brévane's Data:**
  1. **CEO vs. Reality:** Marion states *"I'm sure we bill everything we do"* (`01_presidente.md`), yet cross-joining `interventions_*` against `factures_*` exposes **5,607 completed out-of-contract jobs** without a matching invoice (including **362 jobs in 2026 = €72,935** and **268 recent jobs = €56,501** immediately recoverable this month), alongside **€83,176** in contract overcharges across 383 jobs.
  2. **Smart Payment Chasing (4 Debtor Groups):** **991 named clients owe €1,900,876 TTC** (+51 unnamed invoices = €35,046). Only Lyon tracks `Encours autorisé`, yet **21 of 22 over-limit Lyon clients were still invoiced for new work**. Segmenting by 12-month payment capacity splits debtors into **Group 1** (222 small/normal payers), **Group 2** (39 larger/normal payers), **Group 3** (521 stretched clients = **€1.42M → offer EMI plans**), and **Group 4** (209 stopped paying 6m+ = **€390k → human call only, never auto-email**).
  3. **Parts, Quotes & Compliance:** **15 of 43 waiting Dec 1–5 jobs** already have their required part in warehouse stock; a data-driven **Top-36 van kit** raises hit rate from **5.8% → 58.8%**; **223 express contracts (€306,260/yr)** expired unchased; **3,270+ machines ≥ 5t CO₂ eq** lack a legal 12-month F-Gas leak check.

---

## 2. What We Built — Brévane 2.0 in Action

1. **One Company Ontology + 174k-Edge DuckDB Graph (`v0.1/data/ontologies/` & `src/ontology/`):** clients, sales, repairs, messages and KPIs in one model, [described in full below](#one-company-ontology).
   - Compiled read-only into **`brevane_ontology.duckdb`** (174,829 edges in `graph_edge`, and Nisma's deterministic SQL views) exposed through a typed Pydantic v2 ORM (`BrevaneOntologyORM`) and **11 read-only LangChain `@tool`s** (`tool_descriptions.json`).
2. **6 Transcript-Driven Role Agents + Deterministic Pricing + HITL (`v0.1/src/app/ui.py` & `src/orchestrator/graph.py`):**
   - **Zero LLM arithmetic:** Every invoice price comes strictly from the 2026 rate card (`€79/€69` travel, `€92/€86`/h, `catalogue_pieces`, minus `Essentiel`/`Confort`/`Premium` coverage).
   - **LangGraph `StateGraph` + `interrupt()` HITL Gate:** Every consequential write/invoice/reminder pauses for human sign-off (`APPROVED` / `EDITED` / `REJECTED`) and logs an immutable audit event to **Google Cloud Firestore (`brevane-v01`, `eur3`)**.
   - **Ephemeral Prompt-Cache Vector DB (`TransitoryPromptCacheStore`):** Separate in-memory Qdrant store indexing all ontologies, 28 `context-en/` memos/interviews, and data-science research notes with TTL prompt caching.
3. **No-Code 17-Node Visual Workflow Canvas (`/workflow` → `/workflows/?ui=canvas&__theme=light`):**
   - Built with **Gradio 6 `gr.Workflow`**, wiring all 6 Nisma agents + HR Safeguard capacity + DuckDB Ontology Enricher + Vertex AI EU Copilot so non-technical ops staff can inspect and run end-to-end pipelines visually.

### Fused CRM: one client, one number

> **Status:** built and checked on the raw files. All 14 linked tables, with the full method, are in [`company_data/`](company_data/README.md). The app's code now builds the fused client list too; loading all the recovered links is the next step.

Paris (Sellsy) and Lyon (EBP) list the same clients twice. In the interviews, the Lyon director asks Paris to stop creating Lyon's clients again in its own CRM (`15_directeur_agence_lyon.md`).

| | Before | After fusion |
|---|---|---|
| Client accounts | 5,381 (Sellsy 4,152 + EBP 1,229) | **5,259 clients** |
| Duplicate accounts | 122 hidden | 122 merged (58 Paris/Lyon, 64 inside Sellsy) |
| Paris invoices with no client code | 961 | 0 |
| Overdue invoices (€1,935,922 TTC) | 991 client codes + 51 invoices with no code | 1,005 clients, every invoice named |
| Lyon jobs linked to a machine | 54% | 96% |
| Lyon clients with an email | 0 | 809 of 1,229 (777 rebuilt from the mailbox, to confirm) |
| Won quotes linked to their invoice (contracts excluded) | no shared number | 1,235 of 1,292 (96%) |

**Merge rule:** same SIRET (90 cases), or same phone **and** address with no conflicting SIRET (32 cases). Phone alone is refused: 762 pairs of different companies share one. Old codes are always kept, and a person approves each merge.

**Checks:** 176 invoices had a different client code from their own job, and the merge explains all 176. Overdue totals match the raw files to the cent. The email method was right 2,097 times out of 2,098 on Paris clients, where the true answer is known.

#### How the files were joined

**The client is the main link.** Almost every file has a client code, but Paris and Lyon code clients differently and some codes are missing. So we worked in this order:

1. **Same format.** Paris and Lyon dates, amounts, durations and names were put in one format.
2. **One client.** Accounts were merged on SIRET, or phone and address together.
3. **Known numbers first.** Where a job, contract or machine number exists, we used it.
4. **Clues for the rest.** Where a number is missing, we combined clues and kept the link only if exactly one answer fits:

| Missing link | Clues used | Found |
|---|---|---|
| Invoice → client | Its job, then its contract, then an exact name | 961 of 961 |
| Lyon job → machine | Same client + machine type + place | 5,468 of 5,808 |
| Won quote → invoice | Same client + full amount, 30% deposit or 70% balance | 1,235 of 1,292 |
| Email or parts request → job | Sender or technician + date (+ part number) | 8,602 of 9,815 |

5. **Compare jobs with invoices.** This shows the work never billed: 362 jobs of 2026 older than six weeks (€72,935 excl. VAT).

**The raw files were never changed.** Recovered links sit in their own columns, each saying how it was found. Ten raw files build the fused client list: two client lists, two job files, two invoice files, quotes, contracts, machines and emails. Calls, Teams, stock, parts and warranties are then attached to it.

**Independent check:** all 469 finished installations from a won quote have an invoice, and the 280 final balance invoices we could date all fall 0 to 9 days after the installation. The matching never used the installation date.

### One company ontology

One model built from three sources: the app's YAML files (operations, clients, KPIs), the fused CRM, and our analysis of 37,462 emails, 10,830 Teams messages and 93,113 calls.

**Solid lines are live** in the app's graph. **Dotted lines are new.** The app's code now adds the merged client, job to machine and quote to invoice links; the others are still to load. The links in the second table were tested on the raw files; requests and decisions are a design only. The complaint, stock and job brief links were tested on past jobs and are not in the app yet.

```mermaid
flowchart LR
    ACC["Old accounts<br/>Sellsy + EBP"] -. "merged into" .-> CL
    CL(["Client"])
    CL -- signs --> CO["Contract"]
    CL -- owns --> MA["Machine"]
    CL -- "asks for" --> QU["Quote"]
    CL -- reports --> JO["Job"]
    CL -- receives --> IN["Invoice"]
    CO -- covers --> MA
    JO -- "quote needed" --> QU
    JO -- billed --> IN
    JO -- claims --> WA["Warranty claim"]
    JO -. "is about" .-> MA
    JO -. uses .-> PA["Part"]
    QU -. won .-> IN
    ME["Message"] -. opens .-> RE["Request"]
    RE -. "is about" .-> JO
    RE -. "belongs to" .-> PE["Person"]
    RE -. "repeated 3 times" .-> DE["Decision"]
    JO -. "starts from" .-> CP["Complaint"]
    CP -. "points to" .-> PA
    PA -. "held in" .-> ST["Van and warehouse stock"]
    JO -. "prepared by" .-> BR["Job brief"]
    BR -. lists .-> PA
    BR -. "sent to" .-> PE
```

#### Objects

| Object | Name in the app | Its number | Source that wins | In the app today |
|---|---|---|---|---|
| Client | `Client` | `BRV-00001` (new), old codes kept | Fused list | 5,381 accounts, to become 5,259 clients |
| Machine | `Equipment` | `EQ-` | Machine file | 28,580 |
| Contract | `Contract` | `CT-` | Contract file | 1,675 |
| Quote | `Quote` | `DV` / `DLY-` | Quote file | 4,864 |
| Job | `Operation` | `INT-IDF-` / `LY..-` | App (Paris), job sheet (Lyon) | 54,083, planned visits included |
| Part | `Part` | `ref` | Parts catalogue | 571 |
| Invoice | `Invoice` | `FA` / `LY-F` | Sage (Paris), EBP (Lyon) | 41,324 |
| Warranty claim | `Warranty` | `GAR-` | Warranty file | 84 |
| Person | `Employee` | `E` number | HR file | 160 |
| Message | `Interaction` | message ID | Aircall, mailbox, Teams | 93,113 calls; emails and Teams are new |
| Request | new | created by the agent | Message that opened it | New |
| Decision | new | created by the agent | Person who decided | New |
| Complaint | new | one of about 40 recurring fault phrases | The client's own words, kept as said | New, tested on past jobs |
| Stock | new | technician + part, or warehouse + part | Van stock and warehouse stock files | 2,480 van lines (62 vans), 571 warehouse lines; today a KPI only |
| Job brief | new | one per job, created by code | Job, machine, contract, history and stock | New, tested on past jobs |

#### New links that close the gaps

| Link | How it is found | Result on the raw files |
|---|---|---|
| Old account → Client | SIRET, or phone + address | 122 duplicates merged |
| Lyon job → Machine | Client + machine description | 12,432 of 12,942 jobs (96%), up from 54% |
| Won quote → Invoice | Client + amount | 1,235 of 1,292 (96%, contracts excluded) |
| Paris breakdown email → Job | Sender address, within 48 h | 4,775 of 5,468 (87%) |
| Lyon breakdown email → Job | Sender domain + client name, within 48 h | 1,331 of 1,792 (74%) |
| Warehouse request → Job | Technician + day + part | 2,496 of 2,555 (98%) |
| Complaint + machine type + brand → Part | Count of the parts that fixed the same complaint on jobs before September 2026 | Tested on 1,290 breakdowns of September to November 2026: right kind of part in the top 3 for 91%, exact reference for 66% |
| Job brief → Stock | Each listed part is looked up in the technician's van, then in the agency warehouse | The 2019 van kit holds the needed part for 29% of these jobs; the kit plus 5 listed parts for 81% |

#### Two lifecycles on one model

| Stage in the app | Repair | Sales |
|---|---|---|
| `intake` | 33,046 breakdowns reported | 4,864 quotes asked |
| `triage`, `dispatch` | Priority P1 to P3, technician and time slot | 4,830 quotes sent |
| `execution` | 31,589 visits done, 21,696 fixed first time | 1,603 won (€16.1M) |
| `parts` | Part ordered, return visit, warranty claim | Equipment for the installation |
| `billing` | Job invoiced, or covered by the contract | Quote becomes an invoice or a contract |
| `collection` | Payment, or one of the 4 debtor groups | Payment, then yearly contract renewal |

They meet twice: a technician's "quote needed" starts a sale, and a sale adds a machine or contract that repairs depend on. The **20 KPIs** in `03_internal_metrics_ontology.yaml` measure this model in six groups: finance, field work, sales and contracts, parts and warranties, staff, and messages. Version 1.1 of the YAML files adds 12 metrics for the fused CRM and company memory, and marks each new item as live, tested or design.

#### Rules

1. One client has one number. A person approves each merge.
2. Contracts, unpaid bills and open quotes are calculated from their source file, never copied by hand.
3. Every request has one owner and one deadline, and closes when the job changes, not when someone replies.
4. If the answer is already written in a company document, the agent gives it with its source.
5. The same question three times becomes a decision for one named person.
6. If a message could match two jobs, the agent asks. It never guesses.
7. Code chooses the parts by counting past jobs. The AI only matches the client's words to a known complaint and writes the brief.
8. The planner still chooses the technician. The brief never assigns a job.

#### Agent workflow: one breakdown, from the call to the technician

Today a dispatch message gives the place and the kind of machine, nothing else, and the van kit dates from 2019. This workflow sends each technician one brief per job. It is **tested on past jobs and is not in the live app yet**.

```mermaid
flowchart LR
    A["1. Client calls or writes<br/>(words kept as said)"] --> B["2. AI matches the words<br/>to a known complaint"]
    B --> C["3. Planner picks the machine<br/>and the technician (person)"]
    C --> D["4. Code builds the job brief:<br/>history, contract, 5 parts to take"]
    D --> E["5. Warehouse sets<br/>the parts aside"]
    E --> F["6. Technician opens<br/>one link on the phone"]
    F --> G["7. Voice report names<br/>the part really used"]
    G -. "improves the next guess" .-> D
```

| The brief contains | Where it comes from |
|---|---|
| Client, address, contact, time slot | Client file and planning |
| Machine: type, brand, model, where it stands | Machine file |
| The client's fault description | The call or email, word for word |
| Last visits on this machine | Job history |
| Contract plan and warranty | Contract file and start date |
| Parts to take, and where each one is | Past jobs, van stock, warehouse stock |

| Machine | Client says | Part that fixed it in the past |
|---|---|---|
| Ice machine | Hollow ice, or water instead of ice | Water inlet valve 63%, drain pump 37% |
| Dishwasher | Very loud noise | Drain pump 100% |
| Dishwasher | Not heating | Booster heater 50%, relay 33%, heating element 13% |
| Oven | Doesn't drain | Water inlet valve 100% |
| Fridge or display case | Won't start | Start capacitor 49%, control board 40%, compressor 11% |

**Why it matters:** 971 breakdowns of September to November 2026 ended with "part to order" and a return visit. For 314 of them the part was on the 5-part list and is in the agency's own warehouse, counted with today's stock because past stock isn't recorded. A return visit costs a median 43 minutes of driving.

**Limits:** only jobs with a recorded part could be tested, and most solved breakdowns have none. Without the machine's brand, the exact part is in the top 3 for only 36% of jobs. The test ran before the new Lyon job → Machine link, so Lyon should improve but hasn't been re-tested.

---

## 3. Live Proof & How to Test in 60 Seconds

1. **Test the 6-Agent Staging Desk:** Open **[Staging Desk](https://brevane-orchestrator-v01-staging-761248109462.europe-west9.run.app/)**:
   - **Tab 1 (`Agent 1 · Demande Client`)**: Click **Analyser & Préparer Fiche Planning** on the pre-loaded Dec 1 P1 transcript (`CLI-10644 Pizzeria Fratelli Paris-15e`) → inspect the unified Client 360 + Vertex AI strategy + HITL Thread ID.
   - **Tab 2 (`Agent 3 · Compte-Rendu Terrain & Facture`)**: Click **Valider Compte-Rendu & Calculer Facture Déterministe** on Lyon Bon `LY26-6004` (`411LY0304`) → see exact deterministic 2026 pricing (`€69 travel + €129 labor + part = € HT/TTC`) + load the live late-Nov/Dec unbilled catch-up table.
   - **Tabs 3–5 (`Agents 2, 4, 5 & 6`)**: Inspect the **15 Dec 1–5 waiting jobs already in stock**, **34 unsent quotes (€527k)**, **223 expired contracts**, and **4 Debtor Groups** (including the red HITL hard lock on Group 4).
   - **Tab 6 (`Validation HITL & Mémoire Vivante`)**: Resume any Thread ID to persist an audit event to Firestore, or apply a live memory override and re-run Tab 1 to see instant Living Memory updates.
2. **Test the No-Code Visual Graph:** Open **[/workflow](https://brevane-orchestrator-v01-staging-761248109462.europe-west9.run.app/workflow)** → inspect all **17 nodes & 16 edges** on the dotted canvas and click **Run**.

---

## 4. Business Value & Commercial Contract for Marion (Under €10k Court Capex Limit)

- **Fast December Profit Recovery (Days–Weeks):** **€133,838** directly invoiceable (362 unbilled 2026 jobs = €72,935 + 268 recent jobs = €56,501 + 17 active 60-day warranty claims = €4,402), transparently flagging €83,176 in historical contract overcharges.
- **Annual Structural Turnaround:** Voice/transcript reports stop **~€57k–€115k/yr** paper loss; Top-36 van kit frees up to **€89k/yr** (1,762 fewer repeat trips); F-Gas leak checks + expired express contracts unlock up to **€807k/yr** pipeline; Smart Payment Chasing accelerates **€1.90M** in overdue cash.
- **Proposed Contract to Brévane (Court-Compliant):**
  - **Turnkey Setup:** **€4,500 one-time** *(well under the judicial administrator's €10,000 capex ceiling; zero hiring, zero firing)*.
  - **Monthly Operating Retainer:** **€600/month** all-in (Cloud Run `europe-west9` + Firestore + Vertex AI EU Gemini Flash/Pro at ~€0.0005–€0.005/case).

---

## 5. Mandatory AI Workflow Visual Flowchart (10 Points)

```mermaid
flowchart LR
    A["1. Brévane Raw Data Room<br/>20 French CSV/JSONL + 28 EN Context Docs<br/>(Read-Only, Zero Mutation)"] --> B["2. Polars Forensics & Audit<br/>Bronze -> Silver Parquet + Quarantine<br/>(Nisma + Tech Lead Parallel Discovery)"]
    B --> C["3. Company Brain Ontology<br/>3 YAML Specs -> DuckDB Graph DB<br/>(10 Node Tables · 174k Edges · 20 KPIs)"]
    C --> D["4a. Tier-0 Deterministic ORM<br/>11 Read-Only LangChain @tools<br/>(Pricing · 4 Debtor Groups · Van Kit 36)"]
    C --> E["4b. Ephemeral Vector Prompt Cache<br/>Qdrant :memory: + Vertex Embeddings<br/>(Memos · Interviews · Nisma Notes)"]
    D --> F["5. LangGraph Orchestrator + Vertex AI EU<br/>Gemini 2.5 Flash/Pro + interrupt() HITL<br/>(6 Role Agents · Zero LLM Math)"]
    E --> F
    F --> G["6. Serverless Cloud Run (europe-west9)<br/>6-Tab Transcript Desk (/) + 17-Node<br/>Gradio gr.Workflow Canvas (/workflow)"]
    F --> H["7. Firestore Persistence (eur3)<br/>Living Memory Overrides +<br/>Immutable Audit Trail"]
```

**Key AI Workflow Choices:**
- **Models & Deterministic Split:** All financial math, rate-card invoicing, F-Gas CO₂ eq calculations, van-kit rankings, and 4-group debtor segmentation run in **Tier-0 DuckDB SQL/Python (€0, 100% auditable)**; **Vertex AI EU (`gemini-2.5-flash` / `gemini-2.5-pro`)** handles French transcript understanding, grounded action synthesis, and draft generation with mandatory `source_ref` citations.
- **Parallel 2-Person Execution:** Data science research (Nisma: 20-file forensic audit, €100k recovery math, 4-group payment chasing, 6 job-profile agents) synced cleanly with platform engineering (Dhruv: DuckDB Graph Ontology, Pydantic ORM, 11 LangChain tools, LangGraph HITL, Cloud Run + Firestore) via versioned `data/ontologies/` and `nisma-feedback/`.
- **Verification Loop:** Every ontology view was cross-checked to the euro against raw CSVs (e.g., exact 991 overdue debtors = €1,900,876 TTC, exact 15 waiting Dec 1–5 jobs in stock, exact 223 expired express contracts = €306,260/yr) and verified via automated `pytest` (9/9 passing) + live browser inspection on Cloud Run.

---

## 6. Architecture, Deployment & Local Setup

- **Cloud Stack:** GCP Cloud Run (`europe-west9`, Paris), GCP Vertex AI EU (`europe-west1`), Google Cloud Firestore Native (`eur3`), DuckDB + Embedded Qdrant, FastAPI + Gradio 6 (`gr.Blocks` + `gr.Workflow`), LangChain Core + LangGraph.
- **Zero Secrets in Repo:** No API keys, credentials, or personal billing IDs are committed. Runtime uses GCP Workload Identity / ADC and environment variables (`GCP_PROJECT_ID`, `VERTEX_PROJECT_ID`, `PERSISTENCE_BACKEND`).
- **Run Locally (`app/v0.1`):**
```bash
cd app/v0.1
uv sync
VERTEX_MOCK_MODE=true PERSISTENCE_BACKEND=sqlite uv run pytest -v
VERTEX_MOCK_MODE=true PERSISTENCE_BACKEND=sqlite uv run uvicorn src.app.api:app --host 0.0.0.0 --port 8080
```
