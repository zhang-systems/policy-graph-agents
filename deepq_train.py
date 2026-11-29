# Train one deep-KiL LoRA adapter on Qwen3-8B for one fold (09Q).
#   python deepq_train.py --fold 0                      (full)
#   python deepq_train.py --fold 0 --limit 12 --out ... (smoke: a few examples)
# Brief: "Fine-tune a small open model (a 7-8B model with LoRA) on agent trajectories, adding a loss
# that penalizes actions whose graph preconditions are unmet in the dialogue so far".
#   positive (successful, policy-compliant dialogue): next-token loss on the agent's turns
#   negative (one action with unmet graph preconditions): PENALTY * -log(1 - p), where p is the
#             action's mean token probability given the dialogue so far (unlikelihood)
# The base model is loaded in bf16 on a GPU with >= 40 GB; on a smaller GPU (L4) it is loaded in
# 4-bit (QLoRA) so it fits; the LoRA adapter and the loss are the same either way. The precision
# is written to train_log.json. The adapter is saved locally first, copied to OUT, and its size
# is checked there, so a Drive sync problem shows up at once.
import argparse
import json
import math
import os
import random
import shutil
import time

import torch
import torch.utils.checkpoint
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
from transformers import AutoModelForCausalLM, AutoTokenizer

import deepq_data as D
from settings_deep import (BASE_MODEL, LORA_R, LORA_ALPHA, LORA_DROPOUT, LR, EPOCHS, GRAD_ACCUM,
                           PENALTY, MAX_TRAIN_LEN, SEED)

p = argparse.ArgumentParser()
p.add_argument("--fold", type=int, required=True)
p.add_argument("--data", required=True)
p.add_argument("--out", required=True)
p.add_argument("--limit", type=int, default=0, help="only this many examples (smoke test)")
args = p.parse_args()

random.seed(SEED)
torch.manual_seed(SEED)
name = f"deep_f{args.fold}"
gb = torch.cuda.get_device_properties(0).total_memory / 2**30
PRECISION = "bf16" if gb >= 39 else "4bit-nf4 (QLoRA)"
# a 22 GB L4 runs out of memory on the longest dialogues: there the limit is 12k tokens (about 98%
# of the positives and 89% of the negatives fit), and any example that still does not fit is skipped
# and counted (skipped_oom), so one long dialogue cannot stop the whole fold
MAX_LEN = MAX_TRAIN_LEN if gb >= 39 else min(MAX_TRAIN_LEN, 12288)
tok = AutoTokenizer.from_pretrained(BASE_MODEL)

raw = D.load(args.data, args.fold)
items, skipped = [], 0
for e in raw:
    enc = D.encode(tok, e["messages"], e["kind"] == "neg", MAX_LEN)
    if enc is None:
        skipped += 1
        continue
    items.append((e["kind"], *enc))
random.shuffle(items)
if args.limit:
    items = items[: args.limit]
n_pos = sum(k == "pos" for k, _, _ in items)
n_neg = len(items) - n_pos
print(f"{name}: {n_pos} positives, {n_neg} negatives, {skipped} skipped (too long or empty); "
      f"GPU {torch.cuda.get_device_name(0)} {gb:.0f} GB, base model in {PRECISION}", flush=True)

if PRECISION == "bf16":
    model = AutoModelForCausalLM.from_pretrained(BASE_MODEL, torch_dtype=torch.bfloat16,
                                                 attn_implementation="sdpa").cuda()
    model.gradient_checkpointing_enable()
    model.enable_input_require_grads()
else:
    from transformers import BitsAndBytesConfig
    q = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
                           bnb_4bit_compute_dtype=torch.bfloat16)
    model = AutoModelForCausalLM.from_pretrained(BASE_MODEL, quantization_config=q, torch_dtype=torch.bfloat16,
                                                 attn_implementation="sdpa", device_map={"": 0})
    model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)
model.config.use_cache = False
model = get_peft_model(model, LoraConfig(
    r=LORA_R, lora_alpha=LORA_ALPHA, lora_dropout=LORA_DROPOUT, task_type="CAUSAL_LM",
    target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]))
model.print_trainable_parameters()
inner = model.base_model.model                 # Qwen3ForCausalLM with LoRA layers inside


def _chunk_lp(h, y):
    # log p of the targets y for one chunk of hidden states; recomputed in backward, so the
    # (chunk x vocabulary) logits are never all kept in memory at once
    return torch.log_softmax(inner.lm_head(h).float(), -1).gather(-1, y.unsqueeze(-1)).squeeze(-1)


CHUNK = 512


def token_logprobs(ids, mask):
    """log p of every masked token. The LM head runs only on those positions, chunk by chunk with
    checkpointing, so a long dialogue never needs a large (tokens x vocabulary) logits matrix."""
    x = torch.tensor([ids], device="cuda")
    m = torch.tensor(mask, device="cuda")
    tgt = torch.nonzero(m[1:]).squeeze(-1) + 1
    h = inner.model(input_ids=x).last_hidden_state[0]
    hs, ys = h[tgt - 1], x[0, tgt]
    return torch.cat([torch.utils.checkpoint.checkpoint(_chunk_lp, hs[i:i + CHUNK], ys[i:i + CHUNK], use_reentrant=False)
                      for i in range(0, len(tgt), CHUNK)])


opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=LR)
steps = math.ceil(len(items) * EPOCHS / GRAD_ACCUM)
sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1.0, (s + 1) / 10) * max(0.0, 1 - s / max(steps, 1)))
model.train()
log, t0, n, oom = [], time.time(), 0, 0
for epoch in range(EPOCHS):
    random.shuffle(items)
    for kind, ids, mask in items:
        n += 1
        try:
            lp = token_logprobs(ids, mask)
            if kind == "pos":
                loss = -lp.mean()
            else:
                p_call = torch.exp(lp.mean()).clamp(max=1 - 1e-4)
                loss = PENALTY * -torch.log1p(-p_call)
            (loss / GRAD_ACCUM).backward()
            log.append({"kind": kind, "loss": round(loss.item(), 4), "tokens": len(ids)})
        except torch.OutOfMemoryError:
            oom += 1                                    # too long for this GPU: skip, keep training
            lp = loss = None
            opt.zero_grad(set_to_none=True)             # drop a half-done backward of this example
            torch.cuda.empty_cache()
            print(f"  skipped one {kind} example of {len(ids)} tokens (out of memory)", flush=True)
        if n % GRAD_ACCUM == 0 or n == len(items) * EPOCHS:
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step(); sched.step(); opt.zero_grad()
        if n % 25 == 0:
            recent = log[-25:]
            pl = [r["loss"] for r in recent if r["kind"] == "pos"]
            nl = [r["loss"] for r in recent if r["kind"] == "neg"]
            print(f"  step {n}/{len(items) * EPOCHS}  pos loss {sum(pl) / max(len(pl), 1):.3f}"
                  f"  neg loss {sum(nl) / max(len(nl), 1):.3f}  {(time.time() - t0) / 60:.1f} min", flush=True)

local = f"/content/adapters_tmp/{name}"
shutil.rmtree(local, ignore_errors=True)
model.save_pretrained(local)
info = {"fold": args.fold, "test_tasks": D.fold_tasks(args.fold), "positives": n_pos, "negatives": n_neg,
        "skipped": skipped, "skipped_oom": oom, "limit": args.limit, "precision": PRECISION, "gpu": torch.cuda.get_device_name(0),
        "penalty": PENALTY, "lora_r": LORA_R, "lr": LR, "epochs": EPOCHS, "max_train_len": MAX_LEN,
        "minutes": round((time.time() - t0) / 60, 1), "sec_per_example": round((time.time() - t0) / max(n, 1), 2),
        "steps": log}
json.dump(info, open(f"{local}/train_log.json", "w"))
dst = os.path.join(args.out, name)
shutil.rmtree(dst, ignore_errors=True)
shutil.copytree(local, dst)
for f in os.listdir(local):                    # the copy on Drive must match, byte count by byte count
    assert os.path.getsize(f"{dst}/{f}") == os.path.getsize(f"{local}/{f}"), f"copy of {f} is incomplete"
print(f"saved {dst} ({PRECISION}) after {(time.time() - t0) / 60:.1f} min")
