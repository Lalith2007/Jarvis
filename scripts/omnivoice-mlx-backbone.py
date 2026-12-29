#!/usr/bin/env python3
"""Offline pinned OmniVoice backbone comparison, one resident Qwen block at a time.

Run each engine in a separate process using the reviewed local Studio Python closure.
Default: one synthetic bidirectional forward pass. --turns runs bounded resident
MLX or stock MPS/FP16 with the pinned Torch encoder/decoder and no voice profile.
"""
import argparse
import json
import math
import re
import resource
import struct
import time
from pathlib import Path

import numpy as np
from tokenizers import Tokenizer

PIN = 'c5fdb5ccb189668d56333f77ba2629f4cd7535f4'
WHISPER_PIN = 'a4aaeec0636e6fef84abdcbe3544cb2bf7e9f6fb'


def run(snapshot, engine):
    cfg = json.loads((snapshot / 'config.json').read_bytes())
    qwen = cfg['llm_config']
    books, vocab = cfg['num_audio_codebook'], cfg['audio_vocab_size']
    if (snapshot.name, qwen['model_type'], qwen['num_hidden_layers'], books, vocab) != (PIN, 'qwen3', 28, 8, 1025):
        raise ValueError('Not the pinned OmniVoice backbone')
    with (snapshot / 'model.safetensors').open('rb') as file:
        size, = struct.unpack('<Q', file.read(8))
        if not 0 < size <= 1024 * 1024:
            raise ValueError('Unexpected checkpoint header')
        header = json.loads(file.read(size))

        def load(name, row=None):
            entry = header[name]
            shape = entry['shape']
            dtype = {'F32': '<f4', 'I64': '<i8'}[entry['dtype']]
            start, end = entry['data_offsets']
            if row is not None:
                stride = shape[1] * np.dtype(dtype).itemsize
                start += row * stride
                end = start + stride
                shape = shape[1:]
            file.seek(8 + size + start)
            return np.frombuffer(file.read(end - start), dtype=dtype).reshape(shape).copy()

        if engine == 'torch':
            import torch
            from transformers.models.qwen3.configuration_qwen3 import Qwen3Config
            from transformers.models.qwen3.modeling_qwen3 import Qwen3DecoderLayer, Qwen3RMSNorm, Qwen3RotaryEmbedding

            torch.set_num_threads(2)
            torch.set_grad_enabled(False)
            args = Qwen3Config(**qwen, attn_implementation='eager')
            block = Qwen3DecoderLayer(args, 0).eval()
            rotary = Qwen3RotaryEmbedding(args)
            norm = Qwen3RMSNorm(args.hidden_size, eps=args.rms_norm_eps)
            array = torch.from_numpy

            def layer(x, weights):
                block.load_state_dict({key: array(value) for key, value in weights})
                positions = torch.arange(x.shape[1]).unsqueeze(0)
                return block(x, position_embeddings=rotary(x, positions))

            def project(x, norm_weight, head):
                norm.load_state_dict({'weight': array(norm_weight)})
                return (norm(x) @ array(head).T).numpy()

            memory = lambda: None
        else:
            import mlx.core as mx
            import mlx.nn as nn
            from mlx_lm.models.qwen3 import ModelArgs, TransformerBlock

            args = ModelArgs.from_dict({**qwen, 'rope_theta': qwen['rope_parameters']['rope_theta']})
            block = TransformerBlock(args)
            norm = nn.RMSNorm(args.hidden_size, eps=args.rms_norm_eps)
            array = mx.array
            mx.reset_peak_memory()

            def layer(x, weights):
                block.load_weights([(key, array(value)) for key, value in weights], strict=True)
                result = block(x)  # Missing mask here means full bidirectional attention.
                mx.eval(result)
                return result

            def project(x, norm_weight, head):
                norm.load_weights([('weight', array(norm_weight))], strict=True)
                return np.array(norm(x) @ array(head).T)

            memory = mx.get_peak_memory

        start = time.perf_counter()
        tokenizer = Tokenizer.from_file(str(snapshot / 'tokenizer.json'))
        ids = tokenizer.encode('Synthetic audio-token compatibility check.').ids
        offsets = load('codebook_layer_offsets')
        assert np.array_equal(offsets, np.arange(books) * vocab)
        rows = [load('llm.embed_tokens.weight', token) for token in ids]
        for step in range(4):
            codes = offsets + (cfg['audio_mask_id'] if step > 1 else 17 + np.arange(books) + step)
            rows.append(sum(load('audio_embeddings.weight', code) for code in codes))
        x = array(np.stack(rows)[None])
        for number in range(28):
            prefix = f'llm.layers.{number}.'
            x = layer(x, [(key.removeprefix(prefix), load(key)) for key in header if key.startswith(prefix)])
        logits = project(x[:, -4:, :], load('llm.norm.weight'), load('audio_heads.weight')).reshape(4, books, vocab)
        assert np.isfinite(logits).all()
        print(json.dumps({'engine': engine, 'layers': 28, 'forward_ms_including_reads': round((time.perf_counter() - start) * 1000, 2),
                          'max_rss_bytes_macos': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                          'mlx_peak_allocation_bytes': memory(), 'text_ids': ids, 'top_tokens': logits.argmax(-1).tolist()}))
        return logits


def resident_mlx(snapshot, config):
    import mlx.core as mx
    import mlx.nn as nn
    from mlx_lm.models.qwen3 import ModelArgs, TransformerBlock
    from safetensors import safe_open

    qwen = config['llm_config']
    args = ModelArgs.from_dict({**qwen, 'rope_theta': qwen['rope_parameters']['rope_theta']})
    mx.reset_peak_memory()
    mx.set_cache_limit(64 * 1024**2)
    blocks = []
    path = str(snapshot / 'model.safetensors')
    def convert(value):
        return mx.array(value.astype(np.float16))

    # Drop each FP32 source mapping after materializing its independent FP16
    # block. A single open mapping kept earlier layers resident during load.
    for number in range(qwen['num_hidden_layers']):
        prefix = f'llm.layers.{number}.'
        block = TransformerBlock(args)
        with safe_open(path, framework='numpy') as weights:
            block.load_weights([(key.removeprefix(prefix), convert(weights.get_tensor(key)))
                                for key in weights.keys() if key.startswith(prefix)], strict=True)
            mx.eval(block.parameters())
        blocks.append(block)
    with safe_open(path, framework='numpy') as weights:
        norm = nn.RMSNorm(args.hidden_size, eps=args.rms_norm_eps)
        norm.load_weights([('weight', convert(weights.get_tensor('llm.norm.weight')))], strict=True)
        head = convert(weights.get_tensor('audio_heads.weight'))
        audio = convert(weights.get_tensor('audio_embeddings.weight'))
        offsets = mx.array(weights.get_tensor('codebook_layer_offsets').astype(np.int32))[:, None]
        mx.eval(norm.parameters(), head, audio, offsets)

    def synthesize(prepared, positions, config):
        books, vocab, mask = 8, 1025, 1024
        inputs = prepared['input_ids'][0, :, :-positions].numpy()
        length = int((~prepared['audio_mask'][0, :-positions]).sum())
        ids = inputs[0, :length]
        with safe_open(path, framework='numpy') as weights:
            embedding = weights.get_slice('llm.embed_tokens.weight')
            prefix = convert(np.concatenate([embedding[int(i):int(i) + 1] for i in ids], axis=0))
        if length < inputs.shape[-1]:
            reference = mx.array(inputs[:, length:].astype(np.int32))
            prefix = mx.concatenate([prefix, audio[offsets + reference].sum(axis=0)], axis=0)
        tokens = mx.full((books, positions), mask, dtype=mx.int32)
        layer_penalty = mx.arange(books, dtype=mx.float32)[:, None] * config.layer_penalty_factor
        rng = np.random.default_rng(1931)

        def logits(hidden):
            # Materialize one quarter of the backbone at a time. Keep the
            # conditional and unconditional activation graphs disjoint.
            for index, block in enumerate(blocks, 1):
                hidden = block(hidden)
                if index % 7 == 0:
                    mx.eval(hidden)
            target = (norm(hidden[:, -positions:]) @ head.T).astype(mx.float32)
            return target.reshape(positions, books, vocab).transpose(1, 0, 2)

        from omnivoice.models.omnivoice import _get_time_steps

        schedule = _get_time_steps(0.0, 1.0, config.num_step + 1, config.t_shift).tolist()
        remaining = books * positions
        for step in range(config.num_step):
            if not remaining:
                break
            target = audio[offsets + tokens].sum(axis=0)
            c = logits(mx.concatenate([prefix, target], axis=0)[None])
            mx.eval(c)
            u = logits(target[None])
            c -= mx.logsumexp(c, axis=-1, keepdims=True)
            u -= mx.logsumexp(u, axis=-1, keepdims=True)
            guided = c + config.guidance_scale * (c - u)
            candidates = (guided - mx.logsumexp(guided, axis=-1, keepdims=True))[..., :mask]
            values = mx.argmax(candidates, axis=-1).astype(mx.int32)
            scores = (mx.max(candidates, axis=-1) - layer_penalty) / config.position_temperature
            if remaining:
                scores += mx.array(rng.gumbel(size=tokens.shape).astype(np.float32))
            scores = mx.where(tokens == mask, scores, -mx.inf).reshape(-1)
            k = remaining if step == config.num_step - 1 else min(
                remaining, math.ceil(books * positions * (schedule[step + 1] - schedule[step])))
            if k == remaining:
                # Every remaining position wins. No confidence ranking or sort needed.
                tokens = mx.where(tokens == mask, values, tokens)
                remaining = 0
                mx.eval(tokens)
            elif k:
                # argsort keeps the selection on-device; one evaluation per step bounds the lazy graph.
                rank = mx.argsort(mx.argsort(-scores))
                tokens = mx.where((rank < k).reshape(tokens.shape), values, tokens)
                remaining -= k
                mx.eval(tokens)

        result = np.array(tokens)
        if remaining or not np.all((result >= 0) & (result < mask)):
            raise RuntimeError('Invalid generated tokens')
        return result

    return synthesize, mx.get_peak_memory


def run_turns(snapshot, engine, whisper, synthetic_reference=None, codec_threads=2, release_stt=False):
    import hashlib
    from unittest.mock import patch
    from types import SimpleNamespace

    import torch
    from omnivoice.models.omnivoice import GenerationTask, OmniVoice, OmniVoiceConfig, OmniVoiceGenerationConfig
    from omnivoice.utils.duration import RuleDurationEstimator
    from transformers import AutoFeatureExtractor, AutoTokenizer, HiggsAudioV2TokenizerModel

    config = json.loads((snapshot / 'config.json').read_bytes())
    codec_path = snapshot / 'audio_tokenizer'
    if (snapshot.name != PIN or config['llm_config']['num_hidden_layers'] != 28
            or config['num_audio_codebook'] != 8 or config['audio_vocab_size'] != 1025
            or config['audio_mask_id'] != 1024
            or json.loads((codec_path / 'config.json').read_bytes())['model_type'] != 'higgs_audio_v2_tokenizer'):
        raise ValueError('Not the reviewed OmniVoice checkpoint and codec')
    if whisper is not None and whisper.name != WHISPER_PIN:
        raise ValueError('Not the pinned Whisper snapshot')
    torch.set_grad_enabled(False)
    torch.set_num_threads(codec_threads)
    def measure(phase):
        if engine != 'mlx':
            return
        import mlx.core as mx
        print(json.dumps({'phase': phase, 'rss_peak_bytes': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                          'active_bytes': mx.get_active_memory(), 'cached_bytes': mx.get_cache_memory(),
                          'peak_bytes': mx.get_peak_memory()}), flush=True)

    measure('imports')
    start = time.perf_counter()
    if engine == 'mlx':
        model = SimpleNamespace(text_tokenizer=AutoTokenizer.from_pretrained(snapshot, local_files_only=True),
                                config=OmniVoiceConfig.from_dict(config), device='cpu',
                                duration_estimator=RuleDurationEstimator())
        synthesize, allocation = resident_mlx(snapshot, config)
        measure('backbone')
        codec = HiggsAudioV2TokenizerModel.from_pretrained(codec_path, local_files_only=True).eval()
    else:
        model = OmniVoice.from_pretrained(snapshot, local_files_only=True, device_map='mps', dtype=torch.float16).eval()
        codec = model.audio_tokenizer.eval()
        torch.mps.synchronize()
        allocation = torch.mps.driver_allocated_memory
    load = time.perf_counter() - start
    measure('codec')
    rate = AutoFeatureExtractor.from_pretrained(codec_path, local_files_only=True).sampling_rate
    generation = OmniVoiceGenerationConfig(num_step=16, guidance_scale=2.0)
    short = 'The systems are ready.'
    long = ('The systems are ready. The next check will measure whether this longer sentence can be synthesized '
            'while the same model remains loaded between turns.')
    print(json.dumps({'engine': engine, 'codec_threads': codec_threads, 'cold_load_s': round(load, 3), 'sample_rate': rate,
                      'precision': 'FP16', 'steps': generation.num_step, 'guidance': generation.guidance_scale}), flush=True)
    reference = None
    ref_text = None
    if synthetic_reference:
        import wave
        with wave.open(str(synthetic_reference), 'rb') as wav:
            if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, rate) or not 0 < wav.getnframes() <= 5 * rate:
                raise ValueError('Expected short mono synthetic PCM')
            reference = torch.tensor(np.frombuffer(wav.readframes(wav.getnframes()), '<i2').astype(np.float32) / 32768)[None, None]
        ref_text = 'This is a synthetic sample for the local audio test.'
    for turn, text in enumerate((short, long, short), 1):
        if release_stt and turn > 1:
            # Single-user probe only. Never evict an active Studio model.
            import gc
            import mlx.core as mx
            from mlx_whisper.transcribe import ModelHolder
            ModelHolder.model = ModelHolder.model_path = None
            gc.collect()
            mx.clear_cache()
        start = time.perf_counter()
        ref = codec.encode(reference).audio_codes[0].cpu() if reference is not None else None
        condition = time.perf_counter() - start
        measure('conditioned')
        positions = OmniVoice._estimate_target_tokens(model, text, ref_text, ref.shape[-1] if ref is not None else None)
        if not 1 <= positions <= 512:
            raise ValueError('Synthetic utterance exceeds probe bound')
        if engine == 'mlx':
            inputs = OmniVoice._prepare_inference_inputs(model, text, positions, lang='en', ref_text=ref_text, ref_audio_tokens=ref)
            codes = torch.from_numpy(synthesize(inputs, positions, generation)).long()
        else:
            torch.manual_seed(1931)
            task = GenerationTask(1, [text], [positions], ['en'], [None], [ref_text], [ref], [None])
            if reference is None:
                codes = model._generate_iterative(task, generation)[0].cpu()
            else:
                rng = np.random.default_rng(1931)

                def shared_draw(scores, temperature):
                    if tuple(scores.shape) != (1, 8, positions):
                        raise ValueError('Unexpected sampling contract')
                    noise = torch.from_numpy(rng.gumbel(size=scores.shape).astype(np.float32))
                    return scores / temperature + noise.to(scores.device)

                with patch('omnivoice.models.omnivoice._gumbel_sample', shared_draw):
                    codes = model._generate_iterative(task, generation)[0].cpu()
            torch.mps.synchronize()
        generate = time.perf_counter() - start
        measure('generated')
        pcm = codec.decode(codes.unsqueeze(0)).audio_values.float()
        if not torch.isfinite(pcm).all() or not pcm.abs().max() > 0:
            raise RuntimeError('Invalid decoded PCM')
        decode_complete = time.perf_counter()
        if decode_complete - start >= 45:
            raise TimeoutError('Synthetic turn exceeded the production synthesis deadline')
        # The native playback contract consumes one complete WAV, not frames
        # from an intermediate denoising step. No file or audio device access.
        import io
        import wave
        wav_buffer = io.BytesIO()
        with wave.open(wav_buffer, 'wb') as output:
            output.setparams((1, 2, rate, 0, 'NONE', 'not compressed'))
            output.writeframes((pcm.clamp(-1, 1) * 32767).short().numpy().astype('<i2').tobytes())
        wav_ready = time.perf_counter()
        measure('wav')
        if wav_ready - start >= 45:
            raise TimeoutError('Synthetic WAV exceeded the production deadline')
        reencoded = codec.encode(pcm).audio_codes
        if reencoded.shape[:2] != (1, 8) or not torch.all((reencoded >= 0) & (reencoded < 1024)):
            raise RuntimeError('Unexpected encoder output')
        encoder_complete = time.perf_counter()
        stats = {'turn': turn, 'through_pcm_s': round(decode_complete - start, 3),
                 'wav_ready_s': round(wav_ready - start, 3), 'release_stt': release_stt,
                 'codes_sha256': hashlib.sha256(codes.numpy().tobytes()).hexdigest(),
                 'pcm_sha256': hashlib.sha256(pcm.numpy().tobytes()).hexdigest(),
                 'fresh_condition_s': round(condition, 3), 'audio_positions': positions, 'pcm_seconds': round(pcm.numel() / rate, 3),
                 'generate_s': round(generate, 3), 'decode_s': round(decode_complete - start - generate, 3),
                 'encode_s': round(encoder_complete - wav_ready, 3)}
        if whisper is not None:
            import mlx_whisper
            from scipy.signal import resample_poly

            divisor = math.gcd(rate, 16000)
            samples = resample_poly(pcm.squeeze().numpy(), 16000 // divisor, rate // divisor)
            recognized = mlx_whisper.transcribe(samples, path_or_hf_repo=str(whisper), language='en',
                                                verbose=None, condition_on_previous_text=False, temperature=0.0)
            stats['stt_exact_words'] = re.findall(r"\w+", recognized['text'].casefold()) == re.findall(r"\w+", text.casefold())
            stats['stt_s_including_setup'] = round(time.perf_counter() - encoder_complete, 3)
        print(json.dumps({**stats, 'total_turn_s': round(time.perf_counter() - start, 3),
                          'rss_peak_bytes': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                          'mlx_peak_or_mps_driver_bytes': allocation()}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('engine', choices=['torch', 'mlx', 'mps'])
    parser.add_argument('snapshot', type=Path)
    parser.add_argument('output', type=Path, nargs='?')
    parser.add_argument('--turns', action='store_true')
    parser.add_argument('--codec-threads', type=int, choices=(2, 4), default=2)
    parser.add_argument('--whisper', type=Path, help='Optional pinned local Whisper snapshot; --turns only')
    parser.add_argument('--synthetic-reference', type=Path, help='Synthetic test sentence only; never use owner audio')
    parser.add_argument('--release-stt', action='store_true', help='Drop probe Whisper weights before each new synthesis')
    args = parser.parse_args()
    if args.release_stt and not (args.turns and args.whisper and args.engine == 'mlx'):
        parser.error('--release-stt requires mlx --turns --whisper')
    if args.turns and args.engine in ('mlx', 'mps') and args.output is None:
        run_turns(args.snapshot, args.engine, args.whisper, args.synthetic_reference, args.codec_threads, args.release_stt)
    elif not args.turns and args.whisper is None and args.engine in ('torch', 'mlx') and args.output is not None:
        np.save(args.output, run(args.snapshot, args.engine), allow_pickle=False)
    else:
        parser.error('Use --turns for mlx/mps without an output file, or provide a forward-pass output for torch/mlx.')
