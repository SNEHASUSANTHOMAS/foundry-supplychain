"""Showcase: Azure Blob Storage reader + Azure AI Search indexer + Foundry RAG.

Uses the same supply-chain PDFs in ``data/`` to demonstrate:
1. Uploading PDFs to an Azure Storage Account Blob container.
2. Reading/listing blobs and downloading blob bytes via ``BlobServiceClient``.
3. Creating an Azure AI Search index, Blob data source, and indexer to crack/index PDFs.
4. Querying Azure AI Search and grounding an Azure AI Foundry LLM response.
"""

import argparse
import os
import sys
import time
from pathlib import Path

from azure.core.exceptions import ResourceExistsError
from azure.identity import DefaultAzureCredential
from azure.search.documents.indexes import SearchIndexClient, SearchIndexerClient
from azure.search.documents.indexes.models import (
    FieldMapping,
    FieldMappingFunction,
    SearchableField,
    SearchFieldDataType,
    SearchIndex,
    SearchIndexer,
    SearchIndexerDataContainer,
    SearchIndexerDataSourceConnection,
    SemanticConfiguration,
    SemanticField,
    SemanticPrioritizedFields,
    SemanticSearch,
    SimpleField,
)
from azure.storage.blob import BlobServiceClient
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.ingest import DOMAIN_PREFIXES, get_domain_files  # noqa: E402
from src.azure_search_rag import (  # noqa: E402
    DEFAULT_INDEX,
    _get_search_credential,
    ask_with_azure_search,
    search_index,
)

load_dotenv()

DEFAULT_CONTAINER = "supply-chain-pdfs"
DEFAULT_DATASOURCE = "supply-chain-blob-ds"
DEFAULT_INDEXER = "supply-chain-blob-indexer"


def _get_credential() -> DefaultAzureCredential:
    return DefaultAzureCredential()


def _get_blob_service_client() -> BlobServiceClient:
    """Create a BlobServiceClient from connection string or account URL + Entra ID."""
    conn_str = os.getenv("AZURE_STORAGE_CONNECTION_STRING")
    if conn_str:
        return BlobServiceClient.from_connection_string(conn_str)
    account_url = os.environ["AZURE_STORAGE_ACCOUNT_URL"]
    return BlobServiceClient(account_url=account_url, credential=_get_credential())


def _container_name() -> str:
    return os.getenv("AZURE_STORAGE_CONTAINER_NAME", DEFAULT_CONTAINER)


def _index_name() -> str:
    return os.getenv("AZURE_SEARCH_INDEX_NAME", DEFAULT_INDEX)


def upload_pdfs_to_blob(overwrite: bool = False) -> int:
    """Upload PDFs from data/ to Azure Blob Storage under <domain>/<filename>."""
    blob_service = _get_blob_service_client()
    container_name = _container_name()
    container = blob_service.get_container_client(container_name)
    try:
        container.create_container()
        print(f"Created blob container '{container_name}'")
    except ResourceExistsError:
        print(f"Using existing blob container '{container_name}'")

    uploaded = 0
    for domain, prefixes in DOMAIN_PREFIXES.items():
        for pdf_path in get_domain_files(prefixes):
            blob_name = f"{domain}/{pdf_path.name}"
            blob_client = container.get_blob_client(blob_name)
            if not overwrite and blob_client.exists():
                print(f"[skip] {blob_name} already exists")
                continue
            with pdf_path.open("rb") as fh:
                blob_client.upload_blob(
                    fh,
                    overwrite=True,
                    metadata={"domain": domain},
                )
            uploaded += 1
            print(f"[uploaded] {blob_name} ({pdf_path.stat().st_size // 1024} KB)")

    print(f"Upload complete: {uploaded} PDF(s) uploaded to '{container_name}'.")
    return uploaded


def read_blobs(limit: int = 10, download_sample: bool = True) -> list[str]:
    """List blobs in the container and optionally read the first blob's bytes."""
    blob_service = _get_blob_service_client()
    container = blob_service.get_container_client(_container_name())
    blobs = list(container.list_blobs(include=["metadata"]))

    print(f"Found {len(blobs)} blob(s) in '{_container_name()}':")
    for blob in blobs[:limit]:
        domain = (blob.metadata or {}).get("domain", "unknown")
        size_kb = (blob.size or 0) // 1024
        print(f"  - {blob.name} ({size_kb} KB, domain={domain})")

    if download_sample and blobs:
        sample_name = blobs[0].name
        data = container.get_blob_client(sample_name).download_blob().readall()
        header = data[:8].decode("latin-1", errors="replace")
        print(f"\nRead sample blob '{sample_name}': {len(data)} bytes (header={header!r})")

    return [b.name for b in blobs]


def create_or_update_index() -> str:
    """Create or update the Azure AI Search index for supply-chain PDFs."""
    endpoint = os.environ["AZURE_SEARCH_ENDPOINT"]
    index_name = _index_name()
    index_client = SearchIndexClient(endpoint=endpoint, credential=_get_search_credential())

    fields = [
        SimpleField(name="id", type=SearchFieldDataType.String, key=True),
        SearchableField(name="content", type=SearchFieldDataType.String, analyzer_name="en.lucene"),
        SimpleField(
            name="metadata_storage_name",
            type=SearchFieldDataType.String,
            filterable=True,
            sortable=True,
        ),
        SimpleField(name="metadata_storage_path", type=SearchFieldDataType.String, filterable=True),
        SimpleField(
            name="domain",
            type=SearchFieldDataType.String,
            filterable=True,
            facetable=True,
        ),
    ]

    semantic_search = SemanticSearch(
        configurations=[
            SemanticConfiguration(
                name="default-semantic",
                prioritized_fields=SemanticPrioritizedFields(
                    title_field=SemanticField(field_name="metadata_storage_name"),
                    content_fields=[SemanticField(field_name="content")],
                ),
            )
        ]
    )

    index = SearchIndex(name=index_name, fields=fields, semantic_search=semantic_search)
    result = index_client.create_or_update_index(index)
    print(f"Search index ready: '{result.name}'")
    return result.name


def _get_datasource_connection_string() -> str:
    """Return a Blob connection string or Managed Identity ResourceId string for Search."""
    conn_str = os.getenv("AZURE_STORAGE_CONNECTION_STRING")
    if conn_str:
        return conn_str
    resource_id = os.environ["AZURE_STORAGE_RESOURCE_ID"]
    return f"ResourceId={resource_id};"


def create_and_run_indexer(wait_seconds: int = 60) -> None:
    """Create/update the Blob data source and indexer, run it, and poll status."""
    endpoint = os.environ["AZURE_SEARCH_ENDPOINT"]
    index_name = create_or_update_index()
    indexer_client = SearchIndexerClient(endpoint=endpoint, credential=_get_search_credential())

    ds_name = os.getenv("AZURE_SEARCH_DATASOURCE_NAME", DEFAULT_DATASOURCE)
    data_source = SearchIndexerDataSourceConnection(
        name=ds_name,
        type="azureblob",
        connection_string=_get_datasource_connection_string(),
        container=SearchIndexerDataContainer(name=_container_name()),
    )
    indexer_client.create_or_update_data_source_connection(data_source)
    print(f"Data source ready: '{ds_name}'")

    indexer_name = os.getenv("AZURE_SEARCH_INDEXER_NAME", DEFAULT_INDEXER)
    indexer = SearchIndexer(
        name=indexer_name,
        data_source_name=ds_name,
        target_index_name=index_name,
        field_mappings=[
            FieldMapping(
                source_field_name="metadata_storage_path",
                target_field_name="id",
                mapping_function=FieldMappingFunction(name="base64Encode"),
            ),
            FieldMapping(source_field_name="domain", target_field_name="domain"),
        ],
    )
    indexer_client.create_or_update_indexer(indexer)
    print(f"Indexer ready: '{indexer_name}'. Triggering run...")
    indexer_client.run_indexer(indexer_name)

    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        status = indexer_client.get_indexer_status(indexer_name)
        last_run = status.last_result
        if last_run and last_run.status in {"success", "transientFailure", "persistentFailure"}:
            print(
                f"Indexer run finished: status={last_run.status}, "
                f"items_processed={last_run.item_count}, failed={last_run.failed_item_count}"
            )
            return
        time.sleep(3)

    print("Indexer is still running in Azure AI Search (check progress in the Azure Portal).")


def main() -> None:
    """CLI entrypoint for the Azure Blob Storage + Azure AI Search showcase."""
    parser = argparse.ArgumentParser(
        description="Showcase Azure Blob Storage reader, Azure AI Search indexer, and Foundry RAG."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    up = sub.add_parser("upload", help="Upload data/*.pdf to Azure Blob Storage.")
    up.add_argument("--overwrite", action="store_true", help="Overwrite existing blobs.")

    rd = sub.add_parser("read", help="List blobs and read a sample PDF from Azure Blob Storage.")
    rd.add_argument("--limit", type=int, default=10, help="Max blobs to list.")

    ix = sub.add_parser("index", help="Create Search index, Blob data source, and run indexer.")
    ix.add_argument("--wait", type=int, default=60, help="Seconds to poll indexer status.")

    sr = sub.add_parser("search", help="Query Azure AI Search directly.")
    sr.add_argument("query", help="Search query text.")
    sr.add_argument("--top", type=int, default=5)
    sr.add_argument("--domain", default=None, help="Optional domain filter (e.g. cnc_machining).")

    ak = sub.add_parser("ask", help="Retrieve via Azure AI Search and answer with Foundry model.")
    ak.add_argument("question", help="Supply-chain question.")
    ak.add_argument("--top", type=int, default=5)
    ak.add_argument("--domain", default=None, help="Optional domain filter.")

    al = sub.add_parser("all", help="Run upload -> read -> index -> ask end-to-end.")
    al.add_argument(
        "--question",
        default="What tolerances apply to CNC milling of aluminum parts?",
        help="Sample question for the final RAG step.",
    )

    args = parser.parse_args()

    if args.command == "upload":
        upload_pdfs_to_blob(overwrite=args.overwrite)
    elif args.command == "read":
        read_blobs(limit=args.limit)
    elif args.command == "index":
        create_and_run_indexer(wait_seconds=args.wait)
    elif args.command == "search":
        for hit in search_index(args.query, top=args.top, domain=args.domain):
            print(f"- {hit['file']} [{hit['domain']}] (score={hit['score']:.3f})\n  {hit['snippet'][:200]}...")
    elif args.command == "ask":
        print(ask_with_azure_search(args.question, top=args.top, domain=args.domain)["answer"])
    elif args.command == "all":
        upload_pdfs_to_blob()
        read_blobs()
        create_and_run_indexer()
        print("\n--- Foundry RAG Answer ---")
        print(ask_with_azure_search(args.question)["answer"])


if __name__ == "__main__":
    main()

