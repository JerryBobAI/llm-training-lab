# Airbnb LoRA 路线图备忘（2026-11-30 凌晨全量更新）

> 目标岗位：Airbnb MLE, Assistance Engineering（中国区在招）。本文是 LoRA 矩阵总账。
> 昨晚执行结果：六候选全部跑完，两个成功 LoRA（安抚/guardrail）、一个对照实验（ICA vs flat）、两个失败实验（30M 政策注入/DPO）。

## 一、数据资产（全部原始层永久保留）

| 层 | 目录 | 原始层 | 加工层 |
|---|---|---|---|
| 客服知识 | `airbnb_help/` | 990 篇 md | `sft_qa.jsonl` 5349 条 flat QA + `sft_qa_ica.jsonl` 3755 条 ICA QA + `raw_ica/` 977 个 ICA 结构 |
| 真实对话 | `airbnb_x/` | 30 页 @AirbnbHelp | 510 对话 `sft_x.jsonl` + `sft_guardrail.jsonl` 120 对 + `dialogs_clean.jsonl` |
| 企业知识 | `airbnb_jobs/` | 200 JD JSON | 5 个目标 JD 干净 md |
| 技术博客 | `airbnb_tech/` | 50 篇 md | 266 条中文工程 QA |
| 论文 | `airbnb_papers/` | ICA 论文全文（arXiv 2510.10331） | `ica_paper.txt` |

## 二、六个候选的最终状态

| # | 候选 | 状态 | 关键结果 |
|---|---|---|---|
| 1 | ICA 复现 | ✅ 完成含 A/B 对照 | ICA 转换 977/990、合成 3755 QA、Qwen3 3000 步；**flat 整体优于 ICA（SFT 路线）**；反向洞察见下 |
| 2 | 多 LoRA 编排 | ✅ 端到端全通 | `~/Projects/mlx-lab/orchestrator.py`：规则路由→按需挂载，政策/安抚/guardrail 三路全部正确命中 |
| 3 | 客服域 DPO | ✅ 30M 全败 → Qwen 翻盘 | 30M 三档 lr 全灭（rejected 是胡话没信号）；Qwen + 手写 DPO 循环（`dpo_train.py`，mlx-lm 原生无 DPO）：rejected=安抚腔+幻觉混合，**偏好准确率 53%→97%、margin +150→+310**，200 步 88s；DPO 改口径（复读消除/幻觉尾巴消失/结构变好）不改事实精度。30M 版 `dpo_airbnb_cs_512.pth` 留作标本 |
| 4 | Guardrail LoRA | ✅ 完美泛化 | 120 对（12 场景，X 真实拒答做种子）；隐私→引导报警、威胁→不承诺+正规流程、站外交易→拒绝核实 |
| 5 | 飞轮叙事 | ✅ 并入安抚 LoRA | 安抚 LoRA 本身就是飞轮产物：X 官方回复=agent 修订信号（Agent-in-the-Loop 论文思想） |
| 6 | ICA-RAG | ✅ demo 通过 | `rag_ica.py`：BM25 检索 977 ICA→prompt 注入，回答带结构化行动指引且不编造 |

**候选 1 的反向洞察（面试金句）**：论文里 ICA 是 KBQA 检索层用法（prompt 注入），不是 SFT 权重注入。我们把 ICA 转成训练数据的实验恰好反向证明了 Airbnb 为什么选 ICA+RAG 路线：SFT 灌长结构化知识效率低于检索。flat LoRA vs ICA LoRA vs ICA-RAG 三形态对照是完整的故事。

## 三、MLX 线（Qwen3-0.6B-4bit）资产表

`~/Projects/mlx-lab/`：

| Adapter | 数据 | 步数 | 状态 |
|---|---|---|---|
| `adapters/` | flat QA 5349 | 3000 | ✅ 政策影子（非歧视政策正确、30/10 天取消细节） |
| `adapters_ica/` | ICA QA 3755 | 3000 | ✅ 已评（Q1 条件分支思维但整体弱于 flat） |
| `adapters_x/` | 安抚 510 对话 | 2000 | ✅ 英文咆哮→DM 话术+共情开场（泛化成功） |
| `adapters_gr/` | guardrail 120 对 | 1500 | ✅ 三类越界全正确拦截（完美泛化） |
| `adapters_dpo/` | DPO 对 300（chosen=官方答案，rejected=安抚腔+幻觉混合） | 200 | ✅ 手写循环训练；acc 53%→97%；底座=flat fuse 后 `models/qwen-cs-flat/` |

评测报告：`mlx_eval.json`（flat）、`mlx_eval_ab.json`（flat vs ICA）、`mlx_eval_skill.json`（x/gr）、`orchestrator_demo.json`（编排）、`mlx_eval_dpo.json`（DPO 前后对照）、`dpo_margin.json`（偏好位移量化）。

## 四、minimind 教学线（30M）实验记录

| 实验 | 结果 | 面试叙事 |
|---|---|---|
| 全量政策 rank16×6轮 | ❌ 只学语气不学知识 | 风格是低维统计模式，知识需要先验 |
| 全量政策 rank64×6轮 | ❌ 同上 | 排除 rank 容量假设 |
| 窄域退款 835 条 rank64×8轮 | ❌ 答非所问 | **结论：从零预训练的 30M 无政策概念先验，LoRA 是微调不是注入**；Qwen3 能出影子印证这点 |
| DPO lr 4e-8 | ❌ 无变化 | 30M 全参 lr 敏感区间窄 |
| DPO lr 1e-6 | ❌ 遗忘复读 identity | rejected（胡言乱语）质量差是根因——DPO 对 rejected 质量敏感 |
| DPO lr 1e-7 | ❌ 同复读 | 30M 概率地形太浅：DPO 把概率从胡话推开就滑进 SFT 高频模板；dpo_loss 0.13-0.17 印证 rejected 信号弱 |

冒烟工具：`smoke_policy_lora.py --adapter X --rank N`（CPU 基座 vs 挂载同 5 问）。

## 五、关键坑册

- **deepseek 限流**：两任务并发（4+12 路）会撞限流全体挂起；降 WORKERS=2 + 冷却 2 分钟恢复；长文章 max_tokens 1500 会 JSON 截断（13 篇顽固失败放弃，977/990=98.7% 可接受）
- **train_lora.py data_path 必须绝对路径**（HF datasets 按 cwd 解析）
- **sleep 轮询超时**：Bash 默认 timeout 120s，sleep 长轮询必须带 timeout 参数
- **编排路由器**：MLX 按需 load adapter（~2s/次）demo 可接受；生产应多 adapter 常驻
- BM25 中文单字切分够用（ICA 知识检索命中准确）
- **手写 DPO 三坑（mlx 0.32.2 实测）**：①没有 `mx.log_softmax`/`mx.log_sigmoid`→`logits - logsumexp`、`logaddexp(0,-x)` 手写；②`LoRALinear.unfreeze()` 递归连带内部量化层→`QuantizedMatmul::vjp` 炸，须重新 freeze 内部 linear（freeze 语义递归是根因）；③保存 adapter 只能含 `.lora_` key（norm 层混进去会被 load_adapters 拒载）；④优化器在 `mlx.optimizers.Adam`（类名大写）
- **DPO 数据设计**：rejected 双源混合（安抚 LoRA 太极 + 底座幻觉）防模型学「别回英文」表层捷径；SFT 辅助项 0.1·NLL(chosen) 防漂移；ref logp 全量预缓存（300 条 6s）
- **fuse 一条命令**：`mlx_lm fuse --model X --adapter-path adapters --save-path models/qwen-cs-flat`（SFT→DPO 管线衔接）

## 六、面试事实弹药（不变，见上版）

- 团队 6 篇论文（Agent-in-the-Loop / Incremental Summarization / ICA / Portable Skills RAG / Monolithic→Orchestration / Predicting Support Needs）
- 业务数字：AI 解决 ~40-45% 请求不转人工、成本降 17%
- JD 词表全覆盖状态：SFT✅ RL✅(30M 失败→Qwen 翻盘+手写循环) Distillation✅ RAG✅ eval✅ guardrail✅ Agentic✅ feedback-based✅(安抚飞轮)

## 七、下一步候选

- [x] 指挥台 tab3 加 MLX 对照卡（六候选全景+adapter 战绩+DPO 数字卡，/api/mlx_night 聚合端点）
- [x] DPO 域对齐在 MLX 线重试（rejected 用安抚 LoRA+幻觉混合；acc 53%→97%）
- [x] flat LoRA vs ICA-RAG 量化对照（30 题考卷+deepseek judge）：**0.43 vs 0.43 平手**——0.6B 上两条路都到不了可用精度（flat 编 UI 细节、rag 读不懂检索进来的 ICA）；judge 抽查判定准确。**基座升级后同卷重跑是「规模 vs 路线」二维实验的面试大素材**；报告 `rag_vs_lora_report.json`
- [x] identity LoRA 挂载无效根因（logits 探针 `probe_mount.py`）：**挂载一直生效**（vs base Δlogits=0.52，与 merge 数学等价 Δ=0.003）；当时被采样随机性（temp 0.85 + 随机种子）淹没 + 预期偏差误判。**教训：验证 adapter 生效必须 logits 级对比，采样文本不可靠**

## 八、基座升级：Qwen3-4B 首轮结果（2026-11-30）

- 机器：M5 Pro **64GB** 统一内存；**Qwen3-4B MLX 4bit（2.26GB）**已下载（8 段并发 curl 直拉 hf-mirror 4.9MB/s；`hf` CLI 入口改名坑：venv 里没有 `huggingface-cli` 只有 `hf`）
- 政策 flat SFT：同 5082 条、同参数（rank8/scale20/16层/batch4/lr1e-4），仅基座换 4B——1500 步 ~25 分钟，loss 5.585→1.371，~950 tok/s。adapter `adapters_4b/`
- **30 题考卷同卷重考：flat 0.63 vs rag 0.63（双双 +0.20，仍平手）**——但平手结构大有乾坤，且随即被检索层实验打破：

### 「规模 × 检索质量」四行矩阵（2026-11-30 收官，面试黄金叙事）

| 配置 | 检索命中率 | flat | rag | 结论 |
|---|---|---|---|---|
| 0.6B + BM25 top2 | 30% | 0.43 | 0.43 | 双弱：末端读不懂检索结果 |
| 4B + BM25 top2 | 30% | 0.63 | 0.63 | 平手假象：瓶颈移到检索层（`bench_retrieval.py` 量化） |
| 4B + BM25 top4 | 47% | 0.60 | 0.87 | 扩窗口即分离：命中 47%，rag full 2→8 |
| 4B + **向量 top4**（bge-small-zh ONNX） | **73%** | 0.60 | **1.10** | **检索质量-答题分因果链闭合**：zero 12→5，partial 17 |
| 4B + 向量 top6 | 80% | 0.60 | **1.23** | 单调到头：zero 卡 5 题（知识不在 KB/题目歧义的硬核残余） |

- **4B DPO 收官（升级矩阵第三项）**：`models/qwen4b-cs-flat`（fuse）+ `dpo_pairs.jsonl` 复用 0.6B 轮 300 对 → `adapters_dpo_4b` 200 步 283s（224 tensors 纯 LoRA）；**偏好准确率 90%→100%、margin +232.6→+422.7（delta +190）**；同题对照=口径更细结构更贴官方（税费/其他费用分讲），事实精度仍需检索兜底——「SFT 管知识形状、DPO 管说话方式」在 4B 上复现。**规模结论：底座越强偏好基线越高（0.6B ref 53% → 4B ref 90%），DPO 啃最后硬骨头**；产物 `dpo_margin_4b.json`、`mlx_eval_dpo_4b.json`
- 脚本全参数化（env）：dpo_train.py（DPO_MODEL/DPO_OUT）、eval_dpo_margin.py（+DPO_MARGIN_OUT）、eval_mlx_dpo.py（+DPO_EVAL_OUT）——0.6B/4B 两代复用同套代码

- **命中率与答题分单调同步**：30%→47%→73% 对应 rag 0.63→0.87→1.10；flat 恒定 ~0.6 不动（rank8 LoRA 的容量天花板）——**RAG vs 权重注入不是二选一，是检索质量 × 模型能力的乘积**；Airbnb 论文「RAG 占优」前提=生产级检索器
- 向量检索实现零 torch 依赖：`Xenova/bge-small-zh-v1.5` ONNX（95MB）+ onnxruntime + transformers tokenizer（CLS pooling + L2 norm + query 加检索指令前缀）；KB 977 篇嵌入一次缓存 `vec_kb.npy`；**977 篇规模根本不需要 FAISS**（numpy 矩阵乘即完整向量检索）
- judge 复现性验证：flat 同答案两轮独立判卷 0.60/0.60 一致
- 向量 vs BM25 命中率（同协议 judge）：top2 **67% vs 30%**、top4 **73% vs 47%**、top6 **80% vs 57%**——`vec_top2` 已超 `BM25_top6`
- flat 赢的题=泛化方向题（LoRA 保底 1 分）；rag 赢的题=地名/数字细节题（检索命中即满分）——互有胜负抵消造成 top2 轮「平手」假象
- 报告：`rag_vs_lora_report_4b.json`（BM25 top2）、`rag_vs_lora_report_4b_top4.json`（BM25 top4）、`rag_vs_lora_report_4b_vec4.json`（向量 top4）、`retrieval_bench.json`+`vec_bench.json`（命中率）；0.6B 保留为「想法验证层」
- top2 轮平手的结构（细节）：rag 赢的 6 题全是 flat 0 vs rag 2（地名/数字细节题，检索命中即满分）；flat 赢的 10 题多数 1 vs 0（BM25 检索偏了答非所问，flat 泛化保底 1 分）——互有胜负抵消造成「平手」假象
- [x] ICA-RAG 对比编排器 policy 路由（检索 vs 权重的准确率对照，可量化）——**口径已钉死**：30 题逐题跑 classify 全部落 policy（guardrail/empathy 正则零命中），编排器在知识考卷上退化为 policy 直答，quiz flat 赛道就是编排器口径的端到端行为；量化答案 = flat 0.60 vs rag 1.27（hybrid top4）
- [x] rag 残余 zero（top4 向量 27% 未命中+读偏）：**hybrid 检索（向量+BM25 RRF 融合）收官（2026-11-30 深夜）**——bench_hybrid.py：命中率 top4 73%→**83%**、top6 80%→**87%**（头部 top2 67% 不受损）；quiz_hybrid.py 同卷重考：**rag 1.27 全线新高**（超向量 top6 的 1.23 且窗口更省），zero 5→4 题。检索漏网的 zero 题全是「变更/异常场景」类（照片不符退全款/身份变更/银行卡注销），BM25 按字面词捞到向量漏掉的文章——两路互补，RRF 无需调参白捡 10 个点。单调曲线四点定稿：命中率 30%→47%→73%→83% ↔ rag 0.63→0.87→1.10→1.27。残余 zero 4 题判定为 KB 硬缺，检索修复到此为止
- 报告：`hybrid_bench.json`（命中率）、`rag_vs_lora_report_4b_hybrid.json`（判分）；`bench_hybrid.py`/`quiz_hybrid.py` 在 ~/Projects/mlx-lab
- [x] **judge 校准实验（2026-12-01，篇 6 地基）**：60 份判分（30 题 × flat/rag，hybrid 主线）双盲复判——seed=42 打乱、隐藏赛道与 judge 分、人工按同一 rubric（judge_quiz.py SYS 原文）独立标注后揭晓对照。**结果：完全一致 85%（51/60）、±1 档内 100%、Cohen's kappa 0.766（substantial 档）、宽严中性（人工均值 0.95 vs judge 0.93）**；分赛道 flat 87% / rag 83% 无偏科。9 条分歧双向散布（judge 偏严 5 / 偏宽 4），两种可命名偏差：**严格扩展症**（答案含 REF 外合理内容即扣档，4 例）与**核心豁免症**（核心对就放过边缘瑕疵含日期小错，4 例）。对标篇 5 引用的 DoorDash judge 校准——别人的 7 步校准流程，我们用 60 份双盲对照跑出了自己的 kappa。报告：`~/Projects/mlx-lab/judge_calibration_report.json`（含 60 行逐条对照+归因）
- [x] **评测集分层 + exit criteria（2026-12-01，篇 6 第二块；同日修正分层标注 bug）**：30 题按考察的系统能力分四层——**D 细节精确 7 题（地名/费率，检索最敏感）基线 rag 1.29（flat 0.71，检索增益最大）/ P 操作路径 12 题基线 1.33 全场最稳（步骤文本结构化度高）/ C 政策条件 7 题基线 1.43（模型推理参与多，检索增益相对小）/ H 硬缺残余 4 题基线 0.75 垫底（KB 没有的变更异常场景）**。**修正记录**：初版 layer_of 真实标注仅 19 题，11 题靠 eval_gate.py 的 get 默认值兜底成 C 层（假分布 C11），其中 3 题实为 P；修正后重算基线。教训：**闸门的分类层必须真覆盖，兜底默认值会造出看起来合理的假分布**。闸门脚本 `eval_gate.py`+配置 `eval_gate.json`：容差=0.34 分（校准实验联动——judge ±1 档噪声带，跌破基线超噪声带才算真回归）；zero 新增=结构性红线不受噪声带保护；flat 另设兜底线（无检索体验）。双向自验：基线全 PASS/GREEN；P 层模拟退化两题 2→0 立即 FAIL/RED。分层读数本身有信息量：**「检索质量×模型能力」乘积在层粒度可分解——D 层吃检索因子最多，C 层吃模型因子最多**

## 九、系列文章《上手 MLE》写作线（jerrybobai.github.io）

- 篇 1《从零训个 30M 的小模型》：已发布（2026-11-30，commit `13b7952`，`src/content/blog/hands-on-mle-01.md`）——含三连败+DPO 全败+「你可能会问」三连（数据量/SFT 拖累/alpha）+对齐范式地基（预训练见过好坏≠偏向好）+手绘封面+turntable hairline 图标
- 篇 2《换上真模型，把客服能力训齐》：已发布（2026-11-30，commit `b624562`，`src/content/blog/hands-on-mle-02.md`）——评测先行（考卷+judge 图解）+三 LoRA（政策/安抚/护栏）+ICA 反证 RAG+编排器+DPO 翻盘（53%→97%）。AI 参与口径按用户裁决如实：代码与调试 AI 闭环、人 owner+复盘；伪代码+天平图=复盘产物。SFT/LoRA/对齐三概念的两维度澄清在审稿问答中完成，未入文
- [x] **知识新鲜度衰减（2026-12-01，篇 6 第三块）**：注入静默过期版 KB 文档（改数字、无版本标记：佛蒙特 9%→11%+伯灵顿 2-9%→4-12%、缅因 9%→10.5%、布雷肯里奇执照费 75-175→90-210 美元），重算 3 行 bge 嵌入，D 层 6 题重跑（处理组 3 题/对照组 3 题）。**读数：处理组 1.33→0.67，对照组 1.33→1.33 纹丝不动**。核心发现：①失败模式质变——judge 归因从基线的「要点遗漏」变成「税率 4%-12% 与标准答案不符，事实错误」，模型答案原文带「根据 ICA 2334」出处引用——**过期知识让失败从「检索不到→建议联系人工」（安全失败）变成「检索到了→自信输出错数字」（不安全失败）**；②检索层对过期文档零感知（向量/BM25 照常命中第一名）：新鲜度是内容治理问题，检索架构解决不了，需要 KB 版本标记/生效日期进入检索协议；③反例信息：布雷肯里奇题持平（基线就只答了管理费），过期数字的伤害需要模型真的消费到它。工程坑：首跑阴性是因为 `load_kb()` 在注入前执行，内存 KB 全程旧版——**实验脚本里「改数据源」必须后置 load 并 assert 生效**。脚本 `freshness_decay.py`、报告 `freshness_report.json`（KB 原文与嵌入 try/finally 恢复）
- [x] **失败 trace 飞轮（2026-12-01，篇 6 第四块）**：v1 四道 0 分题 → 提炼失败模式 → 同模式换锚点改写 4 道变体题（ref 单源摘自真实 KB 文档）→ 重跑。**读数：变体均分 1.50 vs 源题 0.25，且 1.50 内部是两种故事**——v2b/v2d 从 0→2（换措辞后检索命中正确文档 4130/4186，满分）= **检索措辞敏感型失败，可修**；v2c 结构性复现（命中月租文档、引用正确规则文本但结论组合反）= **KB 硬缺型失败，只能补知识**。飞轮的真正产出：失败分类学第二层（可修 vs 结构性），变体集是区分二者的最低成本探针。产物：`quiz_v2_add.jsonl`、`flywheel_run.py`、`flywheel_report.json`、评测集版本化 `quiz_v2.jsonl`（34 题，含 src 追踪链）
- [x] 篇 3《给微调与检索的争论算笔总账》：已发布（2026-11-30，commit `6a327d2`，`src/content/blog/hands-on-mle-03.md`）——4B 平手拆解（互有胜负抵消）+四行矩阵+单调曲线 SVG+RRF 图书员 SVG+乘积结论+4B DPO 对照表+系列收官表。hairline=cabinet。封面=算账机器人（左卡片摞+右档案柜+账本曲线）。**发布窗口纪律：三篇同 pubDate（2026-11-30）并列走字母序才保 1、2、3 顺序，隔天发会把列表搅成 3、1、2**。审稿问答沉淀：bge=嵌入模型管翻译文字成坐标，FAISS=检索库管海量坐标找近邻（非模型）；RRF=名次相加不管分数（k=60 平滑常数）；margin 两行对照表（0.6B +150→+310 / 4B +232.6→+422.7）。粗体 CommonMark 边界坑（标点+`**`+汉字破功）5 处修复，权威记录在 obsidian-format-rules 记忆
- [x] 番外《三篇里的术语，一次说透》：已发布（2026-12-01，commit `6c14c01`，`src/content/blog/hands-on-mle-glossary.md`）——14 词条四件套（白话/登场故事/类比/常见误解）+9 张内联 SVG（三站地图/正交矩阵/LoRA 旁路/margin 天平/编排器路由/开闭卷双路/命中率联动/语义空间/RRF 数字例）+词条 term-card 圆角卡片（global.css）+速查表+正传入口列表链接。hairline=cabinet。封面=岔路口机器人（三路标+查地图册，IP 延续）。pubDate 2026-11-30 并列殿后（番外不上首页，发布窗口纪律延续）。**term-card 包裹技巧：markdown 里 `<div>`+空行包裹，内部 md 照常解析（CommonMark type-6 HTML block 行为）**。图解偏好已入全局记忆 tech-articles-prefer-diagrams（工程/概念文前置评估配图）
- [x] 篇 4《把客服 bot 推上线，还差六层》：已发布（2026-12-01，`src/content/blog/hands-on-mle-04.md`，~440 行 6 张 SVG）——生产层收官篇：六层体检（会话路由/知识运营/评测双轨/安全兜底/延迟成本/数据飞轮），每层「实验已有 vs 生产还差」+体检结论；术语白话 term-card（站点无 callout 插件，`> [!tip]` 6 处已转 div）；结尾六层表=ML system design 答题骨架+系列五篇收官表。figure=stack。**新增实测 `mlx-lab/bench_latency.py`→`latency_report.json`：路由 0.002ms/BM25 全扫 329ms/向量 2ms/hybrid 320ms/TTFT 199ms（prompt 681 tok）/吞吐 90.3 tok/s（173 tok）→全链 2.4s 落 3s 预算线**——BM25 慢向量 160 倍=教学实现线性扫描 vs 工程倒排索引，篇内核心故事。**验收轮修图 5 处**：总览图箭头 10→26px 间隙+「新能力上线」挪位、改卷卡第④条出框（组距 40→38）、审核漏斗回流箭头反向（终点贴①底缘朝框内）+「几厘钱」出框（anchor=end 收框内）、图注体系新建（global.css `.fig-note` 14px 淡灰 margin 0.5rem——负 margin 会贴图底边，SVG 内底注一律删掉并入图注防撞字）、六层表加色（`.check-table` 表头淡底+「还差的」列 amber）。**粗体边界坑再踩 2 处**（`**「` 开头、`？**过` 结尾），改写句子规避。封面「六道闸门」（机器人拖箱面对六拱门绿灯渐进）+关于页 `about-brand.jpg` 换「造物工坊」（木架书/钢琴/火箭/空画框对应栏目，单线条旧图退役），均 am-image 2.6-flare 3:2→sips 900
- [x] 篇 4 深水区调研笔记（2026-12-01，vault `2. Digest/notes/docs/客服 LLM 生产化深水区：六层工程挑战与 2026 行业实践.md`）——按 reprompt 优化版指令完成：六层逐层「真实公司最大工程挑战」（难度×频率排序+出处）+ 2026 行业最佳实践对照表 + 面试硬问题 3 题（judge 可信性=生成-验证鸿沟+校准、线下全绿线上崩=模拟用户失真、向量库不够=hybrid+知识图+新鲜度）。核心出处：DoorDash 模拟评测飞轮（幻觉降 90%、200 对话/5min、judge 校准 7 步）、LangChain CX 一手案例（Lyft 65% deflection/模拟用户校准教训/窄 rubric、Vodafone 知识图 CI/CD、LATAM 15% 成本+13%→1% out-of-scope）、语义缓存 30-70%、知识新鲜度指标（embedding lag/stale retrieval rate）。价值验证后再决定是否扩成篇 5。
- [x] 篇 5《六层之下的深水区》：已发布（2026-12-02，commit `b98c3f9`，`src/content/blog/hands-on-mle-05.md`）——深水区调研笔记扩写成篇：四道深水区问题（judge 可信性/模拟用户失真/政策半夜更新/编造责任）各带真实公司生产数据（DoorDash 幻觉降 90%+judge 校准 7 步、Lyft 65% deflection、Vodafone 知识图 CI/CD、LATAM 13%→1% out-of-scope）+成熟接法。figure=stack。后续三连修：客服 Agent 大小写规范、防线二删面试指向（工程叙事留给收尾节）、速查表评测行降高亮档
- [x] 篇 6《把别人的数字，变成自己的数字》：已发布（2026-12-02，commit `92380bc`+排序修复 `b191233`，`src/content/blog/hands-on-mle-06.md`）——四实验四读数收进正文：judge 双盲校准（85% 一致/kappa 0.766，噪声带 0.34 联动闸门容差）+分层闸门（D7/P12/C7/H4 真分布，初版兜底假分布已修正）+新鲜度注入（处理组 1.33→0.67，安全失败→不安全失败）+失败飞轮（变体 1.50 vs 源题 0.25，可修 vs 结构性）。4 SVG+3 term-card+4 takeaway，figure=cabinet，封面=校准合格印章机器人。**astro 无时区时间戳按 UTC 解析坑：12-01T21:00 的排序值掉到篇 5 之后，改 12-02T09:00 归位**——同天多篇安全做法=09:00 起递增
- [x] 篇 6 增详实修订（2026-12-02，commit `5974cfd`）——用户反馈「自己看了都有点没跟上」后的编辑轮：双盲流程展开+0.34 三步推导链（judge 最大误差 1 档→层均分 4/12≈0.33→噪声带取 0.34）+85% vs kappa 推理段+四层真实例题表（D 伯灵顿税=实验三注入对象/P 酒店筛选=实验四源题，与后文实验咬合）+flat/zero 白话+实验三归因前后对照原话+实验四 0.25 口径摆清（rag 全 0、flat 两道 1 分，两赛道合计均分）+四道变体完整对照表+飞轮图去 v2x 编号改图内自解释+开头裸 URL 改内嵌链接+四层介绍拆 list。**结尾重写成篇 7 钩子：可修未修（篇 7 第一笔账）+真值失效（模拟用户连真人真值都没有）+哨兵裁决（v2c 1→2 的「要么 KB 补文档要么模型编造」）三线，篇 7=先结可修的账再进三道深水区**。编辑判断：过渡已闭合，钩子从清单改张力
- [x] **篇 7 第一仗实验：六跑结「可修」的账（2026-12-01）**——病根（篇 6 实验四诊断的带偏型+漏召回型词面陷阱），六跑全在 `~/Projects/mlx-lab/`：run1 意外复现实验（管线 100% 确定、judge 噪声带内 v2-9 同答案 1↔2 摇摆）→ run2 重排解析双 bug（「文档4130」前缀+判据过严 34/34 回退）→ run3 ID 瞎排被闸门拦（listing 只给 ID 没内容，模型编 ICA 544/1370，P -0.47 FAIL zero 4→9）→ run4 Intent 重排搬西瓜（陷阱题修好另一批挂，H +0.60/C -0.71 FAIL zero 4→8，结论 4B 重排净效应为负）→ run5 查询改写（五跑最佳：四层全带内 OK、全局 1.29→1.24、源题 3/4 修复 v1-9/v1-12 0→2 v1-4 0→1，但 v2-9 被改写「提前解约」带偏 1→0，zero 4→5 RED）→ run6 双路融合（原查询+改写查询两路 RRF，v2-9 检索修回首428 但生成仍 0，另 4 道 1 分题掉 0，zero 4→6 RED）。**闸门四拦，无一跑过闸。最终结论：可修的账在管线侧修不动——重排净负、改写转移风险、融合保留修复力（源题 3/4 稳定兑现）但总 zero 不降反升；账的归宿在 KB 侧内容工程（Intent 覆盖口语问法），不在管线黑盒修补。题眼细节：同一「月租缩短」场景两种问法，改写器一个修好（「缩短租期如何操作」0→2）一个跑偏（「提前解约费用计算」1→0）——把一个不可控换成两个不太可控。**产物：rerank_eval.py/rewrite_eval.py/dual_eval.py + 各 run answers/report json（含 run1_repro/run2_badparse/run3_blindr 备份链）。闸门（层跌超 0.34 FAIL+zero 新增 RED）四拦的价值叙事=篇 7 第一仗正文
- [x] **篇 7 深水区三实验+发布（2026-12-02，commit `f67bd16`）**——三道最小可信实验全在 `~/Projects/mlx-lab/`：
  - **深水区一 模拟用户失真**（mutate_users.py→mutate_report.json）：6 道基线满题×3 类失真改写（4B 改写器）=18 变体同管线重考。读数 **polite 1.83→2.00（+0.17 虚高，Lyft 教训精确复刻）/ broken ±0.00（碎词无伤，混合检索意外稳健）/ mixed 1.83→0.50（塌方）**——塌方机制：「中英混合」被 4B 执行成**整句英文**（"I booked a rental in Maine…"）→中文 KB 检索断供→3 题安全失败 deflection 归零。结论两层：乐观偏差有方向（评测集问法决定量出的能力，只测正常问法=藏起偏差最大的两端）；管线里每加一个小型 LLM 就多一个不可控源（与第一仗改写器分岔同一主题）
  - **深水区二 政策更新管线**（policy_pipeline.py→policy_report.json）：接篇 6 状态 1/2，补跑状态 3/4 凑齐四状态矩阵。**状态 3 三件套（文档改+嵌入重算+评测 ref 同步）0.67→1.67 完全拉回=真值失效是评测治理问题不是模型问题**；状态 4 版本块单变量对照：披露 2/3（答案主动告知「政策更新」）但均分 1.67→1.33，其中一题 4B 拿元数据自由发挥「编造了 2026 年税率上调及免税权放弃」——**给小模型喂元数据要短、要指令性，否则它替你写公告**。工程坑三条：版本块裸拼文件头破坏 JSON（必须写进 intent 字段走 json.load/dump）；judge 行字段名是 ref（ref_new 会 KeyError）；answers dump 必须在 judge 前落盘（否则崩了丢生成结果）
  - **深水区三 编造责任**（sentinel_eval.py→sentinel_report.json）：免费哨兵=引用核对（正则 `(?:ICA|IC\s?A)\s*[:：]?\s*(\d{2,5})` 抽答案编号 vs 当题 hits 集合比对，ghost=编号∉hits），扫 208 份答案（六 run 34×6+飞轮 4）读数 **3 份幽灵引用 1.4%**，两形态：挂靠式（真文档混引幽灵「ICA 987 和 ICA 12」）/兜底式（结尾礼貌兜底「请参考 ICA 206」）。**盲区实锤：run3 v1-8 的 ICA 544/1370 都在检索上下文里——judge 判的编造是「真编号假内容」（544 里没有它说的 C1 情形、1370 里没有 72 小时时限），引用核对抓不住**。责任划分定稿：引用核对层（免费确定）拦幽灵编号+judge 层（按次付费非确定）拦内容编造+人拿两层证据定责——自动化到归因为止，定责留给人
  - **篇 7《上手 MLE（七）：把挂着的账，一笔笔结掉》已发布**（`src/content/blog/hands-on-mle-07.md` 236 行）：6 H2+3 SVG（失真三态条形图/哨兵三层图/六跑迭代表）+3 term-card（乐观偏差/真值失效/幽灵引用）+4 表格+ref-list（LangChain Lyft/DoorDash/Vodafone 无 URL 只写「篇 5 引」防编造）+八行系列表，figure=hub，封面=对账盖章机器人。发布流程全过：程序化断言（6 H2/40 对粗体=40 strong 零破功/无占位残留）+整页截图 7 段逐段目检全绿（http.server 8899+playwright clip 须配 full_page=True）→commit `f67bd16`→push→线上 curl 200+封面 129KB。**三次修订**：`5c561a3` 补格式体系（行内标注 10 处+takeaway 4 张+SVG rx，首发漏标注用户点破）；`808e116` 收尾补系列合拢段（四账归宿全在管线外的人为系统，含 u-sketch）；`0b842a7` 局外人视角修订——**幽灵引用总数 242 纠正为 208**（sentinel_report.json 实际产物，1.4%=3/208 本就正确，登记时的笔误连总账一起漂了）+开篇加局外人速览段（实验盘/ICA/34 题/0-1-2 评分/四层）+1.44 补正文出处+「手」改「上手」

- [x] **篇 8 第一仗实验：评测集生长（2026-12-07）**——H 层扩容 4→12 的目标没达成，失败本身成了读数。挖题 12 道（变更异常同族：机票损失/进不了门/被换房/订错日期/清洁费/押金证据/提前退租/双重预订/被赶走/虚假描述/台风/摄像头），**负验证三连**（混合检索探针+阳性对照（已知 4 道 H 题全部呈弱命中形态，方法有效性验证）+grep 全文判读）：**真硬缺仅 2 道（17%）**，7 道 C、3 道 P——「可修与结构性是问法的属性」第三次复现（挖题阶段又挖出 3 道「知识在库里、top4 捞不到」的检索失败活样本：押金 140-C6/提前退租 3066/虚假描述 326-C3C5）。入库：quiz_v2.jsonl 34→46 题，eval_gate.json layer_of 真标层（补齐 v2 4 题散落标注）+meta 登记 search_miss_v3/grown_20261207。新基线（46 题）：**D 1.286 不变 / P 1.333 持平 / C 1.429→0.929 大跌（新 C 7 题均分仅 0.43，zero 0→4）/ H 0.75→0.714 带内（n7，1 档抖动 0.25→0.143）**，全局 1.109，新 12 题 flat 0.25。活样本三层诊断：**检索失败是一个梯度**——押金题 140 卡 RRF 第 12 名压线进池、重排器没选中（rerank 换 1415 损坏补偿+279 保障金间接拼对一半 0→1，涨分未治根）；提前退租题 3066 第 16 名池外（召回失败，rerank 1→0 反被带偏）；停车位题 326 top24 全漏（0→0）。**结论：rerank 只救得了压线的，救不了池外的；「知识在库里」不等于「检索够得着」**。意外发现：检索器跨进程漂移（BM25 set 迭代序→浮点求和序→argsort 平局翻转）——清洁费题探针 top4 有 2812、正式跑没有，0 分；仪器缺陷如实登记，修复留待后续（修复需重跑 46 题基线）。产物：grow_eval.py/grow_answers.json/grow_report.json + quiz_v2.jsonl/eval_gate.json（~/Projects/mlx-lab，备份 /tmp/mle-p8/*.bak）；闸门基线已更新到 46 题态

- [x] **篇 8 文章已发布（2026-12-07）**——《上手 MLE（八）：给评测集出难题，十道被知识库答了》 https://jerrybobai.github.io/blog/hands-on-mle-08/ ，commit 106ecf8。发布前三层审查：①数字对账（文章全部读数 vs grow_report/eval_gate 产物一致）②信息增量补强（阳性对照形态判据+真 H 出题判据「打到政策覆盖边界外」，均出自探针存档实数据）③冷启动与系列断链（补篇 7 收官衔接、ICA/RRF/v2 白话注）。**系列至此收官**：悬置项（检索漂移修复+重跑基线、池外活样本源头救回）只是实验账本登记项，不立新篇
