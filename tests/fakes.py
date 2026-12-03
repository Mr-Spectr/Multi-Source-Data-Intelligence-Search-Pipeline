"""Deterministic in-memory protocol fakes for OpenSearch and RabbitMQ testing."""

import json
import re
from typing import Any

from opensearchpy.serializer import JSONSerializer


class _FakeTransport:
    def __init__(self) -> None:
        self.serializer = JSONSerializer()


class _FakeIndicesNamespace:
    def __init__(self, parent: "InMemoryOpenSearchClient") -> None:
        self._parent = parent

    def exists(self, index: str) -> bool:
        return index in self._parent._indexes

    def create(self, index: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        self._parent._indexes.setdefault(index, {"mappings": body or {}, "docs": {}})
        return {"acknowledged": True, "index": index}

    def delete(self, index: str) -> dict[str, Any]:
        self._parent._indexes.pop(index, None)
        return {"acknowledged": True}


class InMemoryOpenSearchClient:
    """In-memory OpenSearch fake compatible with opensearchpy.helpers.bulk and SearchService."""

    def __init__(self) -> None:
        self._indexes: dict[str, dict[str, Any]] = {}
        self.indices = _FakeIndicesNamespace(self)
        self.transport = _FakeTransport()
        self.fail_ids: set[str] = set()
        self.healthy: bool = True

    def ping(self) -> bool:
        return self.healthy

    def index(
        self,
        *,
        index: str,
        id: str,
        body: dict[str, Any],
        refresh: bool = False,
    ) -> dict[str, Any]:
        if id in self.fail_ids:
            raise RuntimeError(f"Simulated OpenSearch index failure for {id}")
        if index not in self._indexes:
            self.indices.create(index)
        self._indexes[index]["docs"][str(id)] = dict(body)
        return {"_index": index, "_id": str(id), "result": "created"}

    def delete(
        self,
        *,
        index: str,
        id: str,
        ignore: list[int] | None = None,
        refresh: bool = False,
    ) -> dict[str, Any]:
        docs = self._indexes.get(index, {}).get("docs", {})
        existed = str(id) in docs
        docs.pop(str(id), None)
        return {"_index": index, "_id": str(id), "result": "deleted" if existed else "not_found"}

    def bulk(self, *, body: str, refresh: bool = False, **kwargs: Any) -> dict[str, Any]:
        lines = [line for line in body.splitlines() if line.strip()]
        items: list[dict[str, Any]] = []
        has_errors = False

        idx = 0
        while idx + 1 < len(lines):
            action_meta = json.loads(lines[idx])
            doc_body = json.loads(lines[idx + 1])
            idx += 2

            op_name = next(iter(action_meta.keys()))
            op_info = action_meta[op_name]
            target_index = op_info["_index"]
            doc_id = str(op_info["_id"])

            if doc_id in self.fail_ids:
                has_errors = True
                items.append(
                    {
                        op_name: {
                            "_index": target_index,
                            "_id": doc_id,
                            "status": 500,
                            "error": {"type": "simulated_error", "reason": "Injected bulk failure"},
                        }
                    }
                )
            else:
                if target_index not in self._indexes:
                    self.indices.create(target_index)
                self._indexes[target_index]["docs"][doc_id] = doc_body
                items.append(
                    {
                        op_name: {
                            "_index": target_index,
                            "_id": doc_id,
                            "status": 201,
                            "result": "created",
                        }
                    }
                )

        return {"errors": has_errors, "items": items}

    def search(self, *, index: str, body: dict[str, Any]) -> dict[str, Any]:
        docs = self._indexes.get(index, {}).get("docs", {})
        query_block = body.get("query", {}).get("bool", {})
        must_list = query_block.get("must", [])
        filter_list = query_block.get("filter", [])

        query_terms: list[str] = []
        for clause in must_list:
            if "multi_match" in clause:
                q_str = str(clause["multi_match"].get("query", "")).lower()
                query_terms = [tok for tok in re.findall(r"\w+", q_str) if tok]

        matched: list[tuple[float, str, dict[str, Any]]] = []
        for doc_id, src in docs.items():
            # Apply exact term filters
            passes_filter = True
            for flt in filter_list:
                if "term" in flt:
                    for field_name, expected in flt["term"].items():
                        if str(src.get(field_name)) != str(expected):
                            passes_filter = False
                            break
                if not passes_filter:
                    break
            if not passes_filter:
                continue

            if query_terms:
                title_lower = str(src.get("title") or "").lower()
                content_lower = str(src.get("content") or "").lower()
                score = 0.0
                for term in query_terms:
                    if term in title_lower:
                        score += 2.0
                    if term in content_lower:
                        score += 1.0
                if score <= 0.0:
                    continue
            else:
                score = 1.0

            matched.append((score, doc_id, src))

        # Apply sorting
        sort_spec = body.get("sort", [])
        if sort_spec and isinstance(sort_spec[0], dict):
            sort_field, sort_cfg = next(iter(sort_spec[0].items()))
            reverse = sort_cfg.get("order", "asc") == "desc"
            key_name = sort_field.split(".")[0]
            matched.sort(key=lambda item: str(item[2].get(key_name) or ""), reverse=reverse)
        else:
            matched.sort(key=lambda item: item[0], reverse=True)

        total = len(matched)
        from_offset = int(body.get("from", 0))
        size = int(body.get("size", 20))
        page_slice = matched[from_offset : from_offset + size]

        hits_out: list[dict[str, Any]] = []
        for score, doc_id, src in page_slice:
            highlights: dict[str, list[str]] = {}
            if query_terms and "highlight" in body:
                for field in ("title", "content"):
                    val = str(src.get(field) or "")
                    if val and any(t in val.lower() for t in query_terms):
                        highlighted = val
                        for term in query_terms:
                            highlighted = re.sub(
                                rf"(?i)\b({re.escape(term)})\b",
                                r"<mark>\1</mark>",
                                highlighted,
                            )
                        highlights[field] = [highlighted[:180]]

            hit_entry: dict[str, Any] = {
                "_index": index,
                "_id": doc_id,
                "_score": score,
                "_source": src,
            }
            if highlights:
                hit_entry["highlight"] = highlights
            hits_out.append(hit_entry)

        return {
            "hits": {
                "total": {"value": total, "relation": "eq"},
                "hits": hits_out,
            }
        }


class _FakeMethod:
    def __init__(self, delivery_tag: int) -> None:
        self.delivery_tag = delivery_tag


class InMemoryRabbitMQBroker:
    """In-memory AMQP broker fake supporting durable queues, exchanges, ack/nack, and DLX."""

    def __init__(self) -> None:
        self.exchanges: dict[str, dict[str, Any]] = {}
        self.queues: dict[str, dict[str, Any]] = {}
        self.bindings: list[tuple[str, str, str]] = []  # (exchange, routing_key, queue)
        self.messages: dict[str, list[tuple[bytes, Any]]] = {}
        self.unacked: dict[int, tuple[str, bytes, Any]] = {}
        self.acked_tags: list[int] = []
        self.nacked_tags: list[int] = []
        self._next_tag: int = 1
        self.fail_publish: bool = False

    def connection_factory(self):
        return _FakeRabbitConnection(self)


class _FakeRabbitChannel:
    def __init__(self, broker: InMemoryRabbitMQBroker) -> None:
        self.broker = broker
        self._consumer_queue: str | None = None
        self._consumer_cb: Any = None

    def exchange_declare(self, *, exchange: str, exchange_type: str = "direct", durable: bool = True) -> None:
        self.broker.exchanges[exchange] = {"type": exchange_type, "durable": durable}

    def queue_declare(self, *, queue: str, durable: bool = True, arguments: dict | None = None) -> None:
        self.broker.queues[queue] = {"durable": durable, "arguments": arguments or {}}
        self.broker.messages.setdefault(queue, [])

    def queue_bind(self, *, queue: str, exchange: str, routing_key: str) -> None:
        binding = (exchange, routing_key, queue)
        if binding not in self.broker.bindings:
            self.broker.bindings.append(binding)

    def confirm_delivery(self) -> None:
        return None

    def basic_qos(self, prefetch_count: int = 1) -> None:
        return None

    def basic_publish(
        self,
        *,
        exchange: str,
        routing_key: str,
        body: bytes,
        properties: Any = None,
        mandatory: bool = False,
    ) -> None:
        if self.broker.fail_publish:
            raise ConnectionError("Simulated RabbitMQ publish failure")
        for ex, rk, q in self.broker.bindings:
            if ex == exchange and rk == routing_key:
                self.broker.messages.setdefault(q, []).append((body, properties))
                return
        if routing_key in self.broker.messages:
            self.broker.messages[routing_key].append((body, properties))

    def basic_ack(self, *, delivery_tag: int) -> None:
        self.broker.unacked.pop(delivery_tag, None)
        self.broker.acked_tags.append(delivery_tag)

    def basic_nack(self, *, delivery_tag: int, requeue: bool = False) -> None:
        item = self.broker.unacked.pop(delivery_tag, None)
        self.broker.nacked_tags.append(delivery_tag)
        if item is None:
            return
        queue_name, body, props = item
        if requeue:
            self.broker.messages[queue_name].append((body, props))
            return
        q_args = self.broker.queues.get(queue_name, {}).get("arguments", {})
        dlx = q_args.get("x-dead-letter-exchange")
        dlq_rk = q_args.get("x-dead-letter-routing-key", queue_name)
        if dlx:
            self.basic_publish(exchange=dlx, routing_key=dlq_rk, body=body, properties=props)

    def basic_consume(self, *, queue: str, on_message_callback: Any, auto_ack: bool = False) -> None:
        self._consumer_queue = queue
        self._consumer_cb = on_message_callback

    def start_consuming(self) -> None:
        if not self._consumer_queue or not self._consumer_cb:
            return
        queue_list = self.broker.messages.setdefault(self._consumer_queue, [])
        while queue_list:
            body, props = queue_list.pop(0)
            tag = self.broker._next_tag
            self.broker._next_tag += 1
            self.broker.unacked[tag] = (self._consumer_queue, body, props)
            self._consumer_cb(self, _FakeMethod(tag), props, body)


class _FakeRabbitConnection:
    def __init__(self, broker: InMemoryRabbitMQBroker) -> None:
        self.broker = broker
        self.is_open = True

    def channel(self) -> _FakeRabbitChannel:
        return _FakeRabbitChannel(self.broker)

    def close(self) -> None:
        self.is_open = False
