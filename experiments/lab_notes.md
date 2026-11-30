# minimind 消融实验笔记

目标：扛住面试深挖的 LLM 领域微调项目。每阶段记录「做了什么 / 为什么 / 结果 / 推断」。

## 实验环境（固定变量）

| 项 | 值 |
|----|-----|
| 机器 | MacBook Pro M5 Pro / 20 核 GPU / 64GB 统一内存 |
| 后端 | PyTorch 2.6.0 + MPS（项目 venv `.venv`，autocast fp16） |
| 模型 | hidden_size=512, num_hidden_layers=8 ≈ 30M 参数（受算力限制选小变体，全流程现象一致） |
| 序列长度 | max_seq_len=340，batch 32 × 梯度累积 8（与官方 3090 配方等效一致） |
| 数据 | `pretrain_t2t_mini.jsonl` 127 万行（1.16GB）/ `sft_t2t_mini.jsonl`（1.62GB） |
| 基线速度 | fp32 无 autocast：0.88s/step；fp16 autocast：见下方实测 |

## 路线图

- [ ] 实验 0：tokenizer 切词观察 + 随机权重基线输出（今天）
- [ ] 实验 1：预训练 1 epoch，记录 loss 曲线，checkpoint 生成样例对比（接龙进化史）
- [ ] 实验 2：SFT（--from_weight pretrain），同一 prompt before/after 对话能力对比
- [ ] 实验 3：DPO 偏好对齐，风格 before/after
- [ ] 实验 4：C-Eval 子集评测，各阶段分数表
- [ ] 实验 5：Airbnb 公开数据领域 SFT + 量化对比（第二阶段）
- [ ] 实验 6：训练可视化前端（第三阶段）

---

## 实验 0：tokenizer + 随机基线

（待填：脚本 `01_tokenizer_baseline.py` 产出）

### tokenizer 切词观察

| 样本 | 字符数 | token 数 | 压缩比(字符/token) |
|---|---|---|---|
| 中文长句 | 21 | 14 | 1.50 |
| 英文 | 57 | 16 | 3.56 |
| 中英混排+数字 | 38 | 23 | 1.65 |
| 特殊标记 | 24 | 9 | 2.67 |

切词演示（`大语言模型通过预测下一个词来学习语言规律。`）：
```
'å¤§' | 'è¯Ńè¨Ģ' | 'æ¨¡åŀĭ' | 'éĢļè¿ĩ' | 'é¢Ħæµĭ' | 'ä¸ĭ' | 'ä¸Ģä¸ª' | 'è¯į' | 'æĿ¥' | 'åŃ¦ä¹ł' | 'è¯Ńè¨Ģ' | 'è§Ħ' | 'å¾ĭ' | 'ãĢĤ'
```

词表大小：6400，特殊标记：['<|im_start|>', '<|im_end|>', '<|endoftext|>', '<|endoftext|>']

### 随机权重基线（30.0M 参数，未训练）

「第 0 天」的模型输出——预训练的意义就是从下面的噪声变成能接龙的模型：

- **prompt**: `中国的首都是` → `中国的首都是 break break break loop loop loop loop loop loop loop loop loop loop loop `
- **prompt**: `Once upon a time` → `Once upon a time输入输入输入输入输入输入输入输入输入 hy hy hy hy hy hy hy hy hy hy hy hy hy hy hy `
- **prompt**: `今天天气` → `今天天气乐意乐意乐意乐意乐意乐意乐意���������������������������������`

---

---

## 第二阶段设计：Airbnb 客服助手（对 JD 反推，2026-11-29 定稿）

目标岗位：MLE, Assistance Engineering（China Base, 7975743）。JD 高频主业 = 评测体系；补齐清单第 1 = 一次真实微调。

### 项目形态：客服对话助手（非 listing 文案）

- 数据路线：Airbnb 帮助中心政策文档（退改/房屋规则/费用）→ LLM 合成客服对话对（= Distillation 实操故事）→ 清洗与配比 → SFT
- 评测路线（JD 频率最高项，面试差异化王牌）：参照集（政策 QA 测试集）+ 事实准确率/拒答正确性/语气 + LLM-as-judge —— 复用座舱质量闭环方法论换 LLM 术语
- before/after 主对比：base SFT 模型 vs Airbnb 领域 SFT 模型，同一测试集分数差
- 数据源实测待办：Inside Airbnb / 帮助中心（7890 被其他会话 Wan2.2 下载挤爆，验证推迟）

### 与 JD 能力点映射

| JD 要求 | 项目覆盖 |
|---|---|
| fine-tuning hands-on（唯一大空白） | 全链路 pretrain→SFT→领域 SFT |
| SFT = 学服务语气和业务流程 | 客服对话合成数据 |
| Distillation | GLM 合成数据教 30M 小模型 |
| 评测框架/回归测试 | 参照集 + judge + before/after 分数表 |
| 微调数据怎么清洗配比（senior 深度面试题） | 合成数据的清洗去重与配比实验记录 |

## ⚠️ 事故记录 #1：fp16 训练发散（2026-11-29）

- **现象**：第一轮 fp16 训练 loss 从 8.8 正常降到 ~8（step 2000），step 2500 起反常回升，step 4300 冲到 13.5，之后 11-13 震荡不回落 → 判定发散，4450 步作废
- **根因**：fp16 动态范围窄（max ~65504），梯度溢出为 inf 污染参数。本应用 GradScaler 放大 loss 保梯度在安全范围，但 torch 2.6 的 MPS GradScaler 有 float64 bug 用不了，我们禁用了它裸奔
- **解法**：换 bf16（指数位 8 位与 fp32 同宽，免疫溢出，不需要 GradScaler）——业界默认选择的原因，亲手验证了一遍
- **教训**：加速手段必须先跑长一点再挂机（当时只验证了 25 步稳定性）；发散不是瞬时事件，盯曲线能提前发现
- **教材价值**：面试被问"混合精度踩过什么坑"时，这是一手故事：fp16→发散→GradScaler 为什么存在→bf16 为什么免疫

---

## 2026-11-29 下午：三路线学习指挥台上线

- **结构**：nanoGPT（原理）→ minimind（教学全链路）→ MLX-LM（工程微调），单页 `experiments/dashboard/index.html` + 本地 server `experiments/serve.py`（127.0.0.1:8790，触发走白名单 API 无 shell 拼接）
- **nanoGPT 复现启动**：真源码拉到 `~/Projects/nanogpt`（gh api 逐文件 5+config），Shakespeare char-level（词表 65、10.65M 参数）冒烟 20 步通过：loss 4.28→2.77、~130ms/step
- **MPS 适配 3 行**（与 minimind 同款坑同款修法）：`device_type` 三段判断（原代码只认 cuda，MPS 被归 cpu 丢 autocast）/ GradScaler 仅 CUDA 启用（torch 2.6 MPS float64 bug）/ MPS 强制 bf16（fp16 溢出发散）
- **MLX 环境**：0.32.5 装好（`~/Projects/mlx-lab/.venv`）；Qwen3-0.6B-4bit（350MB）16 线程直连 hf-mirror 下载中
- **实验排程**：minimind 预训练完成 → nanoGPT 5000 步正式复现（预计 30-60 分钟，loss 目标 ~1.5）→ MLX LoRA 冒烟（100 步）→ minimind SFT（先做 MPS 3 行适配再跑）

---

## 2026-11-29 下午：MLX LoRA 全链路冒烟通过（路线③管线打通）

- **链路**：底座加载（Qwen3-0.6B-4bit，335MB）→ LoRA 注入 → 100 步训练 → adapter 保存（0000100_adapters.safetensors）→ adapter 加载生成，零断点
- **实测**：train loss 0.074→0.061；对训练 prompt"帮我写一句关于秋天的短诗"生成**逐字复述训练目标原文**（LoRA 生效铁证）；生成 80.7 tok/s；峰值内存 0.38GB
- **版本坑（0.32.5）**：`--lora-rank` 参数已删（rank 入 config 文件，默认值可用）；必须显式 `--train` 否则只跑评测
- **教训**：冒烟用 10 条数据 100 步即可验证管线；val loss 2.309 不动是小样本正常现象（过拟合训练集正是冒烟想要的"学得动"信号）
- **面试叙事**："LoRA 冒烟里小模型 100 步就把 10 条样本背下来——这直观展示了微调的记忆能力与过拟合风险，工业界要靠数据规模和 eval 集来制衡"

---

## 2026-11-30 凌晨：六候选 LoRA 夜战收官 + 待办③④收口

- **六候选终局**：①ICA 复现✅（flat 整体优于 ICA-LoRA，反向印证 Airbnb 生产选 ICA+RAG 检索路线的原因）②多 LoRA 编排✅（规则路由三路全命中）③客服域 DPO：30M 三档 lr 全败 → Qwen3-0.6B 翻盘，偏好准确率 53%→97%、margin +150→+310 ④guardrail✅（120 对完美泛化）⑤飞轮叙事并入安抚 LoRA✅ ⑥ICA-RAG demo✅。总账 `experiments/lora.md`
- **手写 DPO 四坑（mlx 0.32.2）**：没有 `log_softmax`/`log_sigmoid`→`logits - logsumexp`、`logaddexp(0,-x)` 手搓；`LoRALinear.unfreeze()` 递归连带解冻底座量化层→`QuantizedMatmul::vjp` 炸（解冻后重新 freeze 内部 linear）；保存 adapter 只能含 `.lora_` key（norm 混入被 load_adapters 拒载）；优化器类名大写 `mlx.optimizers.Adam`
- **DPO 数据设计经验**：rejected 要「差得有价值」——纯胡话 rejected 没信号（30M 全败根因）；改用安抚 LoRA 太极话术+底座流利幻觉的「80 分错答案」双源混合（防学「别回英文」表层捷径）一把翻盘；SFT 辅助项 0.1·NLL(chosen) 防漂移；ref logp 预缓存 300 条仅 6s
- **30 题考卷对照（待办③）**：flat LoRA 0.43 vs ICA-RAG 0.43 平手双惨——flat 编 UI 细节、rag 读不懂检索进来的 ICA 结构；deepseek judge（0/1/2 分，WORKERS=2 防限流）抽查判定可靠。**负结果的价值：0.6B 两条路都到不了可用精度，正是基座升级的论据**
- **identity LoRA 根因反转（待办④）**：`probe_mount.py` logits 级探针证明挂载一直生效（vs base Δlogits=0.52，与 merge 数学等价 Δ=0.003）——历史「挂载无效」误判=采样随机性（temp 0.85+随机种子）淹没微弱文本变化+预期偏差。**方法论教训：验证 adapter 生效必须 logits 级确定性对比，采样文本不可靠**
- **基座升级决策（进行中）**：M5 Pro 64GB；工程主力 Qwen3-4B MLX 4bit（~2.3GB，QLoRA 结论：4bit 底座+bf16 LoRA≈全精度微调，可训参数始终高精度）；升级后重跑政策 SFT/DPO/30 题考卷=「模型规模×知识注入路线」二维实验；0.6B 保留为想法验证层
