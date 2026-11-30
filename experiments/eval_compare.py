"""四版对照评测：同一批问题 × 四个训练阶段的产物，输出对照 JSON。

产物: out/eval_report.json
  {"questions": [...], "models": {name: [answer, ...]}, "meta": {...}}
"""
import json
import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import torch
from transformers import AutoTokenizer

from model.model_minimind import MiniMindConfig, MiniMindForCausalLM
from trainer.trainer_utils import setup_seed

OUT = os.path.join(os.path.dirname(__file__), '..', 'out', 'eval_report.json')
QUESTIONS = ['你有什么特长？', '为什么天空是蓝色的？', '1+1等于几？']
MODELS = [
    ('pretrain', 'pretrain_512.pth', '只读过街接龙：学过「话该怎么续」，没学过「话该怎么说」'),
    ('full_sft', 'full_sft_512.pth', '指令微调后：会按对话模板回答了'),
    ('dpo', 'dpo_512.pth', '偏好对齐后：答题风格向偏好数据收敛'),
    ('lora_merged', 'full_sft_lora_merged_512.pth', 'SFT + LoRA 身份注入合并版'),
]


def load_model(weight):
    cfg = MiniMindConfig(hidden_size=512, num_hidden_layers=8)
    model = MiniMindForCausalLM(cfg)
    sd = torch.load(os.path.join(os.path.dirname(__file__), '..', 'out', weight), map_location='cpu', weights_only=True)
    model.load_state_dict(sd, strict=True)
    # torch.load 先落 CPU 再移 MPS：安全路径（map_location='mps' 在 torch 2.6 会炸）
    return model.to('mps').eval()


def chat_prompt(tokenizer, q):
    msgs = [{'role': 'user', 'content': q}]
    return tokenizer.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)


def generate(model, tokenizer, prompt, max_new=80):
    ids = tokenizer(prompt, return_tensors='pt').input_ids.to(model.device)
    with torch.no_grad():
        out = model.generate(
            ids, max_new_tokens=max_new, do_sample=True, top_k=64, top_p=0.9,
            temperature=0.6, pad_token_id=tokenizer.eos_token_id,
        )
    text = tokenizer.decode(out[0][ids.shape[1]:], skip_special_tokens=True)
    # max_new_tokens 截断可能切在多字节汉字中间，decode 出 U+FFFD 替换符，清掉
    return text.replace('�', '').strip()


def main():
    tokenizer = AutoTokenizer.from_pretrained(os.path.join(os.path.dirname(__file__), '..', 'model'))
    report = {'questions': QUESTIONS, 'models': {}, 'meta': {'temperature': 0.6, 'seed': 42, 'max_new_tokens': 80}}
    for name, weight, note in MODELS:
        print(f'=== {name} ({weight}) ===')
        setup_seed(42)
        model = load_model(weight)
        answers = []
        for q in QUESTIONS:
            setup_seed(42)  # 每问固定种子：输出可复现，四版对照才公平
            ans = generate(model, tokenizer, chat_prompt(tokenizer, q))
            answers.append(ans)
            print(f'Q: {q}\nA: {ans[:100]}\n')
        report['models'][name] = {'answers': answers, 'note': note}
        del model
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print(f'report -> {OUT}')


if __name__ == '__main__':
    main()
