"""LoRA 挂载可行性验证：挂载（mount）vs 合并（merge）vs 基座 三形态对照。

教学目标：验证 LoRA 挂载推理的可行性（权重真的加载上）、合理性（与 merge 数学等价）、
效果（对基座的影响）。产物 out/lora_mount_report.json：
  logits 两两距离（挂载vs合并 ≈0 即等价铁证）、lora_B 非零层数、三版回答对照。

注意：文本对照受采样敏感性影响——LoRA 大幅改变 logits 但可能不翻转 top-1 选字，
表面回答看起来一样；logits 距离才是可靠证据。全程 CPU 推理，不干扰 MPS 训练。
"""
import json
import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import torch
from transformers import AutoTokenizer

from model.model_minimind import MiniMindConfig, MiniMindForCausalLM
from model.model_lora import apply_lora, load_lora
from trainer.trainer_utils import setup_seed

OUT = os.path.join(os.path.dirname(__file__), '..', 'out', 'lora_mount_report.json')
QUESTIONS = ['你是谁？', '你有什么特长？']


def load_base():
    cfg = MiniMindConfig(hidden_size=512, num_hidden_layers=8)
    model = MiniMindForCausalLM(cfg)
    sd = torch.load(os.path.join(os.path.dirname(__file__), '..', 'out', 'full_sft_512.pth'),
                    map_location='cpu', weights_only=True)
    model.load_state_dict(sd, strict=True)
    return model.eval()  # 全程 CPU


def load_merged():
    cfg = MiniMindConfig(hidden_size=512, num_hidden_layers=8)
    model = MiniMindForCausalLM(cfg)
    sd = torch.load(os.path.join(os.path.dirname(__file__), '..', 'out', 'full_sft_lora_merged_512.pth'),
                    map_location='cpu', weights_only=True)
    model.load_state_dict(sd, strict=True)
    return model.eval()


def generate(model, tokenizer, prompt, max_new=60):
    ids = tokenizer(prompt, return_tensors='pt').input_ids
    with torch.no_grad():
        out = model.generate(ids, max_new_tokens=max_new, do_sample=True,
                             top_k=64, top_p=0.9, temperature=0.6,
                             pad_token_id=tokenizer.eos_token_id)
    text = tokenizer.decode(out[0][ids.shape[1]:], skip_special_tokens=True)
    return text.replace('�', '').strip()


def main():
    tok = AutoTokenizer.from_pretrained(os.path.join(os.path.dirname(__file__), '..', 'model'))
    prompts = [tok.apply_chat_template([{'role': 'user', 'content': q}],
                                       tokenize=False, add_generation_prompt=True)
               for q in QUESTIONS]

    base = load_base()
    mounted = load_base()
    apply_lora(mounted, rank=16)
    load_lora(mounted, os.path.join(os.path.dirname(__file__), '..', 'out', 'lora_identity_512.pth'))
    merged = load_merged()

    forms = {'base': base, 'mounted': mounted, 'merged': merged}
    answers = {k: [] for k in forms}
    for i, p in enumerate(prompts):
        for k, m in forms.items():
            setup_seed(42)  # 每问每形态固定种子，横向可比
            answers[k].append(generate(m, tok, p))
            print(f'Q{i + 1} {k}: {answers[k][-1][:60]}')

    # logits 级对照：第一个 prompt 的 next-token 打分，两两欧氏距离
    ids = tok(prompts[0], return_tensors='pt').input_ids
    with torch.no_grad():
        lg = {k: m(ids).logits[0, -1] for k, m in forms.items()}
    dist = {
        'mounted_vs_merged': round(float((lg['mounted'] - lg['merged']).norm()), 4),
        'mounted_vs_base': round(float((lg['mounted'] - lg['base']).norm()), 4),
        'merged_vs_base': round(float((lg['merged'] - lg['base']).norm()), 4),
    }
    b_layers = [n for n, m in mounted.named_modules()
                if hasattr(m, 'lora') and float(m.lora.B.weight.abs().sum()) > 0]
    report = {
        'questions': QUESTIONS,
        'answers': answers,
        'logits_dist': dist,
        'lora_b_nonzero': len(b_layers),
        'lora_b_total': sum(1 for _, m in mounted.named_modules() if hasattr(m, 'lora')),
        'meta': {'rank': 16, 'adapter': 'lora_identity_512.pth',
                 'base': 'full_sft_512.pth', 'merged': 'full_sft_lora_merged_512.pth',
                 'device': 'cpu', 'seed': 42},
    }
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    ratio = dist['mounted_vs_base'] / max(dist['mounted_vs_merged'], 1e-9)
    print(f'\nlogits 距离: 挂载vs合并 {dist["mounted_vs_merged"]} (≈0=等价) | '
          f'挂载vs基座 {dist["mounted_vs_base"]} | 合并vs基座 {dist["merged_vs_base"]}')
    print(f'lora_B 非零 {len(b_layers)}/{report["lora_b_total"]} 层 -> '
          f'{"挂载生效" if len(b_layers) else "加载失败"}；等价比 {ratio:.0f}:1')
    print(f'report -> {OUT}')


if __name__ == '__main__':
    main()
