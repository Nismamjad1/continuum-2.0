# Brévane company data: one linked version

Every client, machine, contract, quote, job, invoice, part and call from December 2024 to November 2026, cleaned and linked. Paris and Lyon are in the same tables, and every table uses the same client number (`client_id`, for example `BRV-04659`).

**No raw file was changed.** These tables are a separate copy, built by the scripts in [`scripts/`](scripts/). The data is synthetic.

## 1. The tables

| Table | Rows | One row is | Links to |
|---|---|---|---|
| `clients.csv` | 5,259 | A real client, with totals (machines, contract, open quotes, unpaid bills) | |
| `client_accounts.csv` | 5,381 | An old Sellsy or EBP code and its new client number | client |
| `machines.csv` | 28,580 | A machine, its gas and its next leak check | client, contract |
| `contracts.csv` | 1,675 | A maintenance contract | client |
| `quotes.csv` | 4,864 | A quote | client, the job it came from |
| `quote_invoice_links.csv` | 1,782 | A won quote and one of its invoices | quote, invoice, client |
| `jobs.csv` | 53,893 | A visit, Paris and Lyon together, with its billing status | client, machine, contract, first job, quote |
| `planned_jobs.csv` | 190 | A visit planned in December 2026 | client, machine, first job |
| `invoices.csv` | 41,324 | An invoice, Sage and EBP together | client, job, contract |
| `parts_used.csv` | 9,128 | A part fitted on a job | job, client, machine, part |
| `parts.csv` | 571 | A catalogue part with its Paris and Lyon stock | |
| `warranty_claims.csv` | 84 | A claim sent to a manufacturer | job, client, machine, part |
| `calls.csv` | 93,113 | A phone call | client, when known |
| `message_job_links.csv` | 8,602 | An email or Teams message and the job it is about | job, client |

```mermaid
flowchart LR
    AC["client_accounts"] --> CL(["clients"])
    MA["machines"] --> CL
    CO["contracts"] --> CL
    QU["quotes"] --> CL
    JO["jobs"] --> CL
    IN["invoices"] --> CL
    CA["calls"] --> CL
    MA --> CO
    JO --> MA
    JO --> QU
    IN --> JO
    QL["quote_invoice_links"] --> QU
    QL --> IN
    PU["parts_used"] --> JO
    PU --> PA["parts"]
    WA["warranty_claims"] --> JO
    ME["message_job_links"] --> JO
```

## 2. Strategy 1: the same format everywhere

| Problem in the raw files | What we did |
|---|---|
| Paris and Lyon use different column names and codes (`depannage` / `DEP`) | One set of names for both |
| Lyon dates mix `01/12/24` and `01/12/2024` | One format: `2024-12-01` |
| Lyon amounts are written `1 140,00` | Plain numbers: `1140.00` |
| Lyon durations are written `0h34` | Minutes |
| Phones and SIRET contain spaces, names mix accents and capitals | Compared without spaces, accents or capitals |
| 326 Paris job lines are repeated | Kept once: 41,277 lines become 40,951 jobs |

## 3. Strategy 2: one client, one number

The client is the link between almost all files, so we fixed it first. Two accounts are the same client only if they share:

1. the same **SIRET** (90 cases), or
2. the same **phone and address**, with no conflicting SIRET (32 cases).

Phone alone is refused: 762 pairs of different companies share a phone number.

**Result:** 5,381 accounts become 5,259 clients. Old codes are all kept in `client_accounts.csv`.

**What it brings together:** 64 duplicates are inside Paris, and their second accounts held 228 jobs, 154 invoices and 20 quotes. The other 58 are Lyon clients created again in Sellsy. Those copies are empty.

*Example:* Maison Saveurs d'Orient was `CLI-20288` and `CLI-30014`. It is now `BRV-04659`, with its 8 other invoices back in one place.

## 4. Strategy 3: recover the missing links

When a shared number exists, we use it. When it is missing, we combine clues, and we keep the link only if **exactly one** answer fits.

| Missing link | Clues used | Found | Column that says how |
|---|---|---|---|
| Invoice → client | Its job (830), then its contract (78), then an exact name (53) | 961 of 961 | `invoices.client_link` |
| Lyon job → machine | Same client + machine type + place, from words like "le frigo cuisine" | 5,468 of 5,808 | `jobs.machine_link` |
| Won quote → invoice | Same client + full amount, 30% deposit or 70% balance, within 200 days | 1,235 of 1,292 | `quote_invoice_links.found_by` |
| Lyon return visit → first visit | Same client, last unfixed breakdown within 90 days | 2,677 | `jobs.first_job_link` (marked "assumed") |
| Paris breakdown email → job | Sender address, within 48 hours | 4,775 of 5,468 | `message_job_links.found_by` |
| Lyon breakdown email → job | Email domain = client name, within 48 hours | 1,331 of 1,792 | `message_job_links.found_by` |
| Parts request on Teams → job | Technician + day + part number | 2,496 of 2,555 | `message_job_links.found_by` |

## 5. Strategy 4: find work that was never invoiced

We compared every chargeable job with every invoice. Chargeable means a breakdown, return visit or leak check without a contract, a breakdown on an Essentiel plan, or a client who was absent. The result is in `jobs.billing_status`, and the price from the 2026 price list is in `missing_invoice_eur_excl_vat`.

| Billing status | Jobs | Missing (excl. VAT) |
|---|---|---|
| No invoice found, older than 6 weeks | 1,251 (362 of them in 2026) | €266,073 (€72,935 in 2026) |
| No invoice yet, last 6 weeks | 268 | €56,501 |
| Maybe invoiced: the client has an invoice with no job number in the next 60 days | 1,693 | Not counted |

Company rule: a report not invoiced after six weeks is never invoiced. The older jobs therefore need a decision by management.

## 6. How we know it is right

- **Nothing lost:** all invoices add up to €32,090,233.80 and all quotes to €55,224,410.20, the same as the raw files.
- **Unpaid bills match to the cent:** 2,339 invoices, €1,935,921.89.
- **No duplicates:** every number (client, machine, job, quote, invoice) appears once in its own table.
- **Quote matching confirmed by installation dates it never used:** all 469 finished installations from a won quote have an invoice, and the 280 final balance invoices we could date all fall 0 to 9 days after the installation.
- **Email matching tested where the answer is known:** right 2,097 times out of 2,098 in Paris.

## 7. What is still uncertain

- 32 clients merged on phone and address, and 777 Lyon emails, should be confirmed by a person.
- 340 Lyon jobs fit several machines and are marked "not linked, ask".
- 57 won quotes have no invoice found. All were accepted since August 2026, so the work may still be in progress.
- 106 invoices, 31 part lines, 14 return visits, 2 quotes and 1 warranty claim point to a job number that is missing from the raw files. We kept the number as it is.
- We followed shared numbers first, then clues. We did not test every possible pair of files.

**Left out on purpose:** message texts, callers' phone numbers, job report texts and staff pay.

## 8. Rebuild it

You need the organisers' raw files in a folder called `data/`, Python and `duckdb`.

```bash
mkdir -p work/tables outputs/crm
cp company_data/scripts/*.py work/
python work/build_tables.py
python work/build_company_data.py company_data
```
