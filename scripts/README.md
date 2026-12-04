# `scripts/` — Setup, Ingestion & Smoke Tests

One-time provisioning and diagnostic scripts run from the project root:

- `ingest.py`: Uploads PDFs from `data/` into Azure AI Foundry Vector Stores and writes `config/vector_stores.json`.
- `agents_setup.py`: Registers the 5 specialist RAG agents and `supply-chain-orchestrator` in Azure AI Foundry.
- `test_llm.py`: Quick standalone smoke test to verify Foundry OpenAI endpoint connectivity.
- `azure_blob_search_rag.py`: Showcase script that uploads `data/` PDFs to Azure Blob Storage, reads blobs via `BlobServiceClient`, indexes them with an Azure AI Search Blob indexer, and answers questions with Foundry.

