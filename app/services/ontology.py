"""本体运行时：Turtle/RDF 解析、缓存、检索、概念详情与图谱数据。

设计要点
- 每个 `.ttl` 挂载为一个独立本体，按需懒加载并在进程内缓存；
- 本体图与「映射物化」得到的数据图合并为查询图，供 SPARQL、上下文与推理共享；
- 对外只暴露结构化字典，页面与 Agent 工具复用同一套能力。
"""

from __future__ import annotations

import hashlib
import re
import shutil
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import DCTERMS, OWL, RDF, RDFS, SKOS, XSD

from .. import db
from ..config import settings

# 常见第三方命名空间，解析时一并绑定，便于 SPARQL 与控制台展示。
COMMON_PREFIXES = {
    "rdf": RDF,
    "rdfs": RDFS,
    "owl": OWL,
    "xsd": XSD,
    "skos": SKOS,
    "dcterms": DCTERMS,
}

FORMAT_BY_SUFFIX = {
    ".ttl": "turtle",
    ".turtle": "turtle",
    ".owl": "xml",
    ".rdf": "xml",
    ".xml": "xml",
    ".nt": "nt",
    ".n3": "n3",
    ".jsonld": "json-ld",
    ".json": "json-ld",
}


def detect_format(path: Path) -> str:
    return FORMAT_BY_SUFFIX.get(path.suffix.lower(), "turtle")


def local_name(value: Any) -> str:
    text = str(value)
    if "#" in text:
        text = text.rsplit("#", 1)[-1]
    else:
        text = text.rstrip("/").rsplit("/", 1)[-1]
    return text or str(value)


def namespace_of(value: Any) -> str:
    text = str(value)
    if "#" in text:
        return text.rsplit("#", 1)[0] + "#"
    if "/" in text:
        return text.rsplit("/", 1)[0] + "/"
    return ""


def file_signature(path: Path) -> str:
    try:
        stat = path.stat()
        return f"{stat.st_mtime_ns}:{stat.st_size}"
    except OSError:
        return "missing"


def load_graph(path: Path, fmt: str | None = None) -> Graph:
    graph = Graph()
    for prefix, ns in COMMON_PREFIXES.items():
        graph.bind(prefix, ns)
    actual = fmt or detect_format(path)
    graph.parse(str(path), format=actual)
    return graph


def parse_graph_text(content: str, fmt: str = "turtle") -> Graph:
    """解析字符串形式的本体内容，供版本创建/编辑校验使用。"""

    graph = Graph()
    for prefix, ns in COMMON_PREFIXES.items():
        graph.bind(prefix, ns)
    graph.parse(data=content, format=fmt or "turtle")
    return graph


def ontology_meta(graph: Graph) -> dict[str, str]:
    """提取本体声明中的 IRI、标签、说明与 TTL 版本号。"""

    ontology_uri = graph.value(predicate=RDF.type, object=OWL.Ontology)
    label = ""
    version_info = ""
    description = ""
    if ontology_uri is not None:
        label = str(graph.value(ontology_uri, RDFS.label) or graph.value(ontology_uri, SKOS.prefLabel) or "")
        version_info = str(graph.value(ontology_uri, OWL.versionInfo) or "")
        description = str(
            graph.value(ontology_uri, DCTERMS.description)
            or graph.value(ontology_uri, RDFS.comment)
            or ""
        )
    return {
        "ontology_iri": str(ontology_uri or ""),
        "ontology_label": label,
        "version_info": version_info,
        "description": description,
    }


def graph_stats(graph: Graph) -> dict[str, Any]:
    classes = {
        subject
        for subject in graph.subjects(RDF.type, OWL.Class)
        if isinstance(subject, URIRef)
    }
    classes |= {
        subject
        for subject in graph.subjects(RDF.type, RDFS.Class)
        if isinstance(subject, URIRef)
    }
    object_props = set(graph.subjects(RDF.type, OWL.ObjectProperty))
    datatype_props = set(graph.subjects(RDF.type, OWL.DatatypeProperty))
    individuals = {
        subject
        for subject, obj in graph.subject_objects(RDF.type)
        if isinstance(subject, URIRef)
        and obj not in {OWL.Class, RDFS.Class, OWL.ObjectProperty, OWL.DatatypeProperty,
                        OWL.Ontology, OWL.NamedIndividual, RDF.Property, OWL.AnnotationProperty}
        and not str(obj).startswith(str(OWL))
    }
    ontology_uri = graph.value(predicate=RDF.type, object=OWL.Ontology)
    if ontology_uri:
        namespace = str(ontology_uri)
    elif classes:
        namespace = namespace_of(sorted(classes, key=lambda item: str(item))[0])
    else:
        namespace = "urn:phantom:ontology"
    return {
        "triple_count": len(graph),
        "class_count": len(classes),
        "object_property_count": len(object_props),
        "datatype_property_count": len(datatype_props),
        "individual_count": len(individuals),
        "namespace": namespace,
    }


def label_of(graph: Graph, uri: Any, fallback: str | None = None) -> str:
    for predicate in (RDFS.label, SKOS.prefLabel, DCTERMS.title, SKOS.altLabel):
        for value in graph.objects(uri, predicate):
            text = str(value)
            if text.strip():
                return text.strip()
    return fallback or local_name(uri)


def all_labels(graph: Graph, uri: Any) -> list[str]:
    labels: list[str] = []
    for predicate in (RDFS.label, SKOS.prefLabel, SKOS.altLabel, DCTERMS.title,
                      DCTERMS.alternative):
        for value in graph.objects(uri, predicate):
            text = str(value).strip()
            if text and text not in labels:
                labels.append(text)
    return labels


def comment_of(graph: Graph, uri: Any) -> str:
    for predicate in (RDFS.comment, SKOS.definition, DCTERMS.description):
        value = graph.value(uri, predicate)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def kind_of(graph: Graph, uri: Any) -> str:
    if (uri, RDF.type, OWL.Class) in graph or (uri, RDF.type, RDFS.Class) in graph:
        return "class"
    if (uri, RDF.type, OWL.ObjectProperty) in graph:
        return "object_property"
    if (uri, RDF.type, OWL.DatatypeProperty) in graph:
        return "datatype_property"
    if (uri, RDF.type, OWL.AnnotationProperty) in graph:
        return "annotation_property"
    if (uri, RDF.type, OWL.Ontology) in graph:
        return "ontology"
    return "individual"


def _tokens(text: str) -> set[str]:
    lowered = text.lower().strip()
    if not lowered:
        return set()
    tokens = {token for token in re.split(r"[\s,，。;；:：/\\|()\[\]{}<>\"'`]+", lowered) if token}
    # 中文补充二元组，提升「变压器过载」这类连写查询的命中率。
    for run in re.findall(r"[\u4e00-\u9fff]{2,}", lowered):
        for index in range(len(run) - 1):
            tokens.add(run[index:index + 2])
    return tokens


def _score(query: str, query_tokens: set[str], labels: list[str], iri: str,
           comment: str = "") -> float:
    lowered = query.lower().strip()
    score = 0.0
    for label in labels:
        current = label.lower()
        if current == lowered:
            score = max(score, 120.0)
        elif lowered and (lowered in current or current in lowered):
            score = max(score, 70.0)
        else:
            overlap = query_tokens & _tokens(current)
            if overlap:
                score = max(score, 22.0 * len(overlap))
    name = local_name(iri).lower()
    if lowered and lowered in name:
        score = max(score, 48.0)
    if query_tokens & _tokens(name):
        score = max(score, 18.0 * len(query_tokens & _tokens(name)))
    if comment and lowered and lowered in comment.lower():
        score = max(score, 9.0)
    return score


def search_concepts(
    graph: Graph,
    query: str,
    limit: int = 20,
    kinds: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    """按标签/本地名/注释检索概念，返回可直接给 Agent 的结构化结果。"""

    wanted = set(kinds or [])
    tokens = _tokens(query)
    if not tokens and not query.strip():
        return []
    candidates: dict[Any, str] = {}
    for subject in set(graph.subjects()):
        if isinstance(subject, URIRef):
            candidates[subject] = kind_of(graph, subject)
    for subject in set(graph.objects(None, RDFS.subClassOf)):
        if isinstance(subject, URIRef):
            candidates.setdefault(subject, "class")
    for subject, _, range_value in graph.triples((None, RDFS.range, None)):
        if isinstance(range_value, URIRef):
            candidates.setdefault(range_value, "class")

    results = []
    for subject, kind in candidates.items():
        if kind == "ontology":
            continue
        if wanted and kind not in wanted:
            continue
        labels = all_labels(graph, subject)
        comment = comment_of(graph, subject)
        score = _score(query, tokens, labels, str(subject), comment)
        if score <= 0:
            continue
        results.append(
            {
                "iri": str(subject),
                "label": labels[0] if labels else local_name(subject),
                "labels": labels,
                "comment": comment[:300],
                "kind": kind,
                "score": round(score, 1),
                "local_name": local_name(subject),
            }
        )
    results.sort(key=lambda item: (-item["score"], item["label"]))
    return results[:limit]


def list_entities(
    graph: Graph,
    kind: str = "classes",
    query: str = "",
    limit: int = 500,
) -> list[dict[str, Any]]:
    """按实体类型列出本体中的类、对象属性、数据属性或个体。"""

    wanted = (kind or "classes").strip().lower()
    if wanted in {"class", "classes"}:
        subjects = {
            subject
            for subject in graph.subjects(RDF.type, OWL.Class)
            if isinstance(subject, URIRef)
        } | {
            subject
            for subject in graph.subjects(RDF.type, RDFS.Class)
            if isinstance(subject, URIRef)
        }
    elif wanted in {"object_property", "object_properties"}:
        subjects = {
            item for item in graph.subjects(RDF.type, OWL.ObjectProperty) if isinstance(item, URIRef)
        }
    elif wanted in {"datatype_property", "datatype_properties"}:
        subjects = {
            item for item in graph.subjects(RDF.type, OWL.DatatypeProperty) if isinstance(item, URIRef)
        }
    elif wanted in {"individual", "individuals"}:
        subjects = {
            subject
            for subject, _ in graph.subject_objects(RDF.type)
            if isinstance(subject, URIRef) and kind_of(graph, subject) == "individual"
        }
    else:
        subjects = set()

    lowered = (query or "").lower().strip()
    tokens = _tokens(query)
    items: list[tuple[float, dict[str, Any]]] = []
    for subject in subjects:
        labels = all_labels(graph, subject)
        local = local_name(subject)
        comment = comment_of(graph, subject)
        score = 0.0
        if lowered:
            haystack = " ".join([*labels, local, str(subject), comment]).lower()
            if lowered not in haystack and not (tokens & _tokens(haystack)):
                continue
            score = _score(query, tokens, labels, str(subject), comment)
        items.append(
            (
                score,
                {
                    "iri": str(subject),
                    "label": labels[0] if labels else local,
                    "labels": labels,
                    "local_name": local,
                    "kind": kind_of(graph, subject),
                    "comment": comment[:300],
                },
            )
        )
    if lowered:
        items.sort(key=lambda pair: (-pair[0], pair[1]["label"], pair[1]["local_name"]))
    else:
        items.sort(key=lambda pair: (pair[1]["label"], pair[1]["local_name"]))
    return [item for _, item in items][: max(1, min(limit, 2000))]


def relation_assertions(
    graph: Graph,
    query: str = "",
    limit: int = 2000,
) -> dict[str, Any]:
    """列出本体中显式的对象属性断言（概念级关系或个体事实关系）。"""

    object_props = {
        item for item in graph.subjects(RDF.type, OWL.ObjectProperty) if isinstance(item, URIRef)
    }
    lowered = (query or "").lower().strip()
    tokens = _tokens(query)
    items: list[tuple[float, dict[str, Any]]] = []
    for predicate in object_props:
        predicate_label = label_of(graph, predicate)
        for subject, obj in graph.subject_objects(predicate):
            if not isinstance(subject, URIRef) or not isinstance(obj, URIRef):
                continue
            source_label = label_of(graph, subject)
            target_label = label_of(graph, obj)
            haystack = " ".join(
                [
                    source_label,
                    local_name(subject),
                    str(subject),
                    predicate_label,
                    local_name(predicate),
                    str(predicate),
                    target_label,
                    local_name(obj),
                    str(obj),
                ]
            ).lower()
            if lowered and lowered not in haystack and not (tokens & _tokens(haystack)):
                continue
            score = 0.0
            if lowered:
                source_lower = source_label.lower()
                predicate_lower = predicate_label.lower()
                target_lower = target_label.lower()
                if lowered == predicate_lower:
                    score = 120.0
                elif lowered == source_lower or lowered == target_lower:
                    score = 100.0
                elif lowered in source_lower or lowered in predicate_lower or lowered in target_lower:
                    score = 60.0
                overlap = tokens & _tokens(haystack)
                score += 6.0 * len(overlap)
            items.append(
                (
                    score,
                    {
                        "source": {
                            "iri": str(subject),
                            "label": source_label,
                            "local_name": local_name(subject),
                        },
                        "predicate": {
                            "iri": str(predicate),
                            "label": predicate_label,
                            "local_name": local_name(predicate),
                        },
                        "target": {
                            "iri": str(obj),
                            "label": target_label,
                            "local_name": local_name(obj),
                        },
                        "label": f"{source_label} {predicate_label} {target_label}",
                    },
                )
            )
    if lowered:
        items.sort(
            key=lambda pair: (
                -pair[0],
                pair[1]["source"]["label"],
                pair[1]["predicate"]["label"],
                pair[1]["target"]["label"],
            )
        )
    else:
        items.sort(
            key=lambda pair: (
                pair[1]["source"]["label"],
                pair[1]["predicate"]["label"],
                pair[1]["target"]["label"],
            )
        )
    return {
        "items": [item for _, item in items][: max(1, min(limit, 5000))],
        "total": len(items),
        "query": query,
    }


def describe_concept(graph: Graph, iri: str, include_instances: bool = True) -> dict[str, Any]:
    uri = URIRef(iri)
    kind = kind_of(graph, uri)
    parents = sorted(
        str(value) for value in graph.objects(uri, RDFS.subClassOf) if isinstance(value, URIRef)
    )
    children = sorted(
        str(value) for value in graph.subjects(RDFS.subClassOf, uri) if isinstance(value, URIRef)
    )
    metadata_types = {
        OWL.Class,
        RDFS.Class,
        OWL.ObjectProperty,
        OWL.DatatypeProperty,
        OWL.AnnotationProperty,
        OWL.NamedIndividual,
        OWL.Ontology,
        OWL.Restriction,
    }
    types = sorted(
        {
            str(value)
            for value in graph.objects(uri, RDF.type)
            if isinstance(value, URIRef) and value not in metadata_types
        }
    )
    result: dict[str, Any] = {
        "iri": iri,
        "label": label_of(graph, uri),
        "labels": all_labels(graph, uri),
        "comment": comment_of(graph, uri),
        "kind": kind,
        "local_name": local_name(uri),
        "namespace": namespace_of(uri),
        "parents": [{"iri": p, "label": label_of(graph, URIRef(p))} for p in parents],
        "children": [{"iri": p, "label": label_of(graph, URIRef(p))} for p in children[:40]],
        "types": [{"iri": value, "label": label_of(graph, URIRef(value))} for value in types],
        "equivalent": [str(value) for value in graph.objects(uri, OWL.equivalentClass)],
        "deprecated": any(graph.objects(uri, OWL.deprecated)),
        "triple_count": len(list(graph.triples((uri, None, None)))),
    }
    # 对象属性：以该概念为 domain / range
    object_props = []
    for predicate in graph.subjects(RDF.type, OWL.ObjectProperty):
        domains = [str(value) for value in graph.objects(predicate, RDFS.domain)]
        ranges = [str(value) for value in graph.objects(predicate, RDFS.range)]
        if iri in domains or iri in ranges:
            object_props.append(
                {
                    "iri": str(predicate),
                    "label": label_of(graph, predicate),
                    "domains": domains,
                    "ranges": ranges,
                    "inverse": str(graph.value(predicate, OWL.inverseOf) or ""),
                }
            )
    datatype_props = []
    for predicate in graph.subjects(RDF.type, OWL.DatatypeProperty):
        domains = [str(value) for value in graph.objects(predicate, RDFS.domain)]
        ranges = [str(value) for value in graph.objects(predicate, RDFS.range)]
        if iri in domains:
            datatype_props.append(
                {
                    "iri": str(predicate),
                    "label": label_of(graph, predicate),
                    "range": ranges[0] if ranges else "",
                }
            )
    result["object_properties"] = object_props
    result["datatype_properties"] = datatype_props
    if kind == "object_property":
        result["domain"] = [
            {"iri": str(value), "label": label_of(graph, value)}
            for value in graph.objects(uri, RDFS.domain)
            if isinstance(value, URIRef)
        ]
        result["range"] = [
            {"iri": str(value), "label": label_of(graph, value)}
            for value in graph.objects(uri, RDFS.range)
            if isinstance(value, URIRef)
        ]
        inverse = graph.value(uri, OWL.inverseOf)
        result["inverse"] = str(inverse) if inverse is not None else ""
        result["inverse_label"] = label_of(graph, inverse) if inverse is not None else ""
        result["super_properties"] = [
            {"iri": str(value), "label": label_of(graph, value)}
            for value in graph.objects(uri, RDFS.subPropertyOf)
            if isinstance(value, URIRef)
        ]
    elif kind == "datatype_property":
        result["domain"] = [
            {"iri": str(value), "label": label_of(graph, value)}
            for value in graph.objects(uri, RDFS.domain)
            if isinstance(value, URIRef)
        ]
        result["range"] = [
            {
                "iri": str(value),
                "label": label_of(graph, value, local_name(value)) if isinstance(value, URIRef) else str(value),
            }
            for value in graph.objects(uri, RDFS.range)
        ]

    if kind in {"class", "individual"}:
        data_properties = {
            item for item in graph.subjects(RDF.type, OWL.DatatypeProperty) if isinstance(item, URIRef)
        }
        object_properties_set = {
            item for item in graph.subjects(RDF.type, OWL.ObjectProperty) if isinstance(item, URIRef)
        }
        attributes = []
        for predicate in data_properties:
            for value in graph.objects(uri, predicate):
                if isinstance(value, Literal):
                    attributes.append(
                        {
                            "predicate": str(predicate),
                            "label": label_of(graph, predicate),
                            "value": str(value),
                        }
                    )
        result["attributes"] = attributes[:80]
        facts = []
        for predicate in object_properties_set:
            for value in graph.objects(uri, predicate):
                if isinstance(value, URIRef):
                    facts.append(
                        {
                            "predicate": str(predicate),
                            "label": label_of(graph, predicate),
                            "direction": "out",
                            "other": {"iri": str(value), "label": label_of(graph, value)},
                        }
                    )
            for subject in graph.subjects(predicate, uri):
                if isinstance(subject, URIRef):
                    facts.append(
                        {
                            "predicate": str(predicate),
                            "label": label_of(graph, predicate),
                            "direction": "in",
                            "other": {"iri": str(subject), "label": label_of(graph, subject)},
                        }
                    )
        result["fact_relations"] = facts[:80]
        result["fact_relation_count"] = len(facts)
    if include_instances:
        instances = []
        if kind == "class":
            for subject in graph.subjects(RDF.type, uri):
                if isinstance(subject, URIRef):
                    instances.append({"iri": str(subject), "label": label_of(graph, subject)})
                if len(instances) >= 60:
                    break
        result["instances"] = instances
        result["instance_count"] = len(instances)
    return result


# ---------------------------------------------------------------------------
# 运行时缓存
# ---------------------------------------------------------------------------


@dataclass
class OntologyRuntime:
    ontology_id: str
    graph: Graph
    data_graph: Graph
    data_signature: str = ""
    signature: str = ""
    loaded_at: str = ""
    warnings: list[str] = field(default_factory=list)

    @property
    def combined(self) -> Graph:
        merged = Graph()
        for prefix, ns in COMMON_PREFIXES.items():
            merged.bind(prefix, ns)
        for triple in self.graph:
            merged.add(triple)
        for triple in self.data_graph:
            merged.add(triple)
        return merged

    def stats(self) -> dict[str, Any]:
        return graph_stats(self.combined)


class OntologyRegistry:
    def __init__(self) -> None:
        self._cache: dict[str, OntologyRuntime] = {}
        self._lock = threading.RLock()

    def invalidate(self, ontology_id: str | None = None) -> None:
        with self._lock:
            if ontology_id:
                self._cache.pop(ontology_id, None)
            else:
                self._cache.clear()

    def load(self, ontology_id: str, force: bool = False) -> OntologyRuntime:
        row = db.get_ontology(ontology_id)
        if not row:
            raise KeyError(f"本体不存在：{ontology_id}")
        path = Path(row["file_path"])
        if not path.exists():
            raise FileNotFoundError(f"本体文件缺失：{path}")
        signature = file_signature(path)
        data_signature = _mapping_signature(ontology_id)
        with self._lock:
            cached = self._cache.get(ontology_id)
            if (
                cached
                and not force
                and cached.signature == signature
                and cached.data_signature == data_signature
            ):
                return cached
        graph = load_graph(path, row.get("format") or None)
        data_graph = _load_data_graph(ontology_id)
        runtime = OntologyRuntime(
            ontology_id=ontology_id,
            graph=graph,
            data_graph=data_graph,
            data_signature=data_signature,
            signature=signature,
            loaded_at=db.now_iso(),
        )
        if len(graph) == 0:
            runtime.warnings.append("本体图为空，请检查文件内容。")
        with self._lock:
            self._cache[ontology_id] = runtime
        return runtime

    def combined(self, ontology_ids: Iterable[str], include_data: bool = True) -> Graph:
        merged = Graph()
        for prefix, ns in COMMON_PREFIXES.items():
            merged.bind(prefix, ns)
        for ontology_id in ontology_ids:
            runtime = self.load(ontology_id)
            source = runtime.combined if include_data else runtime.graph
            for triple in source:
                merged.add(triple)
        return merged


registry = OntologyRegistry()


def _mapping_signature(ontology_id: str) -> str:
    mappings = db.list_mappings(ontology_id)
    payload = "|".join(
        f"{item['id']}:{item['updated_at']}:{item['enabled']}" for item in mappings
    )
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16]


def _load_data_graph(ontology_id: str) -> Graph:
    # 延迟导入，避免 ontology <-> mapping 的循环依赖。
    try:
        from .mapping import build_data_graph

        return build_data_graph(ontology_id, include_disabled=False)
    except Exception as exc:  # pragma: no cover - 数据映射失败不应阻断本体浏览
        graph = Graph()
        graph.add(
            (
                URIRef("urn:phantom:warning:mapping"),
                RDFS.comment,
                Literal(f"数据图物化失败：{exc}"),
            )
        )
        return graph


# ---------------------------------------------------------------------------
# 图谱数据（供前端力导向网络使用）
# ---------------------------------------------------------------------------


def _edge_id(source: str, target: str, label: str) -> str:
    return hashlib.sha1(f"{source}|{target}|{label}".encode("utf-8")).hexdigest()[:16]


def build_graph_payload(
    runtime: OntologyRuntime,
    limit: int = 260,
    focus: str | None = None,
    include_data: bool = True,
    include_individuals: bool = True,
) -> dict[str, Any]:
    graph = runtime.combined if include_data else runtime.graph
    limit = max(20, min(limit, 600))

    class_uris = {
        subject
        for subject in graph.subjects(RDF.type, OWL.Class)
        if isinstance(subject, URIRef)
    }
    class_uris |= {
        subject
        for subject in graph.subjects(RDF.type, RDFS.Class)
        if isinstance(subject, URIRef)
    }
    # 兜底：只声明了 subClassOf 的类也纳入
    for child, parent in graph.subject_objects(RDFS.subClassOf):
        if isinstance(child, URIRef):
            class_uris.add(child)
        if isinstance(parent, URIRef):
            class_uris.add(parent)

    instance_map: dict[Any, set[Any]] = {}
    for subject, _, cls in graph.triples((None, RDF.type, None)):
        if isinstance(subject, URIRef) and cls in class_uris:
            instance_map.setdefault(cls, set()).add(subject)

    # 邻接关系：subClassOf + 对象属性 domain→range + 实例 rdf:type
    adjacency: dict[Any, set[Any]] = {}
    for child, parent in graph.subject_objects(RDFS.subClassOf):
        adjacency.setdefault(child, set()).add(parent)
        adjacency.setdefault(parent, set()).add(child)
    object_props = set(graph.subjects(RDF.type, OWL.ObjectProperty))
    # 本体自身声明的概念级对象关系断言（例如“科技金融中心 承担任务 关键人员异动风险监测”）。
    # 这些断言可连接两个类 IRI，也可连接个体；前者用于展示关系表/概念网络，后者用于事实数据。
    ontology_assertions: list[tuple[Any, Any, Any]] = []
    for prop in object_props:
        for subject, obj in graph.subject_objects(prop):
            if not isinstance(subject, URIRef) or not isinstance(obj, URIRef):
                continue
            ontology_assertions.append((subject, prop, obj))
            if subject in class_uris and obj in class_uris:
                adjacency.setdefault(subject, set()).add(obj)
                adjacency.setdefault(obj, set()).add(subject)
    for prop in object_props:
        domains = list(graph.objects(prop, RDFS.domain))
        ranges = list(graph.objects(prop, RDFS.range))
        for domain in domains:
            for range_value in ranges:
                adjacency.setdefault(domain, set()).add(range_value)
                adjacency.setdefault(range_value, set()).add(domain)

    selected: list[Any] = []
    if focus and URIRef(focus) in class_uris:
        seen = {URIRef(focus)}
        frontier = [URIRef(focus)]
        for _ in range(2):
            next_frontier = []
            for node in frontier:
                for neighbor in adjacency.get(node, set()):
                    if neighbor in class_uris and neighbor not in seen:
                        seen.add(neighbor)
                        next_frontier.append(neighbor)
            frontier = next_frontier
            if len(seen) > limit:
                break
        selected = list(seen)
    if not selected:
        ranked = sorted(
            class_uris,
            key=lambda item: (
                len(instance_map.get(item, set())),
                len(adjacency.get(item, set())),
            ),
            reverse=True,
        )
        selected = ranked[:limit]
    else:
        selected = selected[:limit]
    selected_set = set(selected)

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    seen_edges: set[tuple[str, str, str]] = set()

    def add_edge(source: Any, target: Any, label: str, kind: str) -> bool:
        if not isinstance(source, URIRef) or not isinstance(target, URIRef):
            return False
        key = (str(source), str(target), label)
        if key in seen_edges:
            return False
        seen_edges.add(key)
        edges.append(
            {
                "id": _edge_id(str(source), str(target), label),
                "source": str(source),
                "target": str(target),
                "label": label,
                "kind": kind,
            }
        )
        return True

    # 类节点
    for uri in selected:
        instances = instance_map.get(uri, set())
        nodes.append(
            {
                "id": str(uri),
                "label": label_of(graph, uri),
                "kind": "class",
                "local_name": local_name(uri),
                "comment": comment_of(graph, uri)[:220],
                "instance_count": len(instances),
                "degree": len(adjacency.get(uri, set())),
                "group": namespace_of(uri),
            }
        )
    # 子类边
    for child, parent in graph.subject_objects(RDFS.subClassOf):
        if child in selected_set and parent in selected_set:
            add_edge(child, parent, "subClassOf", "subclass")
    # 对象属性 schema 边
    for prop in object_props:
        domains = list(graph.objects(prop, RDFS.domain))
        ranges = list(graph.objects(prop, RDFS.range))
        for domain in domains:
            for range_value in ranges:
                if domain in selected_set and range_value in selected_set:
                    add_edge(domain, range_value, label_of(graph, prop), "object")
    # 实例节点（限制数量，避免图谱过载）
    if include_individuals:
        budget = max(10, min(limit // 4, 48))
        count = 0
        seen_individuals = {node["id"] for node in nodes}
        for cls in selected:
            if count >= budget:
                break
            for instance in sorted(instance_map.get(cls, set()), key=str):
                if not isinstance(instance, URIRef):
                    continue
                if str(instance) in seen_individuals:
                    continue
                seen_individuals.add(str(instance))
                nodes.append(
                    {
                        "id": str(instance),
                        "label": label_of(graph, instance, local_name(instance)),
                        "kind": "individual",
                        "local_name": local_name(instance),
                        "comment": "",
                        "instance_count": 0,
                        "degree": 0,
                        "group": namespace_of(instance),
                    }
                )
                add_edge(instance, cls, "type", "instance")
                count += 1
                if count >= budget:
                    break

    node_ids = {node["id"] for node in nodes}
    # 关系表中的概念关系断言（不依赖映射数据，关闭“含映射数据”也应显示）
    shown_relations = 0
    for subject, predicate, obj in ontology_assertions:
        if str(subject) in node_ids and str(obj) in node_ids:
            if add_edge(subject, obj, label_of(graph, predicate), "relation"):
                shown_relations += 1
    # 数据图中的对象属性关系
    if include_individuals:
        for subject, predicate, obj in runtime.data_graph:
            if str(subject) in node_ids and str(obj) in node_ids:
                add_edge(subject, obj, label_of(graph, predicate), "relation")

    edges = [edge for edge in edges if edge["source"] in node_ids and edge["target"] in node_ids]
    degree: dict[str, int] = {node_id: 0 for node_id in node_ids}
    for edge in edges:
        degree[edge["source"]] = degree.get(edge["source"], 0) + 1
        degree[edge["target"]] = degree.get(edge["target"], 0) + 1
    for node in nodes:
        node["degree"] = degree.get(node["id"], node.get("degree", 0))

    return {
        "ontology_id": runtime.ontology_id,
        "nodes": nodes,
        "edges": edges,
        "meta": {
            "classes": len(class_uris),
            "shown_classes": len(selected),
            "shown_individuals": sum(1 for node in nodes if node["kind"] == "individual"),
            "edges": len(edges),
            "shown_relations": shown_relations,
            "triples": len(graph),
            "include_data": include_data,
            "focus": focus or "",
        },
    }


# ---------------------------------------------------------------------------
# SPARQL
# ---------------------------------------------------------------------------

_SPARQL_WRITE = re.compile(
    r"\b(INSERT|DELETE|LOAD|CLEAR|DROP|CREATE|ADD|MOVE|COPY|SERVICE|WITH)\b",
    re.IGNORECASE,
)


class SparqlError(ValueError):
    pass


def run_sparql(graph: Graph, query: str, limit: int = 200) -> dict[str, Any]:
    text = (query or "").strip()
    if not text:
        raise SparqlError("SPARQL 不能为空。")
    if _SPARQL_WRITE.search(text):
        raise SparqlError("仅允许只读查询（SELECT / ASK），不支持更新或联邦查询。")
    if not re.match(r"^\s*(PREFIX|BASE|SELECT|ASK)", text, re.IGNORECASE):
        raise SparqlError("仅支持 SELECT 或 ASK 查询。")
    # 去掉字符串字面量后再判断分号；允许 WHERE {} 内部的属性路径分号，
    # 但拒绝顶层出现多条语句（例如 "SELECT ...; DELETE ..."）。
    stripped = re.sub(r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'', '""', text)
    depth = 0
    for char in stripped:
        if char == "{":
            depth += 1
        elif char == "}":
            depth = max(0, depth - 1)
        elif char == ";" and depth == 0:
            raise SparqlError("一次只允许执行一条 SPARQL 查询。")
    try:
        result = graph.query(text)
    except Exception as exc:
        raise SparqlError(f"SPARQL 语法或执行错误：{exc}") from exc

    if result.type == "ASK":
        return {"type": "ASK", "boolean": bool(result.askAnswer), "vars": [], "rows": []}
    row_vars = list(result.vars or [])
    variables = [str(var) for var in row_vars]
    rows = []
    for row in result:
        item = {}
        for var in row_vars:
            try:
                value = row[var]
            except (KeyError, IndexError):
                value = None
            item[str(var)] = None if value is None else str(value)
        rows.append(item)
        if len(rows) >= limit:
            break
    return {"type": "SELECT", "vars": variables, "rows": rows, "truncated": len(rows) >= limit}


def prefixes_of(graph: Graph) -> dict[str, str]:
    result = {}
    for prefix, namespace in graph.namespaces():
        text = str(prefix)
        if text:
            result[text] = str(namespace)
    return result


# ---------------------------------------------------------------------------
# 本体版本管理
# ---------------------------------------------------------------------------

SEED_IDS = {"power-ops", "customer-service", "bank-scitech-finance"}
SEED_TTL_FILES = {
    "power-ops": "power_ops.ttl",
    "customer-service": "customer_service.ttl",
    "bank-scitech-finance": "bank_scitech.ttl",
}


def _decode_content(content: str | bytes) -> str:
    if isinstance(content, bytes):
        try:
            return content.decode("utf-8-sig")
        except UnicodeDecodeError:
            return content.decode("utf-8", errors="replace")
    return content.lstrip("\ufeff")


def _content_hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def _safe_filename(name: str, fallback: str) -> str:
    base = Path(name or fallback).name
    base = re.sub(r"[^A-Za-z0-9._\-\u4e00-\u9fff]+", "_", base).strip("._")
    return base or fallback


def _normalize_version(version: str) -> str:
    text = re.sub(r"\s+", "-", str(version or "").strip())
    if not text:
        raise ValueError("版本号不能为空")
    if len(text) > 40:
        raise ValueError("版本号不能超过 40 个字符")
    if any(char in text for char in '/\\:*?"<>|'):
        raise ValueError("版本号不能包含路径或特殊字符")
    return text


def _unique_version_label(ontology_id: str, version: str, exclude_id: str = "") -> None:
    for item in db.list_versions(ontology_id):
        if item["id"] != exclude_id and str(item["version"]).casefold() == version.casefold():
            raise ValueError(f"版本 {version} 已存在")


def _initial_version_label(version_info: str) -> str:
    text = str(version_info or "").strip()
    if not text:
        return "v1.0"
    if not text.lower().startswith("v"):
        text = f"v{text}"
    return re.sub(r"\s+", "-", text)[:40] or "v1.0"


def _version_storage_root() -> Path:
    return settings.ontology_dir / "versions"


def _safe_version_path(ontology_id: str, version_id: str, file_name: str) -> Path:
    filename = _safe_filename(file_name, "ontology.ttl")
    return _version_storage_root() / ontology_id / version_id / filename


def _family_fields_for_version(version: dict[str, Any]) -> dict[str, Any]:
    path = Path(version.get("file_path") or "")
    return {
        "file_name": version.get("file_name", ""),
        "file_path": str(path.resolve()) if str(path) else "",
        "format": version.get("format", "turtle"),
        "triple_count": int(version.get("triple_count") or 0),
        "class_count": int(version.get("class_count") or 0),
        "object_property_count": int(version.get("object_property_count") or 0),
        "datatype_property_count": int(version.get("datatype_property_count") or 0),
        "individual_count": int(version.get("individual_count") or 0),
        "namespace": version.get("namespace", ""),
        "status": "ready",
        "error": "",
        "signature": file_signature(path) if str(path) else "",
        "active_version": version.get("version", ""),
        "version_info": version.get("version_info", ""),
        "ontology_iri": version.get("ontology_iri", ""),
        "content_hash": version.get("content_hash", ""),
    }


def _version_row(
    ontology_id: str,
    version_id: str,
    version: str,
    graph_stats_value: dict[str, Any],
    meta: dict[str, str],
    *,
    name: str,
    description: str,
    file_name: str,
    file_path: str,
    fmt: str,
    content_hash: str,
    notes: str,
    source: str,
) -> dict[str, Any]:
    return {
        "id": version_id,
        "ontology_id": ontology_id,
        "version": version,
        "name": name,
        "description": description,
        "file_name": file_name,
        "file_path": file_path,
        "format": fmt,
        "content_hash": content_hash,
        "triple_count": graph_stats_value["triple_count"],
        "class_count": graph_stats_value["class_count"],
        "object_property_count": graph_stats_value["object_property_count"],
        "datatype_property_count": graph_stats_value["datatype_property_count"],
        "individual_count": graph_stats_value["individual_count"],
        "namespace": graph_stats_value["namespace"],
        "ontology_iri": meta.get("ontology_iri", ""),
        "ontology_label": meta.get("ontology_label", ""),
        "version_info": meta.get("version_info", ""),
        "notes": notes,
        "source": source,
        "is_active": 0,
        "created_at": db.now_iso(),
        "activated_at": "",
    }


def activate_version(ontology_id: str, version_id: str) -> dict[str, Any]:
    target = db.get_version(version_id)
    if not target or target.get("ontology_id") != ontology_id:
        raise KeyError(version_id)
    if not Path(target.get("file_path") or "").exists():
        raise FileNotFoundError(f"版本文件缺失：{target.get('file_path')}")
    db.set_active_version(ontology_id, version_id, _family_fields_for_version(target))
    registry.invalidate(ontology_id)
    db.log_activity(
        "ontology",
        f"切换本体版本：{target.get('version')}",
        {"ontology_id": ontology_id, "version_id": version_id},
    )
    return db.get_version(version_id) or target


def ensure_version_records(
    ontology_id: str | None = None,
    source: str | None = None,
    preserve_timestamps: bool = False,
) -> list[str]:
    """为旧库中已挂载但尚无版本记录的本体补建初始版本。"""

    families = [db.get_ontology(ontology_id)] if ontology_id else db.list_ontologies()
    created: list[str] = []
    for family in families:
        if not family:
            continue
        ontology = family["id"]
        original_updated_at = family.get("updated_at") or ""
        versions = db.list_versions(ontology)
        if versions:
            active = next((item for item in versions if item.get("is_active")), None)
            if not active:
                active = versions[0]
                activate_version(ontology, active["id"])
            elif not family.get("active_version_id"):
                db.set_active_version(ontology, active["id"], _family_fields_for_version(active))
            if preserve_timestamps and original_updated_at:
                db.set_ontology_updated_at(ontology, original_updated_at)
            continue
        path = Path(family.get("file_path") or "")
        if not path.exists():
            continue
        graph = load_graph(path, family.get("format") or None)
        stats = graph_stats(graph)
        meta = ontology_meta(graph)
        version_label = _initial_version_label(meta.get("version_info", ""))
        version_id = f"ov-{uuid.uuid4().hex[:10]}"
        row = _version_row(
            ontology,
            version_id,
            version_label,
            stats,
            meta,
            name=family.get("name") or meta.get("ontology_label") or ontology,
            description=family.get("description") or meta.get("description", ""),
            file_name=path.name,
            file_path=str(path.resolve()),
            fmt=family.get("format") or detect_format(path),
            content_hash=_content_hash(path.read_text(encoding="utf-8")),
            notes="旧版本库迁移生成的初始版本。",
            source=source or ("seed" if ontology in SEED_IDS else "mounted"),
        )
        db.insert_version(row)
        activate_version(ontology, version_id)
        if preserve_timestamps and original_updated_at:
            db.set_ontology_updated_at(ontology, original_updated_at)
        created.append(version_id)
    return created


def create_version(
    ontology_id: str,
    version: str,
    content: str | bytes,
    *,
    name: str = "",
    description: str = "",
    notes: str = "",
    file_name: str = "ontology.ttl",
    source: str = "upload",
    activate: bool = False,
) -> dict[str, Any]:
    family = db.get_ontology(ontology_id)
    if not family:
        raise KeyError(ontology_id)
    version = _normalize_version(version)
    _unique_version_label(ontology_id, version)
    text = _decode_content(content).lstrip("\ufeff")
    filename = _safe_filename(file_name, "ontology.ttl")
    fmt = detect_format(Path(filename))
    try:
        graph = parse_graph_text(text, fmt)
    except Exception as exc:
        raise ValueError(f"本体解析失败：{exc}") from exc
    stats = graph_stats(graph)
    meta = ontology_meta(graph)
    version_id = ""
    target = Path()
    for _ in range(8):
        version_id = f"ov-{uuid.uuid4().hex[:10]}"
        target = _safe_version_path(ontology_id, version_id, filename)
        if not target.exists():
            break
    target.parent.mkdir(parents=True, exist_ok=True)
    # 保留上传文件的原始换行，避免 Windows 上把 CRLF 再转换成 CRCRLF。
    target.write_bytes(text.encode("utf-8"))
    existing = db.list_versions(ontology_id)
    row = _version_row(
        ontology_id,
        version_id,
        version,
        stats,
        meta,
        name=name.strip() or family.get("name") or meta.get("ontology_label") or ontology_id,
        description=description.strip() or family.get("description") or meta.get("description", ""),
        file_name=filename,
        file_path=str(target.resolve()),
        fmt=fmt,
        content_hash=_content_hash(text),
        notes=notes.strip(),
        source=source,
    )
    db.insert_version(row)
    if activate or not existing:
        activate_version(ontology_id, version_id)
    db.log_activity(
        "ontology",
        f"创建本体版本：{version}（{stats['triple_count']} 三元组 / {stats['class_count']} 类）",
        {"ontology_id": ontology_id, "version_id": version_id, "activate": activate or not existing},
    )
    return db.get_version(version_id) or row


def clone_version(
    ontology_id: str,
    source_id: str,
    version: str,
    *,
    notes: str = "",
    activate: bool = False,
    name: str = "",
) -> dict[str, Any]:
    source = db.get_version(source_id)
    if not source or source.get("ontology_id") != ontology_id:
        raise KeyError(source_id)
    text = Path(source["file_path"]).read_text(encoding="utf-8")
    return create_version(
        ontology_id,
        version,
        text,
        name=name.strip() or source.get("name") or "",
        description=f"派生自 {source.get('version', '')}（{source.get('file_name', '')}）",
        notes=notes,
        file_name=source.get("file_name") or "ontology.ttl",
        source="clone",
        activate=activate,
    )


def update_version(
    ontology_id: str,
    version_id: str,
    *,
    version: str | None = None,
    name: str | None = None,
    description: str | None = None,
    notes: str | None = None,
    content: str | bytes | None = None,
    activate: bool = False,
    source: str | None = None,
) -> dict[str, Any]:
    target = db.get_version(version_id)
    if not target or target.get("ontology_id") != ontology_id:
        raise KeyError(version_id)
    fields: dict[str, Any] = {}
    if version is not None:
        normalized = _normalize_version(version)
        _unique_version_label(ontology_id, normalized, exclude_id=version_id)
        fields["version"] = normalized
    if name is not None:
        fields["name"] = name.strip() or target.get("name", "")
    if description is not None:
        fields["description"] = description
    if notes is not None:
        fields["notes"] = notes
    if source is not None:
        fields["source"] = source
    if content is not None:
        text = _decode_content(content).lstrip("\ufeff")
        fmt = target.get("format") or "turtle"
        try:
            graph = parse_graph_text(text, fmt)
        except Exception as exc:
            raise ValueError(f"本体解析失败：{exc}") from exc
        stats = graph_stats(graph)
        meta = ontology_meta(graph)
        path = Path(target["file_path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        fields.update(
            {
                "content_hash": _content_hash(text),
                "triple_count": stats["triple_count"],
                "class_count": stats["class_count"],
                "object_property_count": stats["object_property_count"],
                "datatype_property_count": stats["datatype_property_count"],
                "individual_count": stats["individual_count"],
                "namespace": stats["namespace"],
                "ontology_iri": meta.get("ontology_iri", ""),
                "ontology_label": meta.get("ontology_label", ""),
                "version_info": meta.get("version_info", ""),
                "source": source if source is not None else "edit",
            }
        )
    db.update_version(version_id, fields)
    updated = db.get_version(version_id) or target
    if activate or target.get("is_active"):
        activate_version(ontology_id, version_id)
        updated = db.get_version(version_id) or updated
    else:
        registry.invalidate(ontology_id)
    db.log_activity(
        "ontology",
        f"更新本体版本：{updated.get('version', version_id)}",
        {"ontology_id": ontology_id, "version_id": version_id},
    )
    return updated


def version_content(version_id: str) -> str:
    target = db.get_version(version_id)
    if not target:
        raise KeyError(version_id)
    return Path(target["file_path"]).read_text(encoding="utf-8")


def _remove_version_file(path: Path) -> None:
    try:
        resolved = path.resolve()
        root = settings.ontology_dir.resolve()
        if resolved.exists() and root in resolved.parents:
            resolved.unlink()
            parent = resolved.parent
            versions_root = _version_storage_root().resolve()
            if parent.exists() and versions_root in parent.parents:
                try:
                    parent.rmdir()
                    grandparent = parent.parent
                    if grandparent.exists() and grandparent != versions_root:
                        try:
                            grandparent.rmdir()
                        except OSError:
                            pass
                except OSError:
                    pass
    except OSError:
        pass


def delete_version(ontology_id: str, version_id: str) -> None:
    target = db.get_version(version_id)
    if not target or target.get("ontology_id") != ontology_id:
        raise KeyError(version_id)
    if target.get("is_active"):
        raise ValueError("当前激活版本不能删除，请先切换到其他版本。")
    db.delete_version(version_id)
    _remove_version_file(Path(target.get("file_path") or ""))
    registry.invalidate(ontology_id)
    db.log_activity(
        "ontology",
        f"删除本体版本：{target.get('version', version_id)}",
        {"ontology_id": ontology_id, "version_id": version_id},
    )


def delete_ontology_family(ontology_id: str) -> None:
    """移除本体族及其全部版本文件。"""

    family = db.get_ontology(ontology_id)
    if not family:
        raise KeyError(ontology_id)
    for version in db.list_versions(ontology_id):
        _remove_version_file(Path(version.get("file_path") or ""))
    version_root = _version_storage_root() / ontology_id
    try:
        resolved_root = version_root.resolve()
        allowed_root = settings.ontology_dir.resolve()
        if resolved_root.exists() and allowed_root in resolved_root.parents:
            shutil.rmtree(resolved_root, ignore_errors=True)
    except OSError:
        pass
    _remove_version_file(Path(family.get("file_path") or ""))
    db.delete_ontology(ontology_id)
    registry.invalidate(ontology_id)


def _concept_sets(graph: Graph) -> dict[str, dict[str, str]]:
    classes = {
        str(subject): label_of(graph, subject)
        for subject in (
            {item for item in graph.subjects(RDF.type, OWL.Class) if isinstance(item, URIRef)}
            | {item for item in graph.subjects(RDF.type, RDFS.Class) if isinstance(item, URIRef)}
        )
    }
    object_props = {
        str(subject): label_of(graph, subject)
        for subject in graph.subjects(RDF.type, OWL.ObjectProperty)
        if isinstance(subject, URIRef)
    }
    data_props = {
        str(subject): label_of(graph, subject)
        for subject in graph.subjects(RDF.type, OWL.DatatypeProperty)
        if isinstance(subject, URIRef)
    }
    individuals = {
        str(subject): label_of(graph, subject)
        for subject in {
            item
            for item, _ in graph.subject_objects(RDF.type)
            if isinstance(item, URIRef) and kind_of(graph, item) == "individual"
        }
    }
    return {
        "classes": classes,
        "object_properties": object_props,
        "datatype_properties": data_props,
        "individuals": individuals,
    }


def _relation_assertion_sets(graph: Graph) -> dict[str, str]:
    """版本对比用：对象属性断言 -> 可读的 源 关系 目标 文本。"""

    object_props = {
        item for item in graph.subjects(RDF.type, OWL.ObjectProperty) if isinstance(item, URIRef)
    }
    result: dict[str, str] = {}
    for predicate in object_props:
        predicate_label = label_of(graph, predicate)
        for subject, obj in graph.subject_objects(predicate):
            if not isinstance(subject, URIRef) or not isinstance(obj, URIRef):
                continue
            key = f"{subject} {predicate} {obj}"
            result[key] = f"{label_of(graph, subject)} {predicate_label} {label_of(graph, obj)}"
    return result


def compare_versions(left_id: str, right_id: str) -> dict[str, Any]:
    left = db.get_version(left_id)
    right = db.get_version(right_id)
    if not left or not right:
        raise KeyError("版本不存在")
    left_graph = load_graph(Path(left["file_path"]), left.get("format") or None)
    right_graph = load_graph(Path(right["file_path"]), right.get("format") or None)
    left_sets = _concept_sets(left_graph)
    right_sets = _concept_sets(right_graph)
    groups: dict[str, Any] = {}
    for group in ("classes", "object_properties", "datatype_properties", "individuals"):
        lmap, rmap = left_sets[group], right_sets[group]
        groups[group] = {
            "left": len(lmap),
            "right": len(rmap),
            "added": [
                {"iri": key, "label": rmap[key]}
                for key in sorted(set(rmap) - set(lmap))
            ],
            "removed": [
                {"iri": key, "label": lmap[key]}
                for key in sorted(set(lmap) - set(rmap))
            ],
            "changed": [
                {"iri": key, "left": lmap[key], "right": rmap[key]}
                for key in sorted(set(lmap) & set(rmap))
                if lmap[key] != rmap[key]
            ],
        }
    left_relations = _relation_assertion_sets(left_graph)
    right_relations = _relation_assertion_sets(right_graph)
    groups["relations"] = {
        "left": len(left_relations),
        "right": len(right_relations),
        "added": [
            {"iri": key, "label": right_relations[key]}
            for key in sorted(set(right_relations) - set(left_relations))
        ],
        "removed": [
            {"iri": key, "label": left_relations[key]}
            for key in sorted(set(left_relations) - set(right_relations))
        ],
        "changed": [
            {"iri": key, "left": left_relations[key], "right": right_relations[key]}
            for key in sorted(set(left_relations) & set(right_relations))
            if left_relations[key] != right_relations[key]
        ],
    }
    return {
        "left": {"id": left["id"], "version": left["version"], "file_name": left.get("file_name", "")},
        "right": {"id": right["id"], "version": right["version"], "file_name": right.get("file_name", "")},
        "groups": groups,
    }


def sync_seed_versions() -> list[str]:
    """把 app/seed 中内置 TTL 的变更同步到对应种子版本。"""

    changed: list[str] = []
    seed_dir = Path(__file__).resolve().parent.parent / "seed"
    for ontology in SEED_IDS:
        filename = SEED_TTL_FILES.get(ontology)
        if not filename:
            continue
        source_path = seed_dir / filename
        if not source_path.exists():
            continue
        versions = db.list_versions(ontology)
        for version in versions:
            if version.get("source") != "seed":
                continue
            text = source_path.read_text(encoding="utf-8")
            if _content_hash(text) == version.get("content_hash"):
                continue
            update_version(
                ontology,
                version["id"],
                content=text,
                source="seed",
            )
            changed.append(version["id"])
    return changed
