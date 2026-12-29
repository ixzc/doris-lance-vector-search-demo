# 混合检索一条 SQL 搞定：Doris 4.2 × Lance 向量 + BM25 融合排序

> 这是 Doris × Lance 系列的第 2 篇。第 1 篇讲了基础：把 Lance 数据集注册成
> Doris catalog，分别跑 `vector_search()` 和 `full_text_search()`。这篇把它俩
> 融合——RRF（Reciprocal Rank Fusion）双通道排序，一条 SQL，数据不出仓。
> 同一个 demo 仓库、同一份数据集，不用装任何新东西。

仓库：<https://github.com/ixzc/doris-lance-vector-search-demo>（第 1 篇之后 clone 过的，`git pull` 即可）

## 单通道检索的两个老问题

做过 RAG 检索的，对这两种情况应该不陌生：

- **语义检索漏掉明牌。** 用户输入产品名、工单号、精确术语，embedding 模型返回一堆话题相关、但通篇没提这个词的文档。余弦相似度不关心你的关键词。
- **关键词检索不得要领。** BM25 按词面匹配。用户用词和语料用词对不上——同义词、改写、新词——正确的文档直接零分。

标准解法是混合检索：两路都跑，融合排序。不那么标准的痛点是**在哪儿融合**。向量索引在一套系统、倒排索引在另一套系统时，融合只能发生在应用层：两次远程调用、两摞候选集搬来搬去，合并逻辑对两边的打分机制一无所知。

Doris 4.2 把两种索引放在**同一份 Lance 数据集**上，两个检索函数放进**同一个 SQL 引擎**。融合变成一次 JOIN。

## 准备：什么都不用新建

第 1 篇的 demo 数据集（2 万条 AG News 新闻）同一张表上本来就挂着两类索引：

```
| news | category_idx    | category    | BTree    |
| news | description_idx | description | Inverted |   <- BM25 通道
| news | embedding_idx   | embedding   | IVF_PQ   |   <- 向量通道
```

所以下面的演示全部是 SQL，不加任何组件。

## 演示查询："smartphone sales growth"

故意选的：语料是 2004 年前后的新闻，"smartphone" 这个词当年还没普及——典型的词汇错位场景。

**纯向量通道**：语义找对了。Top 结果全是手机市场的报道，而且没有一篇包含 "smartphone" 这个词：

```
| 6322 | Worldwide mobile phone market posts healthy gains      | 0.5534 |
| 13494| Phone sales show no sign of slowing                    | 0.7318 |
| 8256 | Nokia Raises Outlook on Global Phone Sales             | 0.7393 |
| 8997 | Nokia Says Handset Market to Slow, Share to Rise       | 0.7507 |
```

**纯 BM25 通道**：翻车。它只认 "sales growth" 的字面匹配——返回的是沃尔玛、甲骨文、联合利华：

```
| 19664| Back to School for Wal-Mart                            | 10.56  |
| 9832 | Holiday Online Sales Growth To Slow This Year          | 10.55  |
| 16850| Corning's Crystal-Clear Future                         | 10.24  |
```

真正的最佳答案（全球手机市场那条）在 BM25 的 Top-50 里**压根没出现**。

**Hybrid（RRF）融合**：两路互相兜底：

```
| 2111 | Samsung chip growth | Sci/Tech | rrf 0.02950 | vector #12 · bm25 #4  |
| 17872| Samsung Q3 sales    | Business | rrf 0.02460 | vector #17 · bm25 #26 |
| ...  |                     |          |             |                       |
| 6322 | Worldwide mobile phone market | rrf 0.01639 | vector #1  · —        |
| 19664| Wal-Mart sales      | Business | rrf 0.01639 | —          · bm25 #1  |
```

**两个通道都强**的条目冲到最前；单通道独苗也保住了，不会消失。语义通道的冠军还在榜上——只用 BM25 的话它就彻底丢了。

## 融合 SQL 本体

RRF 公式：每个文档在每个通道得分 `1 / (k + rank)`，跨通道求和。`k = 60` 是 RRF 原论文的经典常数。

```sql
WITH v AS (
    SELECT id, ROW_NUMBER() OVER (ORDER BY _distance ASC) AS v_rank
    FROM vector_search(
        "table"        = "lance_demo.`default`.news",
        "column"       = "embedding",
        "query_vector" = "[-0.028, 0.007, …]",   -- 查询文本的 384 维向量
        "top_k"        = "50",
        "metric"       = "cosine"
    )
),
t AS (
    SELECT id, ROW_NUMBER() OVER (ORDER BY _score DESC) AS t_rank
    FROM full_text_search(
        "table"  = "lance_demo.`default`.news",
        "column" = "description",
        "query"  = "smartphone sales growth",
        "top_k"  = "50"
    )
),
fused AS (
    SELECT COALESCE(v.id, t.id) AS id,
           COALESCE(1.0/(60 + v_rank), 0) + COALESCE(1.0/(60 + t_rank), 0) AS rrf,
           v_rank, t_rank
    FROM v FULL OUTER JOIN t ON v.id = t.id
)
SELECT n.id, n.title, n.category, ROUND(f.rrf, 5) AS rrf_score, f.v_rank, f.t_rank
FROM fused f
JOIN lance_demo.`default`.news n ON n.id = f.id   -- 回填标题等载荷列
ORDER BY f.rrf DESC
LIMIT 10;
```

三个值得注意的点：

1. **两个通道都是走 Lance 真实索引的 Top-K 扫描**——IVF_PQ 向量索引 +倒排 FTS 索引，按索引段分布式执行（证据见第 1 篇的 `EXPLAIN`）。
2. **融合就是一次按文档 ID 的 `FULL OUTER JOIN`**。每条命中的分通道排名（`v_rank`、`t_rank`）都在结果里——融合过程可检查，不是黑盒。
3. **回填 `title`/`category` 的 JOIN** 吃 Lance 两阶段读取的红利：载荷列只对最终 Top-K 拉取。

## 另一种情况：两个通道本来就很一致

混合检索不只是救词汇错位。像 "NASA shuttle launch" 这种实体明确的查询，两个通道本来就都找得准——这时候融合该做的是：在**两个榜单上都靠前**的文档，排得比任何单通道冠军更稳。

```
| 17610 | NASA Aims for May Space Shuttle Launch   | vector #1  · bm25 #1 |
| 488   | NASA aims to launch shuttle in March     | vector #2  · bm25 #2 |
| 3412  | NASA's Return to Flight on Track         | vector #3  · bm25 #3 |
| 6217  | Air Force says shuttle spectators at risk| vector #8  · bm25 #4 |
```

纯向量把观众风险那条排第 8，纯 BM25 排第 4，融合取折中，而且这个折中由两个榜单共同支撑。

## 质量对照：6 条固定查询的人工评价

光看精心挑选的单条案例容易自嗨，所以 demo 里固定了 6 条查询，三种模式各跑 Top-10，逐条人工标注相关性（标注规则和标签都在 `demo-scripts/recall_check.py` 里，可复验）：

| 查询 | 语义 P@10 | BM25 P@10 | 混合 P@10 |
|---|---|---|---|
| smartphone sales growth | 1.00 | 0.10 | 0.20 |
| NASA shuttle launch | 0.70 | 1.00 | 1.00 |
| stock market rally and corporate earnings | 0.90 | 1.00 | 1.00 |
| climate change summit | 0.90 | 1.00 | 1.00 |
| football championship final | 1.00 | 0.40 | 0.60 |
| hurricane damage insurance claims | 0.80 | 0.70 | 0.80 |
| **平均** | **0.88** | **0.70** | **0.77** |

这张表要读得诚实一点：

- BM25 有两个明显的塌方点——词汇错位（0.10）和词义混淆（"football final" 混入网球、高尔夫，0.40）。这两个点混合检索都把它们从悬崖边拉回来了。
- 但混合检索不是免费的午餐。"smartphone" 那条语义通道本来满分，融合后被 BM25 通道带进来的平庸项稀释到 0.20。RRF 奖励的是**两边都出现**的文档，一边满分一边缺席的文档排名会被压下去。
- 所以融合是一种对冲，不是必胜策略：它保证你不会遇到最坏情况，代价是最好情况会被打折。权重要不要向某个通道倾斜，取决于你的查询分布——这正是 SQL 写融合逻辑的好处，权重、k 值、过滤条件都是自己可控的变量。

## 加业务过滤，依然一条语句

向量通道支持 `prefilter`（候选选取**之前**先生效标量谓词，第 1 篇讲过）。它和融合可以组合：语义通道限定 `Sci/Tech`，BM25 保持全局，再融合：

```sql
-- 在 vector_search() 调用里加：
"filter" = "category = 'Sci/Tech'",
"prefilter" = "true"
```

对 "smartphone sales growth" 这么一过滤，2004 年**真的**含有"smartphone" 这个词的两篇诺基亚报道就浮上来了，和语义近邻混在一起。过滤、融合、载荷，一次往返。

## "可文档里写着 Hybrid Search: Not supported"

没错，[Lance Catalog 文档](https://doris.apache.org/docs/4.x/lakehouse/catalogs/lance-catalog/)里 hybrid search 标的是不支持。准确读法：没有一个内置的`hybrid_search()` 函数替你决定融合策略。4.2 给的是两个可组合的 SQL 表函数原语，SQL 本身就是融合层。今天写 RRF，明天换加权打分（`0.7 * (1 - _distance) + 0.3 * 归一化BM25`），通道各自加过滤、各自调 `top_k`，都在你的 SQL 里，不用等引擎内置。

## 动手试试

前置条件和第 1 篇相同（Docker ≥8GB 内存、mysql 客户端、python3）；已跑过第 1 篇的话，增量只有一条 SQL 文件，几分钟内跑完；零账号零费用。

```bash
git clone https://github.com/ixzc/doris-lance-vector-search-demo.git   # 或 git pull
cd doris-lance-vector-search-demo
docker compose up -d fe be
docker compose up dataset-installer        # 预置数据集，约 30 秒
mysql -h127.0.0.1 -P9030 -uroot -t < sql/01_create_catalog.sql
python3 demo-scripts/render_queries.py sql/03_hybrid_search.sql | mysql -h127.0.0.1 -P9030 -uroot -t
```

Web 界面（`docker compose up -d demo-app` 后访问 http://localhost:8080 ）在 Semantic / BM25 旁边新增了 **Hybrid** 开关——每条结果会标出它来自哪个通道、各排第几：

<video src="../assets/hybrid-demo.mp4" controls></video>

## 结语

混合检索以前是个集成工程：两套引擎、两套 API，融合逻辑写在应用层，两边打分的口径只有写代码的人自己清楚。在 Doris 4.2 × Lance 上，它是一个 `WITH` 子句。RRF 本身只是几行算术，真正省事的地方在于两个索引长在同一份文件上、同一个引擎里、同一个 `ORDER BY` 后面。

*Apache Doris 4.2.0 · Lance 存储格式 2.1 · pylance 12.0.0 ·all-MiniLM-L6-v2 · RRF k=60。Lance 集成在 4.2 中为实验特性。
第 1 篇：[《Doris 4.2 × Lance：用一条 SQL 做分布式向量检索》](./article-zh.md)。*
