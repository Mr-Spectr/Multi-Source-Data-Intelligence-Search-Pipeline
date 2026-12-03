"""Full-text, filtered, sorted, paginated, and highlighted search via OpenSearch."""

from typing import Any, Literal
import uuid

from opensearchpy import OpenSearch

from app.core.config import get_settings

SortOrder = Literal[
    "relevance",
    "created_at_desc",
    "created_at_asc",
    "updated_at_desc",
    "title_asc",
]


class SearchService:
    """Query OpenSearch documents with full-text search, filters, sorting, and highlights."""

    def __init__(self, client: OpenSearch, index_name: str | None = None) -> None:
        self.client = client
        self.index_name = index_name or get_settings().opensearch_index_name

    def _build_sort(self, sort_by: SortOrder, has_query: bool) -> list[dict[str, Any]]:
        if sort_by == "created_at_desc":
            return [{"created_at": {"order": "desc"}}]
        if sort_by == "created_at_asc":
            return [{"created_at": {"order": "asc"}}]
        if sort_by == "updated_at_desc":
            return [{"updated_at": {"order": "desc"}}]
        if sort_by == "title_asc":
            return [{"title.keyword": {"order": "asc", "missing": "_last"}}]
        if has_query:
            return ["_score", {"created_at": {"order": "desc"}}]
        return [{"created_at": {"order": "desc"}}]

    def search(
        self,
        *,
        q: str | None = None,
        source_type: str | None = None,
        content_type: str | None = None,
        source_id: uuid.UUID | None = None,
        source_url: str | None = None,
        page: int = 1,
        page_size: int = 20,
        sort_by: SortOrder = "relevance",
    ) -> dict[str, Any]:
        """Execute full-text and filtered search against OpenSearch."""
        if not self.client.indices.exists(index=self.index_name):
            return {
                "total": 0,
                "page": page,
                "page_size": page_size,
                "results": [],
            }

        must_clauses: list[dict[str, Any]] = []
        filter_clauses: list[dict[str, Any]] = []

        cleaned_q = q.strip() if q else ""
        if cleaned_q:
            must_clauses.append(
                {
                    "multi_match": {
                        "query": cleaned_q,
                        "fields": ["title^2", "content"],
                        "type": "best_fields",
                        "operator": "or",
                    }
                }
            )
        else:
            must_clauses.append({"match_all": {}})

        if source_type:
            filter_clauses.append({"term": {"source_type": source_type}})
        if content_type:
            filter_clauses.append({"term": {"content_type": content_type}})
        if source_id:
            filter_clauses.append({"term": {"source_id": str(source_id)}})
        if source_url:
            filter_clauses.append({"term": {"source_url": source_url}})

        from_offset = max(0, (page - 1) * page_size)
        query_body: dict[str, Any] = {
            "from": from_offset,
            "size": page_size,
            "query": {
                "bool": {
                    "must": must_clauses,
                    "filter": filter_clauses,
                }
            },
            "sort": self._build_sort(sort_by, has_query=bool(cleaned_q)),
        }

        if cleaned_q:
            query_body["highlight"] = {
                "pre_tags": ["<mark>"],
                "post_tags": ["</mark>"],
                "fields": {
                    "title": {"number_of_fragments": 1},
                    "content": {"fragment_size": 180, "number_of_fragments": 3},
                },
            }

        raw_response = self.client.search(index=self.index_name, body=query_body)
        hits_block = raw_response.get("hits", {})
        total_raw = hits_block.get("total", 0)
        total = total_raw.get("value", 0) if isinstance(total_raw, dict) else int(total_raw)

        formatted_hits: list[dict[str, Any]] = []
        for hit in hits_block.get("hits", []):
            src = hit.get("_source", {})
            formatted_hits.append(
                {
                    "document_id": src.get("document_id") or hit.get("_id"),
                    "source_id": src.get("source_id"),
                    "title": src.get("title"),
                    "content": src.get("content", ""),
                    "source_type": src.get("source_type"),
                    "source_url": src.get("source_url"),
                    "content_type": src.get("content_type"),
                    "metadata": src.get("metadata", {}),
                    "score": hit.get("_score"),
                    "highlights": hit.get("highlight", {}),
                    "created_at": src.get("created_at"),
                    "updated_at": src.get("updated_at"),
                }
            )

        return {
            "total": total,
            "page": page,
            "page_size": page_size,
            "results": formatted_hits,
        }
