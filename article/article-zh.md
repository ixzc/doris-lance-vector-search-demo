# Doris 4.2 × Lance：用一条 SQL 做分布式向量检索，不再需要独立向量数据库

> 十分钟可复现：`docker compose up` 之后，你就能对 2 万条新闻做语义检索——MiniLM 生成向量、Lance 格式存储建索引、Doris SQL 直接查询。完整 demo 仓库、脚本和演示视频见下文。

## 一个老问题：检索在一套系统，分析在另一套

但凡在生产里做过向量检索，这套流程你一定不陌生：向量数据库返回一批候选 ID和距离，然后应用层把这些候选搬到数据库或分析引擎里，再做标量过滤、JOIN业务表、聚合统计。两套系统、两种查询语言，中间隔着一层数据搬运——数据量越大，搬运成本越高。

Apache Doris 4.2 换了个思路：集成 **Lance**（面向多模态 AI 数据的开源列式格式），把向量检索变成 **SQL 里的一步**，和你的分析负载待在同一个引擎里。

## 4.2 带来了什么

**Lance Catalog：** 把一个 Lance warehouse——本地磁盘、`file://`、`s3://` 或 OSS——注册成 Doris 的 catalog，数据集自动映射成库表**不导入、不搬迁**，Doris 原地直读你的 Lance 数据集，同一份文件对 Lance 生态工具完全保持可用。**`vector_search()`** 直接复用Lance 里已建好的向量索引（IVF_FLAT / IVF_SQ /IVF_PQ 及其 HNSW 变体；L2、cosine、dot、hamming），返回的结果集可以立刻JOIN、过滤、分组、排序。检索参数（`nprobes`、`ef`、`refine_factor`、`use_index`）都是函数参数。**`full_text_search()`** 基于Lance 倒排索引做 BM25——支持 Match OR、Match AND，索引带词位置时支持短语查询。

**按索引段分布式执行：** Doris 按 Lance **物理索引段（index segment）** 切分任务，分发到多个 BE 并行检索；未被索引覆盖的 fragment 自动在**同一条查询里**走 flat search 兜底，最后由 Doris 做全局 Top-K 合并。两阶段延迟物化（lazy materialization）把长文本等载荷列的读取推迟到结果确定之后。

**标量过滤的位置由你控制：** `filter` + `prefilter=true` 时，标量谓词在候选选取**之前**生效——过滤后依然能拿满 Top-K。检索和过滤分属两套系统时，这个细节恰恰最容易出错。

## 适用场景

- **RAG 与知识库召回** —— 语义召回 + 元数据过滤 + 租户/权限表 JOIN，一条查询完成
- **多模态 / 物理 AI** —— 自动驾驶场景、机器人 episode：向量检索叠加时间、车型、区域过滤再聚合（官方 benchmark 就是这类负载，数字见下）
- **日志与文本检索** —— Lance FTS 倒排索引上的 BM25 + SQL 分析
- **湖仓集成** —— Lance 数据读入 Doris 内表，或与已有的 Iceberg / Paimon / Hive catalog 联合查询

## 架构

![Doris 4.2 × Lance 架构图](../assets/architecture.png)

查询链路：FE 读取 namespace 和数据集元数据（lance-core 12.0.0），按向量列和距离度量匹配索引，按物理索引段切分扫描任务；BE 通过 lance-c 调用 Lance，拿到 Arrow 数据转成 Doris block，检索结果直接进入后续的 JOIN、聚合、排序。

## 动手试试

仓库自带一份预构建的 Lance 数据集——2 万条 AG News 新闻用`all-MiniLM-L6-v2`（384 维）嵌入，带 IVF_PQ 向量索引、BTree 标量索引和倒排 FTS 索引——你查到的结果和视频里逐字节一致。（想从零重建：`docker compose --profile rebuild up dataset-builder`。）

**前置条件：** Docker + Compose v2（建议 Docker 分配 ≥8GB 内存、约 12GB 磁盘），一个 `mysql` 客户端和 python3。从零到首个结果约 10–15 分钟（镜像拉取为主）；数据集 20,000 条——验证功能与检索质量，性能数字以官方 10 亿行 benchmark 为准；零账号零费用。

```bash
# 0. 拉取 demo
git clone https://github.com/ixzc/doris-lance-vector-search-demo.git
cd doris-lance-vector-search-demo

# 1. 启动 Doris 4.2.0（FE + BE）
docker compose up -d fe be

# 2. 安装 Lance 数据集（约 30 秒：预置、已建索引）
docker compose up dataset-installer
#    （想从零重建：docker compose --profile rebuild up dataset-builder）

# 3. 把 Lance warehouse 注册成 catalog——不导入、无 ETL
mysql -h127.0.0.1 -P9030 -uroot -t < sql/01_create_catalog.sql

# 4a. 跑完整 SQL 演示
python3 demo-scripts/render_queries.py | mysql -h127.0.0.1 -P9030 -uroot -t

# 4b. ……或者打开搜索界面 http://localhost:8080
docker compose up -d demo-app
```

## 演示视频

**终端全流程** —— 注册 catalog、`vector_search()`、prefilter、`EXPLAIN`、JOIN 聚合、BM25：

<video src="../assets/terminal-demo.mp4" controls></video>

**Web 搜索界面** —— 语义搜索 + 分类预过滤 + 延迟展示：

<video src="../assets/ui-demo.mp4" controls></video>

## 关键查询参考

**语义 Top-10，一条语句：**

```sql
SELECT id, title, category, _distance
FROM vector_search(
    "table"        = "lance_demo.`default`.news",
    "column"       = "embedding",
    "query_vector" = "[0.012, -0.043, …]",   -- 384 维 MiniLM 向量
    "top_k"        = "10",
    "metric"       = "cosine"
)
ORDER BY _distance ASC;
```

**候选选取之前先过滤** —— 只在 Sci/Tech 类目内检索，依然拿满 Top-K：

```sql
… "filter" = "category = 'Sci/Tech'", "prefilter" = "true" …
```

**ANN 索引确实在干活** —— `EXPLAIN` 里直接能看到：

```
0:VLANCE_SCAN_NODE(136)
   lanceVectorIndexStatus=USED
   lanceVectorColumn=embedding
   lanceMetric=cosine
```

**检索 + 分析一条语句。** 检索结果表现得像一张表——直接 JOIN Doris 内表并聚合：

```sql
WITH candidates AS (
    SELECT id, category, _distance
    FROM vector_search( … "top_k" = "50" … )
)
SELECT d.desk, d.editor, COUNT(*) AS hits, ROUND(AVG(c._distance), 4) AS avg_dist
FROM candidates c
JOIN demo_meta.category_desk d ON d.category = c.category
GROUP BY d.desk, d.editor
ORDER BY hits DESC;
```

"stock market rally and corporate earnings" 的 Top-50 实测：42 条落在财经编辑台——检索和分布统计一次完成：

```
| desk               | editor | hits | avg_dist |
| Finance Desk       | Priya  |   42 |   1.0255 |
| International Desk | Amara  |    7 |   1.0287 |
| Technology Desk    | Kenji  |    1 |   1.0544 |
```

候选结果不再需要在应用层中转，也不再需要第二套系统。

**同一份数据集上的 BM25 全文检索：**

```sql
SELECT id, title, _score
FROM full_text_search(
    "table" = "lance_demo.`default`.news",
    "column" = "description",
    "query"  = "climate change summit",
    "top_k"  = "10"
)
ORDER BY _score DESC;
```

## 能不能扛住大规模场景？

Doris 官方在自动驾驶数据上对比了 Doris + Lance 和 Ray + pylance，数据量1 亿 / 5 亿 / 10 亿条（Top-K 20000、95% 召回率、开启缓存、单并发）：

| 查询 | Doris + Lance | Ray + pylance | 倍数 |
|---|---|---|---|
| 纯向量检索 | 0.43 s | 1.075 s | 2.50× |
| + 时间过滤 | 0.73 s | 6.044 s | 8.28× |
| + 地理过滤 | 1.19 s | 12.908 s | 10.85× |
| + 四种组合过滤 | 2.32 s | 25.228 s | 10.87× |

标量过滤选择性越强，优势越大——而这正是"检索与过滤分离"架构最疼的查询。完整测试方法与限制见官方博客[《Inside Distributed Vector Search》](https://doris.apache.org/blog/apache-doris-lance-vector-search/)。

## 限制

- **只读：** Doris 不能写、改、删 Lance 表——数据集和索引的构建维护由Lance 工具链（如 pylance）负责。
- **格式兼容性：** 数据集必须写 Lance **2.1（stable）** 存储格式——pylance默认即是；不要用 `data_storage_version="next"`。Doris 4.2.0 内嵌lance-c `a51ab47a` 与 lance-core 12.0.0，更新的写入特性可能读不了。

## 结语

Doris 4.2 真正有价值的变化不是"又多了一个向量索引"，而是把"先检索、再搬运、后分析"的流水线收敛成一条 SQL——而且跑在你自己拥有的开放文件之上。如果你的团队今天同时维护着向量数据库和 OLAP 引擎，值得花30 分钟试一下。

**Demo 仓库：** <https://github.com/ixzc/doris-lance-vector-search-demo> —— 上文全部内容：compose 编排、预置数据集、SQL 脚本、Web 界面、两条视频的自动录制脚本。Clone 下来 `docker compose up`，跑的就是视频里那一套。

*Apache Doris 4.2.0 · Lance 存储格式 2.1 · pylance 12.0.0 ·all-MiniLM-L6-v2。Lance 集成在 4.2 中为实验特性。*
