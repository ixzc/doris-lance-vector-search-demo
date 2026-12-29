# Demo 场景描述文档：Lance Catalog + Vector Search（含 Hybrid Search）

> 按 demo 规范 §7 模板填写。仓库：https://github.com/ixzc/doris-lance-vector-search-demo

## 负责人和版本

- 维护人：@Darren
- 目标版本：Apache Doris 4.2.0（fe/be 官方镜像固定标签）；Lance 存储格式 2.1；pylance 12.0.0
- 最后验证日期：2026-12-30
- 关联文章：《Doris 4.2 × Lance：用一条 SQL 做分布式向量检索》（中文 / EN）；系列第 2 篇《混合检索一条 SQL 搞定》（中文 / EN）
- 对应规划表：4.2 feature demo → Lance Catalog + Vector Search；User Cases → Hybrid Search（商品、文档、向量 / BM25、向量检索、RRF / AI、RAG、搜索）

## 企业问题

**一句话**：AI 应用/数据团队在 PB 级多模态数据湖与千万级文档库并存的约束下，检索（向量/BM25）和分析（过滤、JOIN、聚合）分散在向量数据库与 OLAP 两套系统，候选结果跨系统搬运、过滤后 Top-K 拿不满、融合排序只能在应用层维护；使用 Doris 4.2 Lance Catalog + vector_search/full_text_search 后，检索与分析在一条 SQL 内完成，读者可通过三条可复验的查询结果判断问题得到解决。

**现实依据**：
- Doris 4.2.0 发版说明（2026-12）：自动驾驶与具身智能客户已将多模态数据从专用向量库迁往向量数据湖，需要业务过滤 + 向量检索 + 聚合的即席组合查询。
- 官方博客《Apache Doris and Lance: Inside Distributed Vector Search》（2026-10-15）：10 亿行规模 Doris+Lance vs Ray+pylance，4 组合过滤 2.32s vs 25.228s。
- 检索质量痛点（语义漏关键词 / 关键词漏语义）为 RAG 工程共识，官方另有 Lance Hybrid Search 最佳实践文档支撑融合路径。

**企业约束**：数据不出仓（Lance 文件原地直读、对 Lance 生态保持可用）；检索质量可度量（固定查询集 + 人工标注）；检索与分析混合负载（检索结果直接 JOIN 维度表聚合）。

**非模板场景**：内容为真实 AG News 新闻检索（语义搜索/RAG 召回场景），不是合成订单；检索质量案例（"smartphone sales growth" 词汇错位）由真实语料年代特征自然产生。

## 核心结论（读者验证什么）

1. `CREATE CATALOG` 后无需导入即可查询 Lance 数据集；`EXPLAIN` 中可见 `lanceVectorIndexStatus=USED`。
2. `vector_search` + `prefilter` 在过滤子集内拿满 Top-K（对比无 prefilter 的候选丢弃）。
3. 检索结果可直接 JOIN Doris 内表做聚合（"market" 查询 Top-50 → Finance Desk 42/50）。
4. `full_text_search` BM25 + 短语查询可用；向量 + BM25 可用 RRF 在一条 SQL 内融合，每条命中可见分通道排名。
5. 搜索质量可对照：6 条固定查询 × 3 种模式，人工标注 P@10（semantic 0.88 / bm25 0.70 / hybrid 0.77），且能看到 BM25 在词汇错位查询上的失败样本。

**判定标准**：读者重跑编号 SQL 得到与文章/视频逐字节一致的结果（预置黄金数据集保证）；修改查询类目/查询文本/top_k 后结果变化可解释。

## 路径与资源

| 路径 | 支持范围 | 规格 | 依赖 | 费用 |
|---|---|---|---|---|
| Run with Apache Doris Docker | 完整体验（本 demo 唯一路径） | Docker ≥8GB 内存、~12GB 磁盘；已验证 Apple Silicon（M 系，8GB/4CPU）；x86_64 未验证 | Docker + Compose v2、mysql 客户端、python3 | $0 |
| Try on VeloDB Cloud | 不提供（说明见下） | — | — | — |

Cloud 路径说明：本 demo 固定使用 Apache Doris 4.2.0 官方镜像自建；catalog/查询 SQL 在任何 Doris 4.2+ 部署通用。待 VeloDB Cloud 上线 4.2 后可平移为 Cloud 路径，届时补充创建集群与预置数据章节。

## 数据

- 来源与许可：Hugging Face `fancyzhx/ag_news` train split（研究用途可分发），seed=42 抽 20,000 条。
- 规模：20,000 文档 + 384 维 MiniLM 向量。**档位声明**：低于规范 Docker 档千万行——本 demo 验证功能与搜索质量（人眼可判 Top-10），性能结论以官方 10 亿行 benchmark 为准，不做小样本提速宣称。
- 分布：保留 AG News 原始四类分布（World/Sports/Business/Sci-Tech 近似均衡）与真实文本噪声（HTML 实体、通讯社抬头）。
- 包与校验：`news.lance.tar.gz` 68MB（Lance 2.1 + IVF_PQ + BTree + FTS），SHA-256 `531317c0e6c2e3229de0a45da593ab99abeb9616661afa2cf495c5c513e29092`，随 Release v1.0.0 分发。
- 确定性：embedding 生成固定种子+单线程；重建路径 `docker compose --profile rebuild up dataset-builder`（~15 分钟）。

## 体验过程

- 入口：文章 CTA → 仓库 README → `./quickstart.sh`（幂等，可重复执行不重复灌数）。
- 默认参数已填好；可修改条件：查询文本、类目 chip、top_k、RRF k（API 参数 rrf_k）。
- 预期结果：README「Before you start」与文章中的结果表逐字节一致。
- 重置：`docker compose down -v`（只删本 demo 容器与数据卷）。

## 验证计划

- 基线/对照：向量 vs BM25 vs RRF 三模式同查询对照（功能类，不涉提速宣称）。
- 质量度量：6 固定查询，人工标注（标注人 @Darren，2026-12-30，规则见 `demo-scripts/recall_check.py`），Precision@10。
- 不适用项：性能/延迟结论（小样本）——引用官方 benchmark 并注明其测试条件；Cloud 路径（未上线）。

## 实测记录

机器：M 系 MacBook，Docker Desktop 8GB/4CPU，2026-12-30。

| 项目 | 实测 |
|---|---|
| 拉取 fe-4.2.0(2.5GB)+be-4.2.0(7.4GB) | ~4–8 min（一次性，~50Mbps） |
| 数据集安装（alpine 8MB + 68MB tarball + 解压） | ~30s（一次性） |
| FE/BE 启动至 healthy | ~15–30s |
| demo-app 镜像构建（CPU torch + 模型） | ~5–10 min（一次性） |
| 单条演示查询（热） | 40–130ms |
| 从零到首个结果（SQL 路径） | ~10–15 min（镜像拉取为主） |
| P@10 对照（6 查询 × 3 模式） | semantic 0.88 / bm25 0.70 / hybrid 0.77，逐查询明细见 README |
| 资源 | Docker 8GB/4CPU 稳定运行；4GB 时 FE 曾被 OOMKill（排障表已记录） |

## 发布入口

- 文章 CTA：仓库 README（含 Before you start 首屏表）
- 体验文档：README + quickstart.sh + sql/01–03 编号脚本
- UI：`docker compose up -d demo-app`（Semantic/BM25/Hybrid 三模式 + 通道徽章 + View SQL）
- 反馈：GitHub Issues
