"""Check that numpy_search (by hand) finds the same chunks as search_docs (ChromaDB)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # so "import rag" finds rag.py

import rag

question = "Can I quit a class after the first week?"

docs = rag.load_documents()
chunks = rag.make_chunks(docs)
vectors = rag.embed([c["text"] for c in chunks])

by_hand = rag.numpy_search(question, chunks, vectors, k=3)
by_chroma = rag.search_docs(question, k=3)

print("numpy_search:")
for hit in by_hand:
    print(" ", round(hit["score"], 3), hit["id"])

print("search_docs:")
for hit in by_chroma:
    print(" ", round(hit["score"], 3), hit["id"])

same = [h["id"] for h in by_hand] == [h["id"] for h in by_chroma]
print("RESULT:", "SAME" if same else "DIFFERENT")