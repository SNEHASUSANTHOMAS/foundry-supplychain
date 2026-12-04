"""Runtime RAG helper backed by Azure AI Search (indexed from Azure Blob Storage)."""

import os
from functools import lru_cache

from azure.ai.projects import AIProjectClient
from azure.core.credentials import AzureKeyCredential
from azure.identity import DefaultAzureCredential
from azure.search.documents import SearchClient
from dotenv import load_dotenv

load_dotenv()

DEFAULT_INDEX = "supply-chain-pdfs-index"


def _get_search_credential():
    """Return AzureKeyCredential if AZURE_SEARCH_API_KEY is set, else DefaultAzureCredential."""
    api_key = os.getenv("AZURE_SEARCH_API_KEY")
    return AzureKeyCredential(api_key) if api_key else DefaultAzureCredential()


@lru_cache(maxsize=1)
def _get_openai_client():
    """Return a cached Foundry OpenAI-compatible client."""
    project = AIProjectClient(
        endpoint=os.environ["PROJECT_ENDPOINT"],
        credential=DefaultAzureCredential(),
    )
    return project.get_openai_client()


def search_index(query: str, top: int = 5, domain: str | None = None) -> list[dict]:
    """Query Azure AI Search and return matching PDF excerpts using hit highlights."""
    search_client = SearchClient(
        endpoint=os.environ["AZURE_SEARCH_ENDPOINT"],
        index_name=os.getenv("AZURE_SEARCH_INDEX_NAME", DEFAULT_INDEX),
        credential=_get_search_credential(),
    )
    odata_filter = f"domain eq '{domain}'" if domain else None
    results = search_client.search(
        search_text=query,
        filter=odata_filter,
        top=top,
        select=["metadata_storage_name", "domain", "content"],
        highlight_fields="content-5",
        highlight_pre_tag="",
        highlight_post_tag="",
    )

    hits: list[dict] = []
    for doc in results:
        highlights = (doc.get("@search.highlights") or {}).get("content") or []
        if highlights:
            snippet = " ... ".join(h.strip().replace("\n", " ") for h in highlights)[:1500]
        else:
            snippet = (doc.get("content") or "").strip().replace("\n", " ")[:1200]
        hits.append(
            {
                "file": doc.get("metadata_storage_name"),
                "domain": doc.get("domain"),
                "score": doc.get("@search.score"),
                "snippet": snippet,
            }
        )
    return hits


def ask_with_azure_search(question: str, top: int = 5, domain: str | None = None) -> dict:
    """Retrieve PDF excerpts from Azure AI Search and synthesize an answer via Foundry."""
    hits = search_index(question, top=top, domain=domain)
    if not hits:
        return {
            "question": question,
            "backend": "azure-blob-ai-search",
            "sources": [],
            "answer": "No matching documents found in Azure AI Search.",
        }

    context = "\n\n".join(
        f"[{i + 1}] {h['file']} (domain={h['domain']}): {h['snippet']}"
        for i, h in enumerate(hits)
    )
    oai = _get_openai_client()
    response = oai.responses.create(
        model=os.environ["MODEL_DEPLOYMENT_NAME"],
        input=(
            "Answer the supply-chain question using ONLY the Azure AI Search excerpts below. "
            "Cite the source filenames in brackets.\n\n"
            f"Question: {question}\n\n"
            f"Azure AI Search Excerpts:\n{context}"
        ),
    )
    return {
        "question": question,
        "backend": "azure-blob-ai-search",
        "sources": [
            {"file": h["file"], "domain": h["domain"], "score": round(h["score"] or 0.0, 3)}
            for h in hits
        ],
        "answer": response.output_text or "",
    }

