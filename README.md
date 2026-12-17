# Glovo Lakehouse on Azure Databricks
 
End-to-end data engineering project for a food-delivery platform (Glovo, Poland). Raw Parquet
files land in Azure Data Lake Storage, are ingested incrementally with Auto Loader into a
Unity Catalog lakehouse, cleaned and validated through a **Bronze → Silver → Gold** (Medallion)
architecture, and modelled as a **star schema** with business marts and 20 analytical SQL queries.
The whole pipeline runs as one orchestrated Databricks Job.
 
**Status:** Bronze, Silver, Gold and orchestration are complete. Next: incremental second data
delivery, Lakeflow Declarative Pipelines, Power BI and CI/CD with Asset Bundles (see [Roadmap](#roadmap)).
 
---
 
## Architecture
 
```mermaid
flowchart LR
    A[ADLS Gen2<br/>source container<br/>10 Parquet files] -->|Auto Loader| B[Bronze<br/>raw + audit columns]
    B --> C[Silver<br/>typed, cleaned, deduplicated]
    C -.rejected rows.-> Q[(silver.quarantine<br/>row + reason)]
    C --> D[Gold<br/>star schema + SCD2]
    D --> E[Marts + 20 business queries]
    J{{Databricks Job<br/>15 tasks}} -.orchestrates.-> B & C & D & E
```
 
| Layer | What happens | Tools |
|---|---|---|
| Storage & security | ADLS Gen2 containers per layer, access through a managed identity (no keys) | Azure Storage, Access Connector, Unity Catalog external locations |
| Bronze | Raw data as received, incremental (only new files), plus `_ingested_at` and `_source_file` | Auto Loader, Structured Streaming (`availableNow`), Delta Lake |
| Silver | Types, formats, mappings, deduplication, city matching; rows that break a rule go to quarantine with a reason; every table reconciles | PySpark, shared tested functions (`src/glovo/silver/cleaning.py`) |
| Gold | Star schema (7 dimensions incl. SCD Type 2, 2 facts), 4 marts, 20 business queries | Spark SQL, `MERGE INTO`, window functions |
| Orchestration | One job runs all 15 notebooks in dependency order, ~6 minutes end to end | Databricks Jobs (serverless) |
| Quality & CI | Lint, format check and unit tests on every pull request | GitHub Actions, ruff, pytest |
 
## Dataset
 
Synthetic Glovo Poland data: **10 tables, ~277k rows, 36 Polish cities, 2023–2024, PLN**.
The data behaves like a real delivery business (growth, lunch and dinner peaks, busier weekends,
seasonal cuisines, delivery time driven by distance and vehicle, reviews that drop with late
deliveries) and contains **intentional data-quality problems**: 4 timestamp formats, prices
stored as text with commas and `zł`, 18 spellings of 4 payment methods, duplicates, orphan
foreign keys, impossible values. See [docs/data_dictionary.md](docs/data_dictionary.md).
 
The data is not stored in Git: download `glovo_parquet.zip` from the
[Releases](https://github.com/Hamody22-gif/glovo-lakehouse-azure-databricks/releases) page.
 
## Data quality: nothing disappears silently
 
Bad rows are never deleted. They are written to `silver.quarantine` with the original row (JSON)
and a reason, and every Silver table proves it lost nothing:
 
**Bronze rows = Silver rows + removed duplicates + quarantined rows**
 
| Table | Bronze | Silver | Duplicates | Quarantined | Main reasons |
|---|---:|---:|---:|---:|---|
| restaurants | 1,236 | 1,200 | 36 | 0 | |
| customers | 20,600 | 20,000 | 600 | 0 | |
| menu_items | 5,019 | 4,975 | 0 | 44 | negative price |
| orders | 51,500 | 45,378 | 1,500 | 4,622 | unknown customer/restaurant, impossible distance, delivered before placed, no courier |
| order_items | 103,669 | 81,923 | 3,987 | 17,759 | order rejected, unknown menu item, invalid quantity/price |
| payments | 55,164 | 43,591 | 2,639 | 8,934 | order rejected, conflicting payment methods, orphan, negative amount |
| reviews | 37,842 | 31,380 | 1,102 | 5,360 | order rejected, orphan, score outside 1–5 |
 
A `mart_data_quality` table turns the quarantine into a report per table and reason.
 
## Gold: star schema
 
- **Facts:** `fact_orders` (one row per order: delivery times, order value, payment, review) and
  `fact_order_items` (one row per order line). Both reconcile to the same revenue.
- **Dimensions:** `dim_date` (2023–2030, Polish public holidays), `dim_city`, `dim_customer`,
  `dim_courier`, `dim_menu_item`, and `dim_restaurant` as **SCD Type 2** (history kept with
  `valid_from` / `valid_to` / `is_current`, loaded with `MERGE INTO`).
- Facts join the SCD2 dimension **by date range**, so each order links to the restaurant version
  that was valid on the order date. Missing links point to a `-1 Unknown` row, so no order is lost.
- **Marts:** daily KPIs per city, restaurant performance (with revenue rank per city), courier
  performance, data quality.
 
## Key findings
 
From [`notebooks/03_gold/06_business_queries`](notebooks/03_gold/06_business_queries):
 
- Revenue grew **32%** from 2023 to 2024, with a summer dip and a strong September–December
- Warszawa brings **23%** of revenue; burgers, pizza, sushi and kebab bring **52%**
- Demand peaks at **19:00** and **12:00**; weekends have **23%** more orders per day
- Delivery time grows with distance: **22 min** under 1 km → **60 min** over 10 km
- Late deliveries drive bad reviews: **3.6%** bad reviews under 30 min vs **27.3%** over 60 min
- Problems in orders cascade: orders lose 9%, but items, payments and reviews lose **14–17%**
 
## Design decisions
 
- **Quarantine instead of delete**, with a reason per row and a reconciliation check per table
- **One reason per row**: rules are checked in a fixed order, so counts never double up
- **Shared, unit-tested cleaning functions** (`city_key`, `clean_price`) used by several notebooks
- **SCD type chosen per dimension**: Type 2 only for restaurants, where history changes the
  answer (revenue by cuisine); Type 1 elsewhere
- **Idempotent pipeline**: re-running the job changes nothing (Auto Loader checkpoints skip
  files already read, Silver tables are overwritten, the SCD2 table is created once and loaded
  with `MERGE`)
- **Silver tasks run in sequence**, because they all write to the same quarantine table; Gold
  dimensions run in parallel; `max_concurrent_runs = 1` so two runs never race
 
## Repository layout
 
```
.github/workflows/   CI: ruff lint + format check, pytest on every pull request
src/glovo/silver/    Shared cleaning functions used by the Silver notebooks
tests/unit/          Unit tests for the cleaning functions (local SparkSession)
notebooks/
  00_profiling/      Exploration of the 10 source tables
  01_bronze/         Auto Loader ingestion
  02_silver/         One notebook per table, with quarantine and reconciliation
  03_gold/           dim_date, dimensions, SCD2 restaurant, facts, marts, business queries
jobs/                Databricks job definition (glovo_pipeline.yml)
docs/                Data dictionary, notebook exports with outputs
```
 
## Run it
 
1. Azure: storage account with `source`, `bronze`, `silver`, `gold` containers, an Access
   Connector with *Storage Blob Data Contributor*, and a Databricks workspace (Premium).
2. Unity Catalog: storage credential, external locations, catalog `glovo_dev` with schemas
   `bronze`, `silver`, `gold`.
3. Upload the 10 Parquet files to the `source` container (one folder per table).
4. Clone this repository as a Databricks Git folder and run the job defined in
   `jobs/glovo_pipeline.yml` (or the notebooks in order).
 
Run the unit tests locally:
 
```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest
```
 
## Roadmap
 
- [x] Data profiling and data dictionary
- [x] Azure storage, Unity Catalog, external locations (managed identity)
- [x] Bronze: incremental ingestion with Auto Loader
- [x] Silver: cleaning, quarantine and reconciliation for 10 tables
- [x] Gold: star schema with SCD Type 2, marts, 20 business queries
- [x] Orchestration: Databricks Job, 15 tasks
- [ ] Second data delivery: incremental load, SCD2 history, file-arrival trigger
- [ ] Lakeflow Declarative Pipelines (DLT) with expectations
- [ ] Power BI dashboard on the Gold marts
- [ ] CI/CD with Databricks Asset Bundles
- [ ] GenAI: moderation of review comments with `ai_query()`
 
