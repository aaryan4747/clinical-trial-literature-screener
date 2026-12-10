"""Retrieval layer: local FAISS RAG over synthetic abstracts + live PubMed E-utilities client."""

from src.retrieval.pubmed_client import PubMedClient
from src.retrieval.rag_store import SyntheticRAGStore

__all__ = ["SyntheticRAGStore", "PubMedClient"]
