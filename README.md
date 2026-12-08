# llm-training-lab

<div align="center">

**从 0 走完 LLM 全链路的个人训练实验室**

Pretrain → SFT → DPO → LoRA → RAG → LLM-as-Judge，每一步都留有实验记录、失败案例与方法论教训

[![License](https://img.shields.io/badge/license-Apache%202.0-blue)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.12-blue)](requirements.txt)
[![Platform](https://img.shields.io/badge/Platform-Apple%20Silicon%20%7C%20MPS-black)](https://developer.apple.com/metal/pytorch/)

</div>

---

## 📌 这是什么

这不是又一个 LLM 教程仓库，而是一份**亲手做过的实验档案**：在 MacBook Pro（M5 Pro / 64GB 统一内存 / MPS 后端）上，用 ~30M 的极小模型把语言模型训练的每个阶段都真实跑一遍——包括那些失败的部分。

三条并行路线覆盖三种视角：

| 路线 | 框架 | 定位 | 代码位置 |
|------|------|------|----------|
| **nanoGPT** | 原生 PyTorch | 看懂原理：字符级语言模型从零复现 | [karpathy/nanoGPT](https://github.com/karpathy/nanoGPT)（本地 `~/Projects/nanogpt`），训练日志归档在本仓库 `experiments/logs/` |
| **minimind** | 原生 PyTorch | 走通全链路：Pretrain/SFT/DPO/LoRA 教学级实现（本仓库主体） | 上游 [jingyaogong/minimind](https://github.com/jingyaogong/minimind)，`trainer/` `model/` `scripts/` 目录继承自上游 |
| **MLX-LM** | Apple MLX | 工程微调：Qwen3 LoRA / 手写 DPO / RAG / 评测 | 独立仓库，本地 `~/Projects/mlx-lab`（**不在本仓库内**，详见下文[相关项目备注](#-相关项目备注)） |

> 训练与微调的完整教程（各阶段原理、RLHF/RLAIF 全算法讲解）见上游 minimind 的 [README](https://github.com/jingyaogong/minimind#-快速开始)，本仓库不重复。

---

## 📌 代表性实验

### 1' 接龙进化史：一个模型的四阶段对比

同一批问题 × 同一个 30M 模型的四个训练阶段（`experiments/eval_compare.py` 生成，完整对照见 `out/eval_report.json`）：

| 阶段 | 输出「你有什么特长？」 | 状态 |
|------|------------------------|------|
| 随机权重 | `break break break loop loop loop` | 噪声 |
| Pretrain | `corrected context: -These main time in the middle-aged tea was struggling...` | 只会英文接龙，没学过「话该怎么说」 |
| SFT | `当然，我可以帮你生成一些特长。以下是一些特长：...` | 按对话模板回答了 |
| DPO | 与 SFT 同题对照，答题风格向偏好数据收敛 | 风格对齐 |

### 2' fp16 训练发散事故（一手踩坑记录）

30M 预训练用 fp16 autocast 加速：loss 从 8.8 正常降到 ~8（step 2000），step 2500 起反常回升，step 4300 冲到 13.5 后震荡不回落 → **4450 步作废**。根因：fp16 动态范围窄 + torch 2.6 的 MPS 后端 GradScaler 有 bug 用不了。换 **bf16**（指数位与 fp32 同宽，免疫溢出）后解决。发散日志完整保留在 `experiments/logs/pretrain_run1_fp16_diverged.log`。

### 3' 负结果的价值：30M 模型 DPO 全败

30M 从零预训练的模型上，客服域 DPO 三档学习率（4e-8 / 1e-6 / 1e-7）全部失败。归因：模型没有政策概念先验，且 rejected 样本（纯胡话）没有学习信号。**换 Qwen3-0.6B 底座后翻盘**：偏好准确率 53% → 97%。这组负结果是「LoRA 是微调不是知识注入」的直接证据（详见 `experiments/lora.md` 第四节）。

### 4' 检索质量 × 模型规模矩阵（Airbnb 客服助手线）

同一份 30 题知识考卷、同一个 judge，只动检索配置与底座规模：

| 配置 | 检索命中率 | flat LoRA | RAG | 结论 |
|------|-----------|-----------|-----|------|
| Qwen3-0.6B + BM25 top2 | 30% | 0.43 | 0.43 | 双弱 |
| Qwen3-4B + BM25 top2 | 30% | 0.63 | 0.63 | 平手假象：瓶颈在检索层 |
| Qwen3-4B + BM25 top4 | 47% | 0.60 | 0.87 | 扩窗口即分离 |
| Qwen3-4B + 向量 top4 | 73% | 0.60 | 1.10 | 检索质量-答题分因果链闭合 |
| Qwen3-4B + hybrid top4（RRF 融合） | **83%** | 0.60 | **1.27** | 向量+BM25 两路互补，无需调参白捡 10 个点 |

命中率与答题分单调同步：**30% → 47% → 73% → 83% ↔ 0.63 → 0.87 → 1.10 → 1.27**。flat LoRA 恒定 ~0.6 不动（rank8 的容量天花板）——RAG vs 权重注入不是二选一，是**检索质量 × 模型能力的乘积**。

### 5' Judge 校准：60 份双盲复判

LLM-as-Judge 可信性验证：30 题 × flat/rag 两赛道共 60 份判分，人工按同一 rubric 独立标注后揭晓对照——**完全一致 85%、±1 档内 100%、Cohen's kappa 0.766（substantial 档）**，宽严中性。并归纳出两种可命名偏差：严格扩展症 / 核心豁免症。

### 6' 其他

- **nanoGPT Shakespeare 复现**：10.65M 参数、字符级词表 65，5000 步收敛 train 2.26 / val 2.42（`experiments/logs/nanogpt_shakespeare.log`）
- **nanoGPT 全唐诗**：6000 步 train 3.10 / val 3.92，中文习作样例见 `experiments/logs/quantangshi_sample.log`
- **多 LoRA 编排**：规则路由按需挂载政策/安抚/guardrail 三个 adapter，三路全部正确命中
- **4B DPO**：偏好准确率 90% → 100%，margin +232.6 → +422.7——底座越强偏好基线越高，DPO 啃最后硬骨头

---

## 📌 实验仪表盘（Dashboard）

本地 Web 仪表盘，可视化全部实验产物（`experiments/dashboard/`，纯静态 HTML + ECharts）：

| 页面 | 内容 |
|------|------|
| `index.html` | 三路线指挥台：训练进程状态、loss 曲线、checkpoint 生成样例对比（接龙进化史）、MLX 线战绩卡 |
| `data.html` | 数据档案：全部语料库的来源、加工层、实时计数与在线预览 |
| `glossary.html` | 术语说明：19 组易混概念卡 + 21 张 SVG 理解图（xPO 家族 / SFT vs xPO / Prefill vs Decode / 召回精排漏斗…） |
| `interview.html` | 面试演练：25 题 6 组题库 + AI 批改 |

启动：

```bash
cd experiments && python serve.py
# 浏览器打开 http://127.0.0.1:8790（仅绑定本地回环）
```

`serve.py` 同时提供极简 JSON API（`/api/status` 训练状态、`/api/run` 白名单任务触发、`/api/joblog` 日志 tail、`/api/notes` 实验笔记原文），无 shell 拼接。

---

## 📌 目录结构

```
llm-training-lab/
├── trainer/                  # 训练脚本（继承自上游 minimind）
│   ├── train_pretrain.py     #   预训练
│   ├── train_full_sft.py     #   全参 SFT
│   ├── train_dpo.py          #   DPO 偏好对齐
│   ├── train_lora.py         #   LoRA（纯手写，不依赖 peft）
│   ├── train_ppo.py / train_grpo.py / train_agent.py   #   RLAIF / Agentic RL
│   └── train_distillation.py #   白盒蒸馏
├── model/                    # MiniMind 模型结构（Dense + MoE，上游继承）
├── scripts/                  # 推理与服务（上游继承）：CLI / OpenAI API 服务端 / Streamlit WebUI
├── eval_llm.py               # CLI 推理入口（上游继承）
├── experiments/              # ★ 本仓库原创部分
│   ├── lab_notes.md          #   消融实验笔记（做了什么/为什么/结果/推断）
│   ├── lora.md               #   Airbnb LoRA 矩阵总账（六候选 + 检索矩阵 + judge 校准）
│   ├── eval_compare.py       #   四训练阶段同题对照 → out/eval_report.json
│   ├── build_dpo_cs.py       #   客服域 DPO 偏好对构建
│   ├── smoke_policy_lora.py  #   LoRA 挂载冒烟（CPU 基座 vs 挂载同题对照）
│   ├── probe_mount.py        #   logits 级 adapter 生效探针
│   ├── gen_dashboard_data.py #   解析训练日志+快照生成 → dashboard/data.js
│   ├── serve.py              #   仪表盘本地服务（127.0.0.1:8790）
│   ├── dashboard/            #   四页面静态仪表盘
│   ├── data/                 #   Airbnb 三层语料库（政策/真实对话/JD/技术博客/论文）
│   ├── logs/                 #   全部训练日志（含 fp16 发散事故原始记录）
│   └── snapshots/            #   预训练过程快照（每 30 分钟一帧的「接龙进化史」）
├── out/                      # 权重与评测产物（*.pth / eval_report.json）
├── checkpoints/              # 断点续训检查点
├── dataset/                  # 训练数据（需自行下载，见下文）
└── requirements.txt          # 依赖清单（继承自上游；torch 需按平台自装）
```

---

## 📌 快速开始

### 环境

```bash
git clone https://github.com/JerryBobAI/llm-training-lab.git
cd llm-training-lab
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# torch 需按平台安装：Apple Silicon 用 MPS 后端（pip install torch），NVIDIA 卡装 CUDA 版
```

### 训练（minimind 线，30M 变体）

从 [minimind_dataset](https://www.modelscope.cn/datasets/gongjy/minimind_dataset/files)（[HuggingFace 镜像](https://huggingface.co/datasets/jingyaogong/minimind_dataset)）下载 `pretrain_t2t_mini.jsonl` 与 `sft_t2t_mini.jsonl` 放入 `./dataset/`，然后：

```bash
cd trainer
python train_pretrain.py    # 预训练 → out/pretrain_*.pth
python train_full_sft.py    # SFT → out/full_sft_*.pth
python train_dpo.py         # DPO → out/dpo_*.pth（可选）
```

测试：

```bash
python eval_llm.py --weight full_sft
```

> 各阶段原理与完整参数说明见上游 [minimind README](https://github.com/jingyaogong/minimind)。本仓库实验用的 30M 变体配置（`hidden_size=512, layers=8`）与环境细节见 `experiments/lab_notes.md`。

### 仪表盘

```bash
cd experiments && python serve.py   # http://127.0.0.1:8790
```

---

## 📌 实验笔记

完整的过程记录（含每个实验的动机、失败归因与方法论教训）：

- [`experiments/lab_notes.md`](experiments/lab_notes.md) — 主实验日志：环境固定变量、路线图、fp16 事故复盘、三路线排程
- [`experiments/lora.md`](experiments/lora.md) — LoRA 矩阵总账：六候选状态、MLX 资产表、关键坑册（MLX 手写 DPO 四坑 / deepseek 限流 / 数据设计经验）

---

## 📌 相关项目备注

本仓库站在多个开源项目的肩膀上，各项目与本项目的关系如下：

| 项目 | 是什么 | 与本仓库的关系 |
|------|--------|----------------|
| [jingyaogong/minimind](https://github.com/jingyaogong/minimind) | 从 0 训练 26M~198M 小型语言模型的完整教学项目（Apache-2.0） | **上游**。`trainer/` `model/` `scripts/` `eval_llm.py` `requirements.txt` 及 LICENSE 继承自其 minimind-3 版本；预训练/SFT/DPO 数据集亦来自其发布的 [minimind_dataset](https://huggingface.co/datasets/jingyaogong/minimind_dataset)。本仓库在其之上做了 MPS 适配与全部 `experiments/` 部分 |
| [karpathy/nanoGPT](https://github.com/karpathy/nanoGPT) | Karpathy 的极简 GPT 训练代码（字符级入门友好） | 路线①原理复现使用。代码在独立本地目录 `~/Projects/nanogpt`（含 MPS 适配修改），本仓库仅归档其训练日志与生成样例 |
| [ml-explore/mlx](https://github.com/ml-explore/mlx) / [mlx-lm](https://github.com/ml-explore/mlx-lm) | Apple 芯片原生 ML 数组框架 + LLM 微调工具链 | 路线③工程微调使用（Qwen3 LoRA / 手写 DPO / fuse 合并）。全部实验代码在独立本地目录 `~/Projects/mlx-lab`，**不在本仓库**——本仓库 README 中的 MLX 线数字均出自该仓库的实验报告 |
| [QwenLM/Qwen3](https://github.com/QwenLM/Qwen3) | 通义千问 Qwen3 开源模型（0.6B / 4B 等） | MLX 线的底座模型（MLX 4bit 量化版）；qwen3 系列亦是上游 minimind 合成数据的蒸馏教师之一 |
| [BAAI/bge-small-zh-v1.5](https://huggingface.co/BAAI/bge-small-zh-v1.5) | 智源开源中文嵌入模型（ONNX 版 [Xenova/bge-small-zh-v1.5](https://huggingface.co/Xenova/bge-small-zh-v1.5)，95MB） | RAG 实验的向量检索编码器（零 torch 依赖，onnxruntime 推理） |
| Airbnb 客服论文集（含 [ICA, arXiv:2510.10331](https://arxiv.org/abs/2510.10331)） | Airbnb 客服 AI 的公开研究（Incremental Consolidating Agent 等 6 篇） | 客服助手实验的方法论来源；ICA 结构化知识转训练数据的 A/B 对照实验反向印证了其 ICA+RAG 技术选型 |
| [jerrybob.com](https://jerrybob.com) | 个人站「Jerry 的一人公司」——判断、方法与踩坑，《上手 MLE》系列在其中 | 本仓库实验的系列文章化产出，实验数据同源 |
| [onemac.fun](https://onemac.fun) | 造物站「One Mac · 造物间」：游戏、教育、3D 世界与在线小测 | 同一台 Mac 的另一条产品线，造物档案页含在线入口 |

> 上述本地目录（`~/Projects/nanogpt`、`~/Projects/mlx-lab`）为个人环境路径，克隆本仓库不会包含它们；表中已注明各部分归属，避免「在仓库里找不到代码」的困惑。

---

## 🙏 致谢

- [jingyaogong/minimind](https://github.com/jingyaogong/minimind) — 本仓库的代码基座与教程蓝本，「大道至简」
- [karpathy/nanoGPT](https://github.com/karpathy/nanoGPT) — 最干净的原理教学
- [ml-explore/mlx](https://github.com/ml-explore/mlx) — Apple Silicon 上的工程微调体验
- [QwenLM/Qwen3](https://github.com/QwenLM/Qwen3)、[BAAI/bge-small-zh-v1.5](https://huggingface.co/BAAI/bge-small-zh-v1.5) — 实验底座与检索模型

## License

本项目代码基于 [Apache License 2.0](LICENSE) 开源（继承自上游 minimind）。`experiments/` 目录下的实验数据与笔记同协议共享。
