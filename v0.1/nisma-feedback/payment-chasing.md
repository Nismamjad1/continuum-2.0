# Nisma Data Science Research Synthesis — Brévane Froid & Cuisine SAS
> Source: `Claude-Code-Nisma-v1.0.pdf` (Verified read-only forensic audit over all 20 Brévane files + 15 staff interviews)

## 1. Smart Payment Chasing — 4 Debtor Groups & Credit Line Audit
- **Total past-due unpaid invoices (due < 2026-12-01):** **2,339 invoices = €1,935,922 incl. VAT** (991 named customers = €1,900,876 + 51 unnamed invoices = €35,046; 978 never chased; top 100 debtors hold 64% = €1,224,946).
- **Lyon Credit Lines (`Encours autorisé`):** 5 levels (€3,000–€15,000, avg €8,325). Paris has no credit-limit column. **22 of 226 overdue Lyon customers owe €379,654 (€253,654 above limit)**, and **21 of those 22 were still invoiced for new work in the last 6 months**.

| Group | Definition | Customers | Total Owed | Avg Debt | Avg Monthly Paid (12m) | Action & Governance Rule |
|---|---|---:|---:|---:|---:|---|
| **Group 1** | Small amount, pays normally | 371 | €99,744 | €269 | €305/mo | Automatic reminder + payment link (142 never chased); Collections approves batch |
| **Group 2** | Bigger amount, pays normally | 39 | €37,416 | €959 | €1,883/mo | One personal email or call (can pay in one go) |
| **Group 3** | Stretched (owes > 2 months usual payments) | 367 | **€1,370,528** | €3,734 | €223/mo | Offer structured **EMI / instalment plan** (only 85 can afford 6-mo plan; most need 12+ months) |
| **Group 4** | Stopped paying for 6+ months | 214 | **€393,188** | €1,837 | €94/mo | **HARD HITL RULE: Human calls only — NEVER send an automated message** (36 never paid anything = €76,405) |

## 2. €100,000+ December Profit Recovery Plan (Fast vs Medium vs Structural)
- **Fast Profit Recovery (This Month — €133,838 excl. VAT):**
  1. **362 unbilled 2026 jobs:** **€72,935** (re-issue via deterministic rate card)
  2. **268 recent jobs (last 6 weeks) at risk of paper loss:** **€56,501**
  3. **17 manufacturer warranty claims still inside the 60-day limit:** **€4,402** (out of 135 missed claims = €32,990 over 24m)
  - *Audit Caveat:* Brévane also **overcharged contract customers €83,176** across 383 jobs (298 in Lyon) — must be flagged transparently.
- **High-Leverage Follow-Up Sales & Operational Gains:**
  - **Voice Job Report (Lyon + IDF):** stops ~**€57,000/yr** unbilled paper jobs (up to **€114,782/yr** with technician report time saved).
  - **Data-Driven 36-Part Van Kit:** covers **58.8%** of missing-part return visits vs **5.8%** in the 2019 kit (**up to €89,017/yr**, 1,762 fewer return trips; **15 of 43 waiting Dec 1–5 jobs** already have the part in stock).
  - **Follow-Up Sales & Compliance:** **3,494** machines >5 t CO₂ eq missing mandatory 12-month F-gas leak check (**up to €500,910/yr**) + **223** expired express-renewal contracts (**€306,260/yr**) = **up to €807,170/yr** ceiling.
  - **Faster Quotes:** **34 unsent quotes (€527,645)** + **€49,732/yr** office time; AI drafts text only, prices come strictly from `catalogue_pieces` + rate card.

## 3. Deterministic Pricing Rule (AI Never Sets Prices)
- **Travel flat fee:** €79 HT (Paris/IDF), €69 HT (Lyon)
- **Labor per hour (billed per half-hour):** €92 HT/h (Paris/IDF), €86 HT/h (Lyon)
- **Contract Plan Coverage:**
  - `Essentiel` (€480 + €60/machine): preventive included; travel & labor & parts billed
  - `Confort` (€890 + €110/machine): preventive + travel + labor included; parts billed
  - `Premium` (€1,450 + €190/machine): preventive + travel + labor + parts included
- **Commercial Contract Cap:** Any solution sold to Marion must stay **under €10,000** upfront to avoid judicial administrator capex approval, with **zero hiring and zero firing**.

## 4. Six Role-Aligned Agents
1. **Client's Request** (`Chargé(e) de clientèle SAV` 11 staff → `Planificateur` approves)
2. **Van Parts List & Stock Alert** (`Techniciens` 43+19 → `Directeur des opérations` approves)
3. **Voice Job Report & Draft Invoice** (`Techniciens` 43+19+6 → Technician validates, `Assistante facturation` approves)
4. **Faster Quotes** (`Assistante ADV devis` 3 staff → ADV approves)
5. **Smart Payment Chasing & Re-Invoicing** (`Chargée de recouvrement` 1 staff → Collections approves & calls Group 4)
6. **Follow-Up Sales & Compliance** (`Commercial terrain` + `Acheteuse garanties` + `QHSE` → Sales/Buyer approves)
