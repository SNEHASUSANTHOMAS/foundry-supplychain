# Supply-Chain Multi-Agent RAG (Azure AI Foundry + Azure AI Search)

A dual-pipeline Retrieval-Augmented Generation (RAG) service built on **Azure AI Foundry**, **Azure Blob Storage**, **Azure AI Search**, and **FastAPI** over 37 supply-chain PDFs in `data/`.

It showcases two distinct RAG architectures side by side:
1. **Foundry Vector Store Multi-Agent RAG (`POST /ask`)**: An orchestrator agent (`supply-chain-orchestrator`) routes incoming questions to 1–3 specialized RAG agents backed by domain-specific Foundry Vector Stores, then synthesizes their findings into a grounded response.
2. **Azure Blob Storage + Azure AI Search RAG (`POST /ask-search`)**: PDFs are uploaded to an Azure Storage Account Blob container (`supply-chain-pdfs`), cracked and indexed in the cloud by an Azure AI Search Blob Indexer (`supply-chain-pdfs-index`), retrieved via hit-highlighted search, and synthesized by the Foundry model with source citations.

## Specialist Agents (Foundry Vector Store Pipeline)

| Agent Name | Vector Store Domain | Focus |
| --- | --- | --- |
| `cnc-machining-agent` | `cnc_machining` | Milling, tolerances, tooling, and engineering guidelines |
| `injection-moulding-agent` | `injection_moulding` | Thermoplastics, mold design, cycle time, and quality |
| `fabrication-rules-agent` | `fabrication_rules` | Metal fabrication, welding standards, packaging, and compliance |
| `should-cost-agent` | `should_cost` | Should-costing formulas, cost heuristics, and market trends |
| `procurement-rfq-agent` | `procurement_rfq` | RFQ templates, supplier quoting, and procurement clauses |

---

## Project Structure

```text
foundry_supplychain/
├── .github/
│   └── workflows/
│       └── deploy-aci.yml          # GitHub Actions CI/CD: build image, push to ACR, deploy to ACI
├── config/                         # Generated provisioning & runtime configuration
│   ├── README.md                   # Details on generated config files
│   └── vector_stores.json          # Domain -> Azure AI Foundry Vector Store ID mapping
├── data/                           # Raw supply-chain PDFs (gitignored; excluded from Docker image)
│   └── README.md                   # Domain filename prefixes and ingestion mapping
├── scripts/                        # One-time setup, data ingestion, and showcase scripts
│   ├── __init__.py
│   ├── README.md                   # Usage notes for setup and diagnostic scripts
│   ├── ingest.py                   # Uploads PDFs from data/ to Foundry Vector Stores -> config/vector_stores.json
│   ├── agents_setup.py             # Registers the 5 specialist RAG agents + orchestrator in Foundry
│   ├── azure_blob_search_rag.py    # Showcase: Azure Blob Storage reader + Azure AI Search indexer + Foundry RAG
│   └── test_llm.py                 # Standalone connectivity smoke test for the Foundry OpenAI endpoint
├── src/                            # Core application runtime (packaged into the Docker image)
│   ├── __init__.py
│   ├── README.md                   # Overview of runtime modules
│   ├── config.py                   # Shared agent specs and orchestrator constants
│   ├── orchestrator.py             # Question routing, specialist invocation, and answer synthesis
│   ├── azure_search_rag.py         # Azure AI Search retrieval (with hit highlights) + Foundry synthesis
│   └── app.py                      # FastAPI app serving the comparison UI (/), /health, /ask, and /ask-search
├── .dockerignore                   # Excludes .venv, .env, data/, and .git from Docker build context
├── .env                            # Local secrets/config (gitignored; never commit)
├── .env.example                    # Template of required environment variables
├── .gitignore                      # Git ignore rules
├── .python-version                 # Pins Python 3.12 for uv
├── Dockerfile                      # Production container image running uvicorn src.app:app
├── pyproject.toml                  # Project dependencies and metadata
├── uv.lock                         # Locked dependency tree for reproducible installs
└── README.md                       # This guide
```

---

## Prerequisites

- **Python 3.12+** and **[uv](https://docs.astral.sh/uv/)**
- **Azure AI Foundry** project with a deployed model (e.g., `gpt-5.6-luna`)
- **Azure Storage Account** (Standard v2, flat Blob Storage, public network access enabled) — for the Blob + AI Search pipeline
- **Azure AI Search** service (Free or Basic tier) — for the Blob + AI Search pipeline
- **Azure authentication**:
  - **Local dev**: `az login` (with `DefaultAzureCredential`)
  - **Docker / CI / ACI**: Service Principal (`AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_CLIENT_SECRET`) or Managed Identity

---

## Quick Start (Local)

### 1. Configure Environment Variables

Copy `.env.example` to `.env` and fill in your values:

```bash
cp .env.example .env
```

- **Required for Foundry (`POST /ask`)**:
  - `PROJECT_ENDPOINT` — Azure AI Foundry project endpoint
  - `MODEL_DEPLOYMENT_NAME` — Model deployment name in Foundry
- **Required for Azure Blob + AI Search (`POST /ask-search`)**:
  - `AZURE_STORAGE_CONNECTION_STRING` — Storage Account connection string (needed for `scripts.azure_blob_search_rag upload/read/index`)
  - `AZURE_SEARCH_ENDPOINT` — Azure AI Search service URL (`https://<name>.search.windows.net`)
  - `AZURE_SEARCH_API_KEY` — Azure AI Search admin/query key (optional if using RBAC + `DefaultAzureCredential`)
  - `AZURE_SEARCH_INDEX_NAME` — Defaults to `supply-chain-pdfs-index`
- **Local auth note**: When using `az login` locally, **leave `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, and `AZURE_CLIENT_SECRET` commented out or unset** in `.env`. Setting placeholder/non-UUID values causes `DefaultAzureCredential` to fail with `client_id should be the id of a Microsoft Entra application`.

### 2. Authenticate & Install Dependencies

```bash
az login
uv sync
```

### 3. (One-Time Setup) Provision Data & Indexes

#### A. Foundry Vector Stores + Multi-Agent Setup
> Skip if `config/vector_stores.json` and the Foundry agents are already provisioned.

```bash
# 1. Upload PDFs from data/ into Azure AI Foundry Vector Stores
uv run python -m scripts.ingest

# 2. Register the 5 specialist RAG agents and the orchestrator in Foundry
uv run python -m scripts.agents_setup
```

#### B. Azure Blob Storage + Azure AI Search Setup
> Skip if your Blob container and AI Search index are already populated.

```bash
# Run step-by-step:
uv run python -m scripts.azure_blob_search_rag upload   # Upload data/*.pdf to Blob container
uv run python -m scripts.azure_blob_search_rag read     # List blobs & read a sample PDF via BlobServiceClient
uv run python -m scripts.azure_blob_search_rag index    # Create index, Blob data source, and run cloud indexer
uv run python -m scripts.azure_blob_search_rag search "CNC milling tolerances"
uv run python -m scripts.azure_blob_search_rag ask "What tolerances apply to CNC milling of aluminum parts?"

# Or run upload -> read -> index -> ask in one command:
uv run python -m scripts.azure_blob_search_rag all
```

### 4. Run the FastAPI Server Locally

```bash
uv run uvicorn src.app:app --reload --host 0.0.0.0 --port 8000
```

Open **http://localhost:8000** in your browser to use the side-by-side comparison UI (**Ask Foundry Vector Store**, **Ask Azure AI Search**, or **Compare Both**), or test the endpoints directly:

```bash
# Health check
curl http://localhost:8000/health

# Pipeline 1: Foundry Vector Store Multi-Agent RAG
curl -X POST http://localhost:8000/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "What tolerances apply to CNC milling of aluminum parts?"}'

# Pipeline 2: Azure Blob Storage + Azure AI Search RAG
curl -X POST http://localhost:8000/ask-search \
  -H "Content-Type: application/json" \
  -d '{"question": "What tolerances apply to CNC milling of aluminum parts?", "domain": "cnc_machining"}'
```

Interactive OpenAPI docs are available at **http://localhost:8000/docs**.

---

## Run with Docker (Local Container Test)

The container packages `src/` (`Dockerfile`) and requires Service Principal credentials in `.env` (`AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_CLIENT_SECRET`):

```bash
docker build -t supply-chain-agent .
docker run --rm -p 8000:8000 --env-file .env supply-chain-agent
```

Visit **http://localhost:8000** or **http://localhost:8000/health**.

---

## Live Deployment (Azure Container Instances via GitHub Actions)

Pushing to `main` (or triggering **workflow_dispatch** in GitHub Actions) runs `.github/workflows/deploy-aci.yml`, which:
1. Logs into Azure and Azure Container Registry (`acrsupplychainsneha`)
2. Builds and pushes the Docker image tagged with `${{ github.sha }}`
3. Deploys the container to Azure Container Instances (`aci-supply-chain-agent` in `RG_Foundry2`, `uksouth`, port `8000`)

### Required GitHub Repository Secrets
- `AZURE_CREDENTIALS` — Azure Service Principal JSON for `azure/login@v2`
- `PROJECT_ENDPOINT` — Azure AI Foundry project endpoint
- `MODEL_DEPLOYMENT_NAME` — Model deployment name
- `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_CLIENT_SECRET` — Service Principal credentials for `DefaultAzureCredential` inside the container
- `AZURE_SEARCH_ENDPOINT` — Azure AI Search endpoint (for `/ask-search`)
- `AZURE_SEARCH_API_KEY` — Azure AI Search key (for `/ask-search`)
- `AZURE_SEARCH_INDEX_NAME` — Optional (set to `supply-chain-pdfs-index` if customized)

### Live Endpoints (ACI)

- **Comparison Web UI:** `http://supply-chain-sneha.uksouth.azurecontainer.io:8000`
- **API Docs (Swagger):** `http://supply-chain-sneha.uksouth.azurecontainer.io:8000/docs`
- **Health Check:** `http://supply-chain-sneha.uksouth.azurecontainer.io:8000/health`

```bash
# Verify live container health
curl http://supply-chain-sneha.uksouth.azurecontainer.io:8000/health

# Test live Foundry Vector Store RAG
curl -X POST http://supply-chain-sneha.uksouth.azurecontainer.io:8000/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "What tolerances apply to CNC milling of aluminum parts?"}'

# Test live Azure AI Search RAG
curl -X POST http://supply-chain-sneha.uksouth.azurecontainer.io:8000/ask-search \
  -H "Content-Type: application/json" \
  -d '{"question": "What tolerances apply to CNC milling of aluminum parts?"}'

# Check container status or logs via Azure CLI
az container show --resource-group RG_Foundry2 --name aci-supply-chain-agent \
  --query "{state:instanceView.state, fqdn:ipAddress.fqdn}" -o json
az container logs --resource-group RG_Foundry2 --name aci-supply-chain-agent
```
