"""FastAPI service exposing the Foundry multi-agent supply-chain RAG app."""

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from src.azure_search_rag import ask_with_azure_search
from src.orchestrator import ask_supply_chain

app = FastAPI(
    title="Supply-Chain Multi-Agent RAG API",
    description="Orchestrates specialized Azure AI Foundry RAG agents for supply-chain queries.",
    version="0.1.0",
)

INDEX_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>Supply-Chain Foundry AI</title>
  <style>
    body { font-family: system-ui, sans-serif; max-width: 960px; margin: 36px auto; padding: 0 16px; color: #1f2328; }
    h2 { margin-bottom: 6px; }
    .subtitle { color: #57606a; margin-top: 0; margin-bottom: 20px; font-size: 14px; }
    textarea { width: 100%; height: 84px; padding: 10px; font-size: 15px; box-sizing: border-box; border: 1px solid #d0d7de; border-radius: 6px; }
    .controls { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-top: 10px; }
    button { padding: 10px 16px; font-size: 14px; font-weight: 600; cursor: pointer; border-radius: 6px; border: 1px solid transparent; }
    .btn-vector { background: #0969da; color: #fff; }
    .btn-search { background: #1f883d; color: #fff; }
    .btn-both { background: #f6f8fa; color: #24292f; border-color: #d0d7de; }
    select { padding: 9px 10px; font-size: 14px; border-radius: 6px; border: 1px solid #d0d7de; background: #fff; }
    .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-top: 22px; }
    @media (max-width: 760px) { .grid { grid-template-columns: 1fr; } }
    .card { border: 1px solid #d0d7de; border-radius: 8px; padding: 14px; background: #fff; }
    .card h3 { margin: 0 0 6px 0; font-size: 16px; display: flex; align-items: center; gap: 8px; }
    .badge { font-size: 11px; padding: 2px 8px; border-radius: 999px; font-weight: 600; }
    .badge-vector { background: #ddf4ff; color: #0969da; }
    .badge-search { background: #dafbe1; color: #1a7f37; }
    .meta { color: #57606a; font-size: 13px; margin: 6px 0 10px 0; min-height: 18px; }
    pre { white-space: pre-wrap; background: #f6f8fa; padding: 12px; border-radius: 6px; font-size: 13.5px; margin: 0; }
  </style>
</head>
<body>
  <h2>Supply-Chain RAG Showcase (Azure AI Foundry)</h2>
  <p class="subtitle">Compare <strong>Foundry Vector Store Multi-Agent RAG</strong> vs <strong>Azure Blob Storage + Azure AI Search RAG</strong> on the same supply-chain PDFs.</p>
  <textarea id="q" placeholder="Ask about CNC machining, injection moulding, fabrication rules, should-costing, or RFQs..."></textarea>
  <div class="controls">
    <button class="btn-vector" onclick="askVector()">Ask Foundry Vector Store</button>
    <button class="btn-search" onclick="askSearch()">Ask Azure AI Search</button>
    <button class="btn-both" onclick="askBoth()">Compare Both</button>
    <select id="domain" title="Optional domain filter for Azure AI Search">
      <option value="">All domains (AI Search)</option>
      <option value="cnc_machining">cnc_machining</option>
      <option value="injection_moulding">injection_moulding</option>
      <option value="fabrication_rules">fabrication_rules</option>
      <option value="should_cost">should_cost</option>
      <option value="procurement_rfq">procurement_rfq</option>
    </select>
  </div>

  <div class="grid">
    <div class="card">
      <h3>Foundry Vector Store <span class="badge badge-vector">POST /ask</span></h3>
      <div id="meta-vector" class="meta">Multi-agent FileSearchTool over Foundry Vector Stores.</div>
      <pre id="out-vector" style="display:none"></pre>
    </div>
    <div class="card">
      <h3>Azure Blob + AI Search <span class="badge badge-search">POST /ask-search</span></h3>
      <div id="meta-search" class="meta">Azure Blob Storage indexer + Azure AI Search + Foundry LLM.</div>
      <pre id="out-search" style="display:none"></pre>
    </div>
  </div>

  <script>
    async function askVector() {
      const q = document.getElementById('q').value.trim();
      if (!q) return;
      const meta = document.getElementById('meta-vector');
      const out = document.getElementById('out-vector');
      meta.textContent = 'Consulting Foundry Vector Store agents...';
      out.style.display = 'none';
      const res = await fetch('/ask', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({question: q})
      });
      const data = await res.json();
      meta.textContent = res.ok
        ? 'Agents consulted: ' + (data.agents_consulted || []).join(', ')
        : 'Error (' + res.status + ')';
      out.textContent = data.answer || JSON.stringify(data, null, 2);
      out.style.display = 'block';
    }

    async function askSearch() {
      const q = document.getElementById('q').value.trim();
      if (!q) return;
      const domain = document.getElementById('domain').value || null;
      const meta = document.getElementById('meta-search');
      const out = document.getElementById('out-search');
      meta.textContent = 'Querying Azure AI Search index...';
      out.style.display = 'none';
      const res = await fetch('/ask-search', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({question: q, domain})
      });
      const data = await res.json();
      if (res.ok) {
        const srcs = (data.sources || []).map(s => `${s.file} (${s.domain}, ${s.score})`).join(' | ');
        meta.textContent = srcs ? 'Sources: ' + srcs : 'No matching documents';
      } else {
        meta.textContent = 'Error (' + res.status + ')';
      }
      out.textContent = data.answer || JSON.stringify(data, null, 2);
      out.style.display = 'block';
    }

    function askBoth() {
      askVector();
      askSearch();
    }
  </script>
</body>
</html>"""


class QueryRequest(BaseModel):
    question: str = Field(..., min_length=3, description="Supply-chain question to ask the agents.")


class SearchQueryRequest(BaseModel):
    question: str = Field(..., min_length=3, description="Supply-chain question to answer via Azure AI Search.")
    domain: str | None = Field(default=None, description="Optional domain filter (e.g. cnc_machining).")
    top: int = Field(default=5, ge=1, le=20, description="Number of Azure AI Search results to retrieve.")


@app.get("/", response_class=HTMLResponse)
def home() -> str:
    """Serve a simple web UI for querying the multi-agent supply-chain app."""
    return INDEX_HTML


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness probe for Azure Container Instances."""
    return {"status": "ok"}


@app.post("/ask")
def ask(req: QueryRequest) -> dict:
    """Run multi-agent RAG orchestration over Foundry Vector Stores."""
    try:
        return ask_supply_chain(req.question)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/ask-search")
def ask_search(req: SearchQueryRequest) -> dict:
    """Run RAG using Azure Blob Storage + Azure AI Search + Foundry LLM."""
    try:
        return ask_with_azure_search(req.question, top=req.top, domain=req.domain)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

