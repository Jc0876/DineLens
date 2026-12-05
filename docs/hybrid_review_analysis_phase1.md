# Hybrid Review Analysis 第一阶段实现

实施日期为 2026 年 11 月 15 日，时区为 America/Los_Angeles，开发基于 `feature/yangyi` 的 `912da2f`。

## 已接入的能力

| 文件 | 功能 |
| --- | --- |
| `backend/review_signals.py` | 谐音与拆分邀约候选、否定范围、反讽候选、合作披露和一般邀请，输出规范文本的位置引用 |
| `backend/review_similarity.py` | 规范文本分组、字符 3-gram Jaccard、可选向量余弦、完整连接约束分组、相反情感提示保护和资源上限 |
| `backend/review_anomalies.py` | 评分分布与集中程度、滚动日期窗口、来源作者 ID 聚合、相似组交集及数据覆盖说明 |
| `backend/analysis.py` | 来源隔离和身份去重后调用上述模块，私有报告新增 `hybrid_analysis` |
| `backend/local_model.py` | 在现有 Ollama 客户端增加批量 `/api/embed` 调用 |
| `backend/manage.py` | 现有 analyse 命令增加显式的 `--embedding-model` 选项 |

文本检测使用单独的紧凑视图处理零宽字符、拆分及常见变体，所有 start/end 仍指向 `normalized_text` 的规范文本。结果保存代码、数值和引用位置。

合作标签包含 `self_reported_commercial`、`invitation_mention`、`mentioned_unverified` 和 `not_observed`。它们记录文字表达，合作付款和账号真实性的核验依赖外部证据。

相似度分组要求新成员与组内所有成员达到阈值，防止相似链条扩大分组。短文本精确匹配以 informational_only 单列，给出相反情感提示的近似对单列计数。默认候选阈值为字符 0.80、向量 0.90，最短文本 20 字，成对比较上限 200 条。这些参数用于工程候选，业务有效性仍需独立标注校准。

## 与组员接口的对齐

| 接口 | 接入方式 |
| --- | --- |
| `HybridAssessor.__call__(text)` | 普通 callable 按现有字符串接口执行，复用其规则、开关和任务级熔断 |
| 可选 `assess(text, context=...)` | AnalysisEngine 会将当前 review_id、文本信号和相关组引用传入提供该方法的实现，契约测试覆盖这一交接 |
| `configured_engine(settings)` | 现有工厂构造的 AnalysisEngine 自动生成观察结果 |
| `configured_analyser(settings)` | 后续任务采用 Settings 的当前模型开关，契约测试覆盖开关更新 |
| `Settings.as_dict()`、`llm_url` 等属性 | 复用现有三个配置字段，CLI 向量调用使用同一模型服务地址 |

本次源代码改动集中在 analysis、local_model、manage 和新增算法、测试文件。共享的 screening、pipeline、settings 通过上述接口参与运行。

第一阶段为 `mode=observe`。文本特征和组统计输出复核候选，自动内容决策由现有 assessor 返回。组员当前的 HybridAssessor 通过 `__call__` 执行，扩大模型路由可以在其接入可选 assess 接口后联调。新的评分资格、管理面板配置和风险展示按照方案的后续阶段协作。

## 数据契约

独立调用相似度和异常函数时，输入为单个来源、单个分店、身份去重后的评论列表，每项具有非空字符串 `review_id`、`source`、`poi_id` 和规范文本 `content`。评分、日期、raw 和来源作者 ID 为可选输入。AnalysisEngine 负责准备该输入，调用者也可以按同一契约提供数据。

```python
from backend.review_signals import detect_text_signals
from backend.review_similarity import analyse_similarity
from backend.review_anomalies import analyse_anomalies

signals = detect_text_signals("环境很好,加薇写评有礼。")
similarity = analyse_similarity(canonical_reviews)
patterns = analyse_anomalies(canonical_reviews, similarity_groups=similarity["groups"])
```

`hybrid_analysis` 提供以下部分。

- review_signals 和 semantic_review_candidates 用于后续语义路由。
- similarity 包含组引用、比较数量、参数和向量可用状态。
- anomalies 包含筛查前的唯一评论总体、有效数字评分、日期和作者 ID 覆盖。
- runtime、versions 和 analysis_seconds 用于追踪接口与实现版本。

观察总体和主评分总体分别列出。日期默认按现有解析器的 UTC 解释计算，并附发布语义、采集覆盖和时区假设。`timezone_confirmed=True` 表示来源负责人已确认这一解析方式，或输入已经规范到 UTC。历史比较的启用需要可比历史数据。

私有 API 会存储和返回新增对象。现有分享白名单提供既定公开字段。观察对象使用位置引用，原文解析和展示按证据保留政策交接。

## 运行

使用现有 JSONL 输入进行字符与批次分析。

```powershell
python -m backend.manage analyse reviews.jsonl --source amap --poi-id B023B09325 --store 楼外楼 --city 杭州 --output report.json
```

显式启用向量模型时，Ollama 服务需要已安装支持 embedding 的模型，例如 bge-m3。

```powershell
$env:DINELENS_OLLAMA_URL='http://127.0.0.1:11435'
python -m backend.manage analyse reviews.jsonl --source amap --poi-id B023B09325 --store 楼外楼 --city 杭州 --embedding-model bge-m3 --output report.json
```

该选项显式开启向量请求，生成式筛查仍使用 Settings.llm_enabled。若本机已经保存 settings.json，以现有 Settings 的文件优先规则解析 URL。向量请求超时为 15 秒，错误、数量和维度异常在观察结果中返回不可用状态。AnalysisEngine 也支持注入 `embedding_provider(texts)`、`embedding_model` 和可选的 `review_analysis_policy`，配置在调用模型前校验。

## 测试

新增四个测试文件。

- `test_review_signals.py` 覆盖变体、原文位置、否定、反讽及普通评论和邀请。
- `test_review_similarity.py` 覆盖分组、短评、相反情感、链式情况、输入顺序、向量错误和取消。
- `test_review_anomalies.py` 覆盖评分、日期、来源 ID、窗口、缺失值及历史依赖。
- `test_hybrid_contracts.py` 覆盖 callable/context、Settings、任务入口、CLI、模型客户端、报告持久化和私有/分享权限。

```powershell
python -m pytest backend/test_review_signals.py backend/test_review_similarity.py backend/test_review_anomalies.py backend/test_hybrid_contracts.py -q
```

浏览器和真实模型测试沿用现有开关。真实向量测试增加独立开关。

```powershell
$env:DINELENS_EMBEDDING_TESTS='1'
$env:DINELENS_EMBEDDING_MODEL='bge-m3'
$env:DINELENS_OLLAMA_URL='http://127.0.0.1:11435'
python -m pytest backend/test_hybrid_contracts.py -q
```

测试及本机旧采集批次的聚合结果记录在 `docs/validation/hybrid_phase1_results.json`。构造样本验证算法与接口行为，相似度有效性、反讽识别率和商业内容误排率需要独立业务标签。

## 实测记录

- 完整运行通过 95 项测试及 10 个子测试，包含原有浏览器流程、Qwen2.5 3B 和新增的 bge-m3 真实模型测试。JUnit 记录共 105 个通过案例，有一条上游 Starlette 弃用提示。
- 读取本机已有采集检查点的 200 条记录，去重后为 199 条。通过正式 analyse CLI 对其中 193 条符合长度条件的文本生成 1024 维向量，得到 3 个语义相似候选组，共有 11 条评论带文本或分组复核线索。
- 批次内有 130 条合法数字评分，现有筛查策略保留的评分数为 102。观察结果同时记录筛查前总体和主报告的资格数量。
- 时间统计带采集覆盖、发布语义和时区限制。来源账号统计只输出批次聚合信息。
- 模型运行使用项目目录中的 Ollama 和 localhost:11435。bge-m3 权重从官方注册表获取并校验 SHA256，模型摘要保存在验证记录中。

这些相似组属于待人工复核的候选，独立标注完成后再评价检测质量和阈值。
