# API 参考

Base URL：`http://127.0.0.1:8010`

> 通过 DSH「鹏哥的项目」面板启动时端口为 `8011`，把示例中的 8010 换成 8011 即可。

- 交互式文档：`/api/docs`
- OpenAPI JSON：`/api/openapi.json`
- 所有 API 返回 JSON；错误统一为 `{"detail": "..."}`（HTTP 4xx/5xx）
- 对话接口返回 `text/event-stream`

---

## 1. 系统

### `GET /api/health`

```json
{"ok": true, "ontologies": 2, "agentscope": "2.0.13", "demo_db": true}
```

### `GET /api/stats`

```json
{
  "counts": {"ontologies": 2, "mappings": 7, "sessions": 1, "messages": 1, "triples": 528},
  "tables": {"count": 7, "rows": 169, "names": ["complaints", "..."]},
  "ontologies": [{"id": "power-ops", "name": "城市电网设备运维本体", "triples": 386, "classes": 20}],
  "llm": {"configured": true, "provider": "deepseek", "model": "deepseek-chat"},
  "agentscope": "2.0.13"
}
```

### `GET /api/settings/llm`

返回模型配置（Key 掩码）与预设列表。

```json
{
  "provider": "deepseek",
  "provider_label": "DeepSeek",
  "base_url": "https://api.deepseek.com/v1",
  "model": "deepseek-chat",
  "temperature": 0.3,
  "max_tokens": 3072,
  "api_key_masked": "sk-e••••••••238b",
  "configured": true,
  "presets": [{"id": "deepseek", "label": "DeepSeek", "base_url": "...", "model": "..."}]
}
```

### `PUT /api/settings/llm`

请求：

```json
{
  "provider": "deepseek",
  "base_url": "https://api.deepseek.com/v1",
  "model": "deepseek-chat",
  "api_key": "sk-...",
  "temperature": 0.3,
  "max_tokens": 3072
}
```

- `api_key` 为空表示保留现有 Key；
- `base_url` / `model` 为空时使用预设默认值；
- 返回更新后的公开配置。

### `POST /api/settings/llm/test`

```json
{"ok": true, "message": "连接成功：pong", "latency_ms": 820, "model": "deepseek-chat"}
```

### `GET /api/ontologies/prefixes/all`

返回每个本体的前缀表：`{"power-ops": {"po": "https://..."}}`。

---

## 2. 本体

### `GET /api/ontologies`

```json
{
  "items": [
    {
      "id": "power-ops",
      "name": "城市电网设备运维本体",
      "namespace": "https://phantom.example/ontology/power#",
      "description": "...",
      "file_name": "power-ops.ttl",
      "format": "turtle",
      "triple_count": 386,
      "class_count": 20,
      "object_property_count": 18,
      "datatype_property_count": 20,
      "individual_count": 19,
      "status": "ready",
      "error": "",
      "created_at": "...",
      "updated_at": "...",
      "mapping_count": 6,
      "active_version_id": "ov-...",
      "active_version": "v1.0.0",
      "version_info": "1.0.0",
      "version_count": 1
    }
  ],
  "total": 2
}
```

### `GET /api/ontologies/{id}`

在列表字段基础上增加：

```json
{
  "runtime": {"loaded_at": "...", "triples": 386, "data_triples": 1492, "warnings": []},
  "prefixes": {"po": "https://phantom.example/ontology/power#", "...": "..."}
}
```

### `POST /api/ontologies/upload`

`multipart/form-data`：

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `file` | 是 | `.ttl` `.turtle` `.owl` `.rdf` `.xml` `.nt` `.n3` `.jsonld`，默认 ≤12 MB |
| `name` | 否 | 展示名称，默认文件名 |
| `description` | 否 | 描述 |

返回新本体对象，并自动登记初始版本（版本号优先取 TTL 的 `owl:versionInfo`，否则为 `v1.0`）。解析失败返回 400。

### `DELETE /api/ontologies/{id}`

删除注册行、全部版本及版本文件、映射（外键级联）；返回 `{"ok": true}`。

### 版本管理端点

以下端点均以本体族 `{id}` 为范围；响应中的版本对象包含 `id`、`ontology_id`、`version`、`name`、`description`、`notes`、`file_name`、`format`、`content_hash`、`triple_count`、`class_count`、`object_property_count`、`datatype_property_count`、`individual_count`、`namespace`、`ontology_iri`、`ontology_label`、`version_info`、`source`、`is_active`、`created_at`、`activated_at`。

| 方法与路径 | 说明 |
| --- | --- |
| `GET /api/ontologies/{id}/versions` | 列出版本，返回 `active_version_id` 与 `items` |
| `POST /api/ontologies/{id}/versions/upload` | 上传新版本（`multipart/form-data`：`version`、`notes`、`activate`、`name`、`description`、`file`） |
| `POST /api/ontologies/{id}/versions` | 用 `content` 新建版本，或用 `source_id` 从已有版本派生 |
| `GET /api/ontologies/{id}/versions/{version_id}/content` | 读取版本 TTL 文本 |
| `GET /api/ontologies/{id}/versions/{version_id}/download` | 下载版本 TTL |
| `GET /api/ontologies/{id}/versions/{version_id}/compare?against={active_id}` | 按类 / 对象属性 / 数据属性 / 个体 / 关系断言对比版本，返回 `added`、`removed`、`changed` |
| `POST /api/ontologies/{id}/versions/{version_id}/activate` | 激活版本，立即切换运行时图谱（原激活版本转为历史版本） |
| `POST /api/ontologies/{id}/versions/{version_id}/clone` | 从指定版本派生新版本（JSON：`version`、`notes`、`activate`、`name`） |
| `PUT /api/ontologies/{id}/versions/{version_id}` | 原地修改版本元数据与/或 TTL 内容（JSON：`version`、`name`、`description`、`notes`、`content`、`activate`） |
| `DELETE /api/ontologies/{id}/versions/{version_id}` | 删除非激活版本及其文件；激活版本返回 400 |
| `POST /api/ontologies/sync-sources` | 将 `app/seed` 中内置 TTL 的变更同步到对应种子版本 |

### `GET /api/ontologies/{id}/graph`

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `limit` | 260 | 类节点上限，20–600 |
| `focus` | 空 | 聚焦类 IRI，做两跳 BFS |
| `include_data` | true | 是否包含映射数据 |
| `include_individuals` | true | 是否包含个体节点 |

```json
{
  "ontology_id": "power-ops",
  "nodes": [
    {"id": "https://...#Transformer", "label": "变压器", "kind": "class",
     "instance_count": 6, "degree": 12, "group": "https://...#"}
  ],
  "edges": [
    {"id": "e1", "source": "https://...#Transformer", "target": "https://...#Equipment",
     "label": "subClassOf", "kind": "subclass"}
  ],
  "meta": {"classes": 20, "shown_classes": 20, "shown_individuals": 45,
           "edges": 90, "triples": 1878, "include_data": true, "focus": ""}
}
```

`kind`：`class` / `individual`；边 `kind`：`subclass` / `object`（对象属性 schema）/ `instance` / `relation`（本体中的对象属性断言，或映射物化得到的对象关系）。本体中的概念级关系断言不依赖映射数据，即使 `include_data=false` 也会出现在语义网络中，并在 `meta.shown_relations` 返回展示条数。

### `GET /api/ontologies/{id}/entities?kind=classes&q=&limit=500`

按实体类型分页列出：`kind` 支持 `classes` / `object_properties` / `datatype_properties` / `individuals`；`q` 为空时列出全部，非空时按标签、IRI、注释匹配并按相关度排序。返回 `{"items": [...], "total": n, "kind": "..."}`。

### `GET /api/ontologies/{id}/relations?q=&limit=2000`

列出当前激活本体中已显式声明的对象属性断言，按相关度（有查询时）或源/关系/目标标签排序。返回 `{"items": [...], "total": n, "query": "..."}`；每条包含 `source` / `predicate` / `target` 的 `iri`、`label`、`local_name`。该接口读取本体图，不包含映射物化数据图中的事实关系。

### `GET /api/ontologies/{id}/search?q=变压器`

```json
{
  "items": [
    {"iri": "https://...#Transformer", "label": "变压器", "labels": ["变压器", "Transformer"],
     "comment": "...", "kind": "class", "score": 120.0, "local_name": "Transformer"}
  ]
}
```

`kind`：`class` / `object_property` / `datatype_property` / `annotation_property` / `individual`。

### `GET /api/ontologies/{id}/concept?iri=...`

```json
{
  "iri": "https://...#Transformer",
  "label": "变压器",
  "labels": ["变压器", "Transformer"],
  "comment": "...",
  "kind": "class",
  "parents": [{"iri": "https://...#Equipment", "label": "设备"}],
  "children": [],
  "types": [{"iri": "...", "label": "..."}],
  "domain": [{"iri": "...", "label": "..."}],
  "range": [{"iri": "...", "label": "..."}],
  "object_properties": [{"iri": "...", "label": "...", "domains": [], "ranges": [], "inverse": ""}],
  "datatype_properties": [{"iri": "...", "label": "...", "range": "..."}],
  "instances": [{"iri": "...", "label": "城东#1主变"}],
  "attributes": [{"predicate": "...", "label": "...", "value": "..."}],
  "fact_relations": [{"predicate": "...", "label": "...", "direction": "out", "other": {"iri": "...", "label": "..."}}],
  "instance_count": 6,
  "deprecated": false,
  "triple_count": 8
}
```

### `POST /api/ontologies/{id}/sparql`

```json
{"query": "PREFIX po: <...> SELECT ?s WHERE { ?s a po:Transformer } LIMIT 10"}
```

返回：

```json
{"type": "SELECT", "vars": ["s"], "rows": [{"s": "https://..."}], "truncated": false}
```

`ASK` 返回 `{"type":"ASK","boolean":true,"vars":[],"rows":[]}`。
仅允许 `SELECT` / `ASK`；拒绝 `INSERT/UPDATE/DELETE/LOAD/SERVICE` 与顶层多语句。

### `POST /api/ontologies/{id}/reason?include_owlrl=true`

返回：

```json
{
  "ontology_id": "power-ops",
  "before": 1878,
  "after": 4401,
  "owlrl_added": 1501,
  "rule_added": 179,
  "inferred_total": 1680,
  "sameas_inferred": 1242,
  "duration_ms": 1200.5,
  "by_predicate": {"type": 874, "riskReason": 31, "...": 0},
  "samples": [{"subject": "城东#1主变", "predicate": "风险等级", "object": "高"}],
  "rules": [{"rule": "PO_LOAD_HIGH · 主变过载风险", "code": "PO_LOAD_HIGH",
             "name": "主变过载风险", "subject": "城东#1主变",
             "subject_iri": "...", "conclusion": "riskLevel = 高 · 最大负载率 0.97 ≥ 0.85",
             "evidence": [{"label": "最大负载率", "value": "0.97"}]}],
  "rule_total": 60,
  "rule_evaluated": 9,
  "inferred_subclasses": [{"child": "...", "parent": "..."}],
  "warning": ""
}
```

业务规则只评估当前 `id` 对应本体中已启用的规则；`rule_added` 为规则新增三元组数，
`inferred_total = owlrl_added + rule_added`（不含 `owl:sameAs`）。
图超过 25 万三元组返回 400。

### `GET /api/ontologies/{id}/validate`

```json
{
  "counts": {"error": 0, "warning": 0, "info": 12},
  "checks": [{"name": "类与属性完整性", "status": "pass"}],
  "issues": [{"level": "info", "code": "orphan_class", "message": "...", "subject": "...", "detail": ""}],
  "triples": 1878,
  "classes": 20,
  "object_properties": 18,
  "datatype_properties": 20
}
```

### `POST /api/ontologies/context/preview`

```json
{
  "question": "哪些变压器存在过载风险？",
  "ontology_ids": ["power-ops"],
  "focus": ["https://...#Transformer"],
  "mode": "auto",
  "analysis_mode": "general",
  "budget": 6000
}
```

返回：

```json
{
  "text": "<ontology-context>...</ontology-context>",
  "char_count": 2279,
  "token_estimate": 535,
  "mode": "auto",
  "analysis_mode": "general",
  "ontology_ids": ["power-ops"],
  "focus_iris": ["https://...#Transformer", "..."],
  "hits": [{"iri": "https://...#Transformer", "label": "变压器", "score": 120.0, "ontology_id": "power-ops"}],
  "sections": [{"key": "mounted", "title": "挂载本体", "chars": 120}],
  "truncated": false,
  "budget": 6000,
  "ontology_scores": {"power-ops": 120.0}
}
```

---

## 3. 映射

### `GET /api/mappings?ontology_id=power-ops`

返回映射数组，每项包含 `config`（已解析）、`class_label`、`ontology_name`。

### `POST /api/mappings`

```json
{
  "id": null,
  "ontology_id": "power-ops",
  "name": "设备",
  "table_name": "equipment",
  "class_iri": "https://...#Equipment",
  "config": {
    "id_column": "id",
    "label_column": "name",
    "subject_template": "https://phantom.example/data/equipment/{id}",
    "properties": []
  },
  "enabled": true
}
```

`id` 为空时自动生成；保存后刷新本体缓存。

### `POST /api/mappings/suggest`

```json
{"table": "equipment", "ontology_id": "power-ops"}
```

返回建议映射（含 `class_iri`、`config`、`unmapped_columns`）。

### `POST /api/mappings/preview`

```json
{"table": "equipment", "ontology_id": "power-ops", "config": {"..."}}
```

不落库，物化到内存并返回：

```json
{"rows": 24, "triples": 224, "sample": ["<subject> <predicate> <object>", "..."]}
```

### `POST /api/mappings/{id}/materialize`

物化并写入 `data/materialized/<ontology>-<mapping>.ttl`，记录审计：

```json
{"rows": 24, "triples": 224, "path": "C:\\...\\power-ops-map-equipment.ttl", "sample": ["..."]}
```

### `DELETE /api/mappings/{id}`

删除映射并刷新缓存。

---

## 4. 规则

参考建木 rule-studio：规则是本体模型的一部分，结构包含 `code/name/category/target/severity/priority/when/then/evidence`。

### `GET /api/rules?ontology_id=power-ops&category=risk`

返回规则数组、统计、类别与严重度。每项带 `target_label`、`ontology_name`。

### `GET /api/rules/meta`

返回类别、效果类型、条件算子与各目标类的派生字段提示。

### `POST /api/rules/validate`

请求为完整规则对象；返回 `{"ok": false, "problems": ["..."]}`，不落库。

### `POST /api/rules`

新建或更新规则（按 `code` 唯一）。请求示例：

```json
{
  "ontology_id": "power-ops",
  "code": "PO_LOAD_HIGH",
  "name": "主变过载风险",
  "category": "risk",
  "target": "https://phantom.example/ontology/power#Equipment",
  "severity": "高",
  "priority": 10,
  "enabled": true,
  "description": "设备最大负载率达到 85% 时触发。",
  "source": "swm 电网设备运维用例",
  "when": {"field": "maxLoadRate", "op": "gte", "value": 0.85},
  "then": {"type": "risk_level", "field": "riskLevel", "value": "高", "reason": "最大负载率 {maxLoadRate} ≥ 0.85"},
  "evidence": [{"label": "最大负载率", "field": "maxLoadRate"}]
}
```

### `PATCH /api/rules/{id}`

```json
{"enabled": false}
```

### `DELETE /api/rules/{id}`

删除规则。

### `POST /api/rules/{id}/evaluate`

试运行单条规则，返回命中实例、效果与证据。

### `POST /api/rules/evaluate`

```json
{"ontology_id": "power-ops", "code": "PO_LOAD_HIGH"}
```

`code` 可省略，省略时运行该本体全部启用规则。

### `POST /api/rules/publish`

```json
{"ontology_id": "power-ops"}
```

把规则序列化为 Turtle，写入 `data/materialized/<ontology>-rules.ttl`，返回规则数与三元组数。

### `GET /api/rules/export?ontology_id=power-ops`

下载规则 Turtle。

### `GET /api/ontologies/{id}/classes`

返回类清单（`iri`、`label`），用于规则目标类选择。

---

## 5. 多源事实

### `GET /api/sources?ontology_id=power-ops`

返回数据源、缓存记录、统计（total/web/api/records）与目标类标签。

### `POST /api/sources`

```json
{
  "id": "src-power-outages",
  "ontology_id": "power-ops",
  "name": "停电公告网页",
  "kind": "web",
  "url": "/mock/web/power-outages",
  "method": "GET",
  "config": {"table_index": 0},
  "mapping": {
    "table_name": "power-outages",
    "class_iri": "https://phantom.example/ontology/power#OutageNotice",
    "id_column": "编号",
    "subject_template": "https://phantom.example/data/outage/{id}",
    "label_column": "编号",
    "properties": []
  },
  "enabled": true
}
```

`kind` 为 `web` 或 `api`；`mapping` 与 SQLite 映射同构。

### `POST /api/sources/{id}/preview`

抓取并返回原始记录，不落库：

```json
{"records": [{"编号": "ON-2026-001", "...": "..."}], "count": 6,
 "meta": {"content_type": "text/html; charset=utf-8", "tables": 1}}
```

### `POST /api/sources/preview-draft`

未保存配置的抓取预览，请求体同 `POST /api/sources`。

### `POST /api/sources/{id}/sync`

抓取 → 映射为 RDF → 更新缓存与 `data/materialized/source-<id>.ttl`：

```json
{"source_id": "src-power-outages", "records": 6, "triples": 60,
 "sample": ["<subject> <predicate> <object>"], "path": "..."}
```

### `PATCH /api/sources/{id}`

```json
{"enabled": false}
```

### `DELETE /api/sources/{id}`

删除数据源。

### 模拟数据端点

| 路径 | 类型 | 内容 |
| --- | --- | --- |
| `/mock/web/power-outages` | HTML | 停电公告表格 |
| `/mock/api/power-measurements` | JSON | 实时量测 items |
| `/mock/web/service-followups` | HTML | 满意度回访表格 |
| `/mock/api/customer-satisfaction` | JSON | 客户满意度 items |

---

## 6. 数据

### `GET /api/data/tables`

可选参数：`database=demo_ops|bank_scitech` 限定数据库；`ontology_id=power-ops`
按本体映射关联的表筛选。

```json
{"items": [{"name": "equipment", "rows": 24, "columns": ["id", "name", "..."]}], "total": 7, "rows": 169}
```

### `GET /api/data/tables/{name}?limit=50&offset=0`

返回 `{name, columns:[{name,type,notnull,pk,default}], rows, data:[...]}`。

### `POST /api/data/query`

```json
{"sql": "select count(*) as n from equipment", "limit": 100}
```

返回 `{columns, rows, truncated, limit}`。仅允许 `SELECT/WITH/EXPLAIN`，只读 URI，最多 500 行。

---

## 7. 对话

### `GET /api/chat/sessions`

```json
{"items": [{"id": "demo-overload", "title": "示例：变压器过载研判",
            "ontology_ids": ["power-ops", "customer-service"],
            "context_mode": "auto", "analysis_mode": "general",
            "focus": ["https://...#Transformer"], "message_count": 1,
            "created_at": "...", "updated_at": "..."}]}
```

### `POST /api/chat/sessions`

```json
{"title": "新的本体对话", "ontology_ids": ["power-ops"], "context_mode": "auto",
 "analysis_mode": "general", "focus": []}
```

### `GET /api/chat/sessions/{id}`

返回会话字段、`messages`（含 `meta.trace` / `meta.context`）与 `llm.configured`。

### `PATCH /api/chat/sessions/{id}`

可更新 `title`、`ontology_ids`、`context_mode`、`analysis_mode`、`focus`。
`ontology_ids` 变化会清空 `state_json`（避免旧术语污染记忆）。

### `POST /api/chat/sessions/{id}/clear`

删除消息并清空 AgentState。

### `DELETE /api/chat/sessions/{id}`

删除会话与消息。

### `POST /api/chat/sessions/{id}/stream`

请求：

```json
{"message": "哪些变压器存在过载风险？"}
```

响应 `text/event-stream`，每帧：

```text
data: {"type":"context","context":{...}}

data: {"type":"tool_call","id":"...","name":"query_sql"}

data: {"type":"tool_result","id":"...","delta":"..."}

data: {"type":"text","delta":"结论：..."}

data: {"type":"done","mode":"agent"}
```

事件类型：

| type | 说明 |
| --- | --- |
| `open` | 连接建立，携带 `session_id` |
| `context` | 本轮上下文包（text/char/token/hits/truncated） |
| `thinking` | 模型思考增量（若模型返回） |
| `text` | 回答文本增量 |
| `tool_call` / `tool_call_delta` / `tool_call_end` | 工具调用开始/参数/结束 |
| `tool_result_start` / `tool_result` / `tool_result_end` | 工具结果流 |
| `usage` | 输入/输出 token |
| `notice` | 提示（离线、轮次上限、中断） |
| `reply_end` | AgentScope 结束原因 |
| `done` | 本轮完成，`mode=agent/offline` |
| `error` | 失败 |

> SSE 流结束时服务端会保存 assistant 消息与 AgentState；客户端断开时 `finally` 仍会尝试保存已生成答案。

---

## 8. 页面

| 路径 | 说明 |
| --- | --- |
| `/login` | 登录页；已登录访问会跳回站内 `next` 目标（默认 `/`） |
| `/` | 总览 |
| `/chat`、`/chat/{id}` | 智能体 |
| `/ontologies?id=` | 本体工作台（版本管理 + 语义网络 + 实体浏览） |
| `/ontology` | `/ontologies` 的兼容别名 |
| `/mappings?id=&ontology_id=` | 映射工作室，可按本体模型筛选映射清单 |
| `/data?table=&database=&ontology_id=` | 数据底座（`demo_ops` / `bank_scitech`），可按本体模型筛选其映射覆盖的表 |
| `/sources?ontology_id=` | 多源事实接入，可按本体模型筛选数据源 |
| `/users`、`/users#roles` | 系统设置 · 用户与权限（用户管理 / 角色与权限矩阵） |
| `/settings` | 设置 |
| `/docs`、`/docs/{slug}` | 文档中心 |
| `/api/docs` | Swagger |
| `/favicon.ico` | Logo |

---

## 9. 错误码

| 状态 | 场景 |
| --- | --- |
| 400 | 本体解析失败、映射配置非法、SPARQL/SQL 被拒、图过大 |
| 400 | 用户/角色字段不合法、角色仍被用户占用、内置角色删除、削减超级管理员权限、停用或删除最后一名超级管理员 |
| 401 | 未登录或会话已失效：页面跳转 `/login?next=…`，API 返回 `{"detail": "请先登录。"}` |
| 403 | 已登录但当前角色缺少对应权限：页面展示 403 提示，API 返回 `{"detail": "无权访问该功能，…"}` |
| 409 | 用户名或角色名称已存在 |
| 404 | 本体/映射/会话/表/文档不存在 |
| 413 | 上传超过大小限制 |
| 500 | 推理/校验/物化内部错误、对话失败 |

示例：

```json
{"detail": "仅允许只读查询（SELECT / ASK），不支持更新或联邦查询。"}
{"detail": "一次只允许执行一条 SPARQL 查询。"}
```

---

## 10. 银行科技金融场景

### `GET /api/bank/overview`
返回银行场景数据库、表行数、案例等级分布、映射与规则数量。

### `GET /api/bank/cases?grade=高`
列出 50 个模拟案例的判定摘要；`grade` 可取 `高` / `中` / `无`。

### `GET /api/bank/cases/{case_id}`
案例详情，`case_id` 可为 `CASE-0001`、`ENT0001` 或企业名称。

### `GET /api/bank/cases/{case_id}/reverse`
反向推理：规则条件、事实证据、本体关系路径、RDF 物化结果与反事实降级。

### `GET /api/bank/reports/{case_id}`
- `format=json`（默认）：8 段式报告完整 JSON 与告警卡片；
- `format=md`：Markdown 报告，可加 `download=true` 下载；
- `format=pdf`：PDF 附件（`application/pdf`），可加 `download=true` 下载。

> 报告在对话中由模型实际生成：向 `POST /api/chat/sessions/{session_id}/stream` 发送“生成A企业的研判报告”，
> 智能体会先调用 `bank_report_evidence`，再用 `bank_case_reverse` / `evaluate_rules` 复核，然后流式撰写报告。
> 该轮 SSE 会返回 `tool_call` / `thinking` / `text` / `report` 事件，assistant 消息正文即模型生成的完整报告，
> `meta.report` 带下载入口与生成方式（`generated_by=llm` 或 `offline`）。

### `GET /api/chat/reports/{report_id}?format=md&download=true`
- `format=pdf`：下载本轮对话报告 PDF 附件（首次访问旧报告时会按需生成并缓存）；
- `format=md`：下载本轮对话中实际生成的报告 Markdown（`download=true` 设置附件响应头）；
- `format=json`：返回该轮报告的 JSON（含 `meta`、结构化 `report`、`markdown`、模型与 token 用量）；
- 报告按 `meta.report.report_id` 持久化，刷新页面或重启服务后仍可下载。

> PDF 排版依赖 `playwright`（优先使用本机 Chromium/Edge，离线可用）与 `fpdf2`（兜底）。
> 全新环境安装依赖后，如需使用自带 Chromium，可执行 `python -m playwright install chromium`；
> 已安装 Microsoft Edge 的 Windows 机器会自动使用 `msedge` 通道。

### `GET /api/bank/verify`
全库验证：结构必需类/关系、映射域值域、规则与独立标注一致性、反向解释完整度、关键关系覆盖与反事实。

### `GET /api/bank/questions`
银行场景的 8 个预制问题。

### 数据接口扩展
`GET /api/data/tables?database=bank_scitech`、`GET /api/data/tables/{name}?database=bank_scitech`、
`POST /api/data/query`（body 可带 `database`）支持多数据库只读访问；
`GET /api/data/tables?ontology_id=bank-scitech-finance` 可按本体映射筛选数据表。

---

## 11. 登录认证与用户权限

左侧「系统设置」分类的 `/users` 页面提供用户目录与角色权限矩阵。数据保存在平台 SQLite 的 `users` / `roles` 表；
首次初始化会写入 6 个内置角色（超级管理员、客户经理、风控审查人员、科技金融中心业务管理人员、本体工程师、业务分析师）和 4 名示例成员；风险成熟度监测首次初始化再补齐三个业务角色演示账号 `chenjing` / `zhouyan` / `wangmin`（初始密码均为 `Risk@2026`）。

除 `/login`、`/logout`、`/api/auth/login`、`/api/auth/logout`、`/api/health`、`/favicon.ico`、`/static/*` 与模拟数据 `/mock/*` 外，
所有页面与 API 都需要登录。默认管理员：用户名 `admin`，初始密码为空（可直接登录）。
其他示例成员未设置密码，需由管理员在用户管理中设置后方可登录。

### 登录与会话

| 方法与路径 | 说明 |
| --- | --- |
| `GET /login` | 登录页（品牌 Logo 魔方 + 账号密码表单）；已登录时 303 跳转至安全的 `next` 站内地址 |
| `POST /api/auth/login` | JSON 登录：`{"username":"admin","password":"","next":"/users"}`，成功写入会话 Cookie 并返回 `{"ok":true,"user":{…},"redirect":"/users"}`；失败 401 |
| `POST /login` | 表单登录（无 JavaScript 降级），字段 `username`、`password`、`next`，成功后 303 跳转目标页；失败回登录页并显示错误 |
| `GET /api/auth/me` | 当前登录用户（含 `role_id`、`role_name`、`permissions`），不返回密码或哈希 |
| `POST /api/auth/logout` | 退出并删除服务端会话、清除 Cookie |
| `POST /logout` | 侧栏退出表单入口，清理会话后 303 跳转 `/login` |

- 会话 Cookie 名称为 `phantom_session`，值为随机令牌，服务端仅保存其 SHA-256 摘要（`auth_sessions` 表）；Cookie 设置 `HttpOnly`、`SameSite=Lax`，HTTPS 下自动加 `Secure`，有效期 7 天；
- 密码使用 PBKDF2-HMAC-SHA256（随机 16 字节盐，260,000 次迭代）保存，接口从不返回密码或密码哈希；
- 默认 `admin` 的空密码仅在升级/首次启动时自动初始化一次，之后修改密码不会在重启时被重置；
- 重置密码、将用户改为停用或删除用户，会使其已有会话失效；管理员修改自己的密码时保留当前会话。

### 权限判定

- 登录后中间件按角色权限矩阵实时判定每个页面与 API；返回 401 时前端 `Phantom.api` 自动跳转登录页并保留 `next`；
- 只读页面/接口需要对应的 `*.view`（例如 `/ontologies`、`GET /api/ontologies` 需要 `ontology.view`），写操作需要对应的 `*.manage`；只读预览/试运行（如映射预览、规则试运行）归入查看权限；
- 左侧导航按当前角色权限过滤；用户与角色页面为只读展示时隐藏新建、编辑、删除与保存控件，直接调用越权 API 仍返回 403；
- 超级管理员拥有全部 23 项权限；本体工程师负责本体、规则、映射、数据源等建模维护；业务分析师拥有只读浏览、对话和只读 SQL 权限；
- 银行风险业务角色的权限相互独立：客户经理拥有 `risk.view` / `risk.feedback`；风控审查人员拥有 `risk.view` / `risk.review` / `risk.refresh`；科技金融中心业务管理人员拥有全部 5 项风险权限（另含 `risk.governance`）及 `rules.manage`。页面按钮与 API 使用同一权限矩阵，实时生效。

### `GET /api/permissions`

返回功能权限目录：`groups`（按工作台 / 风险监测 / 本体建模 / 数据与事实 / 系统设置分组）、`keys` 与 `total`（23 项，其中风险监测 5 项：`risk.view`、`risk.feedback`、`risk.review`、`risk.refresh`、`risk.governance`）。需要 `users.view`。

### 用户接口

| 方法与路径 | 说明 |
| --- | --- |
| `GET /api/users?q=&role_id=&status=` | 列出用户，支持按姓名/用户名/邮箱/角色名搜索，以及角色、状态（`active` / `disabled`）筛选 |
| `GET /api/users/{id}` | 用户详情（含 `role_name`） |
| `POST /api/users` | 新建用户（`users.manage`），返回 201；用户名大小写不敏感且不可重复，返回 409 |
| `PUT /api/users/{id}` | 全量更新用户（用户名、显示名称、邮箱、角色、状态；`password` 可选） |
| `PATCH /api/users/{id}` | 局部更新（`users.manage`），可只提交需要修改的字段，例如 `{"status":"disabled"}` 或 `{"password":"新密码"}` |
| `DELETE /api/users/{id}` | 删除用户并级联清理其会话，返回 `{"ok": true}` |

新建/更新请求示例：

```json
{
  "username": "zhangsan",
  "display_name": "张三",
  "email": "zhangsan@example.com",
  "role_id": "business-analyst",
  "status": "active",
  "password": "示例密码"
}
```

- `username` 2–32 个字符，不含空格、斜杠或 `@`；`display_name` 必填且不超过 40 字符；`email` 可为空；
- `role_id` 必须指向已存在角色；`status` 仅支持 `active` / `disabled`；
- `password` 最长 128 个字符，不做裁剪，可为空字符串（显式设置为空密码）；新建时不提交或更新时不提交该字段表示不设置/不修改密码。响应仅返回布尔字段 `has_password`，不会返回密码或密码哈希；
- 至少保留一名启用状态的超级管理员，停用、降级或删除最后一名启用中的超级管理员返回 400。

### 角色接口

| 方法与路径 | 说明 |
| --- | --- |
| `GET /api/roles` | 列出角色，含 `builtin`、`user_count`、`permissions` 与权限目录（`users.view`） |
| `GET /api/roles/{id}` | 角色详情（`users.view`） |
| `POST /api/roles` | 新建自定义角色（`roles.manage`），返回 201；名称大小写不敏感且不可重复，返回 409 |
| `PUT /api/roles/{id}` | 更新角色名称、描述与权限列表（`roles.manage`） |
| `PATCH /api/roles/{id}` | 局部更新角色（`roles.manage`） |
| `DELETE /api/roles/{id}` | 删除自定义角色（`roles.manage`）；内置角色或仍被用户使用的角色返回 400 |

新建/更新请求示例：

```json
{
  "name": "数据审计员",
  "description": "只读查看数据与文档",
  "permissions": ["home.view", "data.view", "data.query", "docs.view"]
}
```

- `permissions` 只能包含 `GET /api/permissions` 返回的权限键，重复项自动去重并按目录顺序保存；
- `super-admin` 必须保留全部权限，否则返回 400；内置角色不可删除；
- 删除角色前需先将仍使用该角色的用户调整到其他角色。

### 风险监测权限与角色化接口

风险监测接口在登录中间件按权限键拦截，并在服务层按角色视角限制企业数据范围：

| 方法与路径 | 所需权限 | 说明 |
| --- | --- | --- |
| `GET /api/risk/home` | `risk.view` | 当前角色专属驾驶舱：KPI、六阶卡片、`capabilities`（feedback / review / refresh / governance）与 `permissions` |
| `GET /api/risk/enterprises/{id}`、`/versions`、`/report` | `risk.view` | 企业详情、版本与研判报告；超出当前角色数据范围返回 403 |
| `POST /api/risk/tasks/{task_id}/feedback` | `risk.feedback` | 登记 W02 核查回流（weak_signal / high_signal / backup_confirmed），返回版本与复核提示 |
| `POST /api/risk/alerts/{enterprise_id}/ack` | `risk.review` | 确认已复核，清除待复核提示但保持版本与追溯指纹不变 |
| `POST /api/risk/refresh` | `risk.refresh` | 手动触发监测重算；告警 / 评估 / 判定仅在 version 变化时重新生成 |
| `GET /api/risk/governance`、`GET /risk/governance` | `risk.governance` | 管理人员名单与口径治理：50 家名单、赛道画像、边界、标准话术与 14 条规则口径 |

默认演示角色与账号：`customer-manager`（`chenjing` / `Risk@2026`，贷前 17 家）、`risk-reviewer`（`zhouyan` / `Risk@2026`，复核范围 15 家）、`business-management`（`wangmin` / `Risk@2026`，全量 50 家）。三者的权限、接口拦截与视图范围已在 `tests/test_risk_roles.py` 覆盖。
