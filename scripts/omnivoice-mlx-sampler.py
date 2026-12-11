#!/usr/bin/env python3
"""Offline component probe of the pinned OmniVoice sampler; never generates audio.

Use the reviewed local Studio Python closure. Run reference and MLX in separate
processes with `torch` / `mlx` and the exact cached snapshot path as arguments.
Synthetic logits are identical in the two processes; no voice profile is read.
"""
import argparse
import hashlib
import json
import math
import struct
import time
from pathlib import Path

import numpy as np

PIN = 'c5fdb5ccb189668d56333f77ba2629f4cd7535f4'
BOOKS, POSITIONS, VOCAB, MASK = 8, 16, 1025, 1024


def contract(snapshot):
    config = json.loads((snapshot / 'config.json').read_bytes())
    codec = json.loads((snapshot / 'audio_tokenizer/config.json').read_bytes())
    if (snapshot.name != PIN or config['num_audio_codebook'] != BOOKS or config['audio_mask_id'] != MASK
            or config['audio_vocab_size'] != VOCAB or config['llm_config']['model_type'] != 'qwen3'
            or config['llm_config']['num_hidden_layers'] != 28 or codec['model_type'] != 'higgs_audio_v2_tokenizer'):
        raise ValueError('Not the pinned OmniVoice architecture')
    with (snapshot / 'model.safetensors').open('rb') as file:
        size = struct.unpack('<Q', file.read(8))[0]
        if size > 1024 * 1024:
            raise ValueError('Unexpected safetensors header size')
        header = json.loads(file.read(size))
        heads = header['audio_heads.weight']
        if heads['dtype'] != 'F32' or heads['shape'] != [BOOKS * VOCAB, 1024]:
            raise ValueError('Unexpected projection layout')
        # Only one row per codebook. No transformer weights or decoder loaded.
        rows = []
        for book in range(BOOKS):
            file.seek(8 + size + heads['data_offsets'][0] + book * VOCAB * 1024 * 4)
            rows.append(np.frombuffer(file.read(1024 * 4), dtype='<f4'))
    return np.stack(rows), len(header) - int('__metadata__' in header), codec['model_type']


def probe(engine, rows):
    if engine == 'mlx':
        import mlx.core as mx

        mx.reset_peak_memory()
        array = mx.array
        log_softmax = lambda x: x - mx.logsumexp(x, axis=-1, keepdims=True)
        argmax = lambda x: mx.argmax(x, axis=-1)
        maximum = lambda x: mx.max(x, axis=-1)
        top = lambda x, k: mx.argpartition(-x, k - 1)[:k]
        dtype = mx.float16
        memory = lambda: mx.get_peak_memory()
    else:
        import torch

        torch.set_num_threads(1)
        array = torch.from_numpy
        log_softmax = lambda x: torch.log_softmax(x, dim=-1)
        argmax = lambda x: torch.argmax(x, dim=-1)
        maximum = lambda x: torch.amax(x, dim=-1)
        top = lambda x, k: torch.topk(x, k).indices
        dtype = torch.float16
        memory = lambda: None

    def numpy(value):
        return np.asarray(value)

    converted = array(rows).astype(dtype) if engine == 'mlx' else array(rows).to(dtype)
    projection = hashlib.sha256(numpy(converted).tobytes()).hexdigest()
    rng = np.random.default_rng(1931)
    t = np.arange(18, dtype=np.float32) / np.float32(17)
    # Pinned default t_shift=0.1; `_get_time_steps` called with num_step=16+1.
    t = 0.1 * t / (1 - 0.9 * t)
    layer_penalty = np.arange(BOOKS, dtype=np.float32)[:, None] * 5
    committed = np.full((BOOKS, POSITIONS), MASK, dtype=np.int32)
    trace = hashlib.sha256()
    remaining, active = committed.size, 0
    elapsed = 0.0
    for step in range(16):
        k = remaining if step == 15 else min(math.ceil(committed.size * float(t[step + 1] - t[step])), remaining)
        if not k:
            continue
        logits = rng.standard_normal((2, BOOKS, POSITIONS, VOCAB), dtype=np.float32)
        noise = rng.gumbel(size=committed.shape).astype(np.float32)
        start = time.perf_counter()
        c, u = log_softmax(array(logits[0])), log_softmax(array(logits[1]))
        guided = log_softmax(c + 2.0 * (c - u))
        # Mask token is the last vocabulary entry. Pinned class temperature is zero.
        candidates = guided[..., :MASK]
        predictions = argmax(candidates)
        scores = (maximum(candidates) - array(layer_penalty)) / 5.0 + array(noise)
        update_scores = scores + array(np.where(committed == MASK, np.float32(0), np.float32(-np.inf)))
        positions = np.sort(numpy(top(update_scores.reshape(-1), k)).astype('<i4'))
        values = numpy(predictions).reshape(-1)[positions].astype('<i4')
        elapsed += time.perf_counter() - start
        if np.any(committed.reshape(-1)[positions] != MASK):
            raise RuntimeError('Selected position was already filled')
        committed.reshape(-1)[positions] = values
        trace.update(positions.tobytes() + values.tobytes())
        remaining -= k
        active += 1
    if remaining or np.any(committed == MASK):
        raise RuntimeError('Incomplete mask schedule')
    return {'position_and_token_sha256': trace.hexdigest(), 'projection_slice_fp16_sha256': projection,
            'configured_steps': 16, 'active_steps': active, 'sampler_ms': round(elapsed * 1000, 2),
            'mlx_peak_bytes': memory()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('engine', choices=('torch', 'mlx'))
    parser.add_argument('snapshot', type=Path)
    args = parser.parse_args()
    from tokenizers import Tokenizer

    rows, tensors, audio_tokenizer = contract(args.snapshot)
    tokenizer = Tokenizer.from_file(str(args.snapshot / 'tokenizer.json'))
    ids = np.array(tokenizer.encode('Synthetic component check.').ids, dtype='<i4')
    print(json.dumps({'engine': args.engine, 'checkpoint': PIN, 'tensors': tensors, 'audio_tokenizer': audio_tokenizer,
                      'text_tokenizer_sha256': hashlib.sha256(ids.tobytes()).hexdigest(),
                      **probe(args.engine, rows)}))


if __name__ == '__main__':
    main()
