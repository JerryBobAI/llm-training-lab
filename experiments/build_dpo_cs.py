#!/usr/bin/env python3
"""Build customer-support DPO pairs: chosen = official @AirbnbHelp reply,
rejected = what our own full_sft base model generates for the same complaint.

Input : data/airbnb_x/dialogs_clean.jsonl
Output: dataset/dpo_airbnb_cs.jsonl  (minimind DPO format)
"""
import json
import os
import sys

import torch
from transformers import AutoTokenizer

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
from model.model_minimind import MiniMindConfig, MiniMindForCausalLM

DEVICE = sys.argv[1] if len(sys.argv) > 1 else 'cpu'
SRC = os.path.join(ROOT, 'experiments', 'data', 'airbnb_x', 'dialogs_clean.jsonl')
OUT = os.path.join(ROOT, 'dataset', 'dpo_airbnb_cs.jsonl')


def main():
    tok = AutoTokenizer.from_pretrained(os.path.join(ROOT, 'model'))
    cfg = MiniMindConfig(hidden_size=512, num_hidden_layers=8)
    model = MiniMindForCausalLM(cfg)
    sd = torch.load(os.path.join(ROOT, 'out', 'full_sft_512.pth'),
                    map_location='cpu', weights_only=True)
    model.load_state_dict(sd, strict=True)
    model = model.to(DEVICE).eval()

    pairs = [json.loads(l) for l in open(SRC)]
    n = 0
    with open(OUT, 'w') as f:
        for i, p in enumerate(pairs):
            q = p['customer_text']
            prompt = tok.apply_chat_template([{'role': 'user', 'content': q}],
                                             tokenize=False, add_generation_prompt=True)
            ids = tok(prompt, return_tensors='pt').input_ids.to(DEVICE)
            with torch.no_grad():
                out = model.generate(ids, max_new_tokens=100, do_sample=True,
                                     top_k=64, top_p=0.9, temperature=0.6,
                                     pad_token_id=tok.eos_token_id)
            bad = tok.decode(out[0][ids.shape[1]:], skip_special_tokens=True)
            bad = bad.replace('�', '').strip()
            if len(bad) < 10:
                continue
            f.write(json.dumps({
                'chosen': [{'role': 'user', 'content': q},
                           {'role': 'assistant', 'content': p['official_text']}],
                'rejected': [{'role': 'user', 'content': q},
                             {'role': 'assistant', 'content': bad}],
            }, ensure_ascii=False) + '\n')
            n += 1
            if n % 50 == 0:
                print(f'{n}/{len(pairs)}', flush=True)
    print(f'done: {n} dpo pairs -> {OUT}')


if __name__ == '__main__':
    main()
