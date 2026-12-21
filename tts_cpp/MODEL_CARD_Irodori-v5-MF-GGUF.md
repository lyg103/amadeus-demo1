---
license: mit
base_model:
  - Aratako/Irodori-TTS-v5-Small-MF
  - Aratako/Semantic-DACVAE-Japanese-32dim
base_model_relation: quantized
pipeline_tag: text-to-speech
language:
  - ja
tags:
  - gguf
  - ggml
  - speech.cpp
  - irodori-tts
---

# Irodori-TTS-v5-Small-MF GGUF for speech.cpp

These files run only in [speech.cpp](https://github.com/nyosegawa/speech.cpp) 0.16.0 or later. Their layout is speech.cpp's own, so llama.cpp, LM Studio, Ollama and other programs that read GGUF cannot run them.

Each file holds Aratako's [Irodori-TTS](https://github.com/Aratako/Irodori-TTS) v5-Small-MF and its codec,
Semantic-DACVAE-Japanese-32dim. v5-Small-MF is v5-Small distilled with MeanFlow: it speaks Japanese in 4 sampling steps,
with the guidance learned into the model, in the voice of a reference recording or in a voice the model chooses. Tags
written in the text direct how each part is spoken, a description in words gives the way of speaking, a paragraph of up
to a minute is one request, and a request can continue a recording in its voice. It takes no description of the voice
in words: the model was not trained with one.

## Use

Install speech.cpp ([install](https://github.com/nyosegawa/speech.cpp#install)), then:

```sh
# A voice file from a reference recording, then a sentence with a tag and a way of speaking in that voice
speech voice irodori-tts-v5-mf me.wav me.voice.gguf
speech tts irodori-tts-v5-mf --add-voice me=me.voice.gguf --voice me --instructions "明るく元気な話し方" -o out.wav \
    "[cheerful, animated]おはようございます！今日も一日、よろしくお願いします。"

# Speech that continues out.wav, in its voice
speech tts irodori-tts-v5-mf --voice none --original-audio out.wav --original-text "おはようございます！今日も一日、よろしくお願いします。" -o next.wav "まずは天気から見ていきましょう。"

# A page on which to try it, and OpenAI's speech API
speech serve irodori-tts-v5-mf --open
```

`irodori-tts-v5-mf` is the name speech.cpp gives this model; `speech` fetches the Q8_0 file from this repository the first time, and `irodori-tts-v5-mf:f16` or another type of the table below fetches that type instead. A path to the
downloaded file works as well. The tags, the voices, the options, the worker and the HTTP API are in speech.cpp's documentation:
[Irodori-TTS](https://github.com/nyosegawa/speech.cpp/blob/main/docs/models/irodori-tts.md#irodori-tts-v5), [command line](https://github.com/nyosegawa/speech.cpp/blob/main/docs/cli.md) and [server](https://github.com/nyosegawa/speech.cpp/blob/main/docs/server.md).

## Files

| File | Contents | Size | speech.cpp from | SHA-256 |
|---|---|---|---|---|
| `Irodori-TTS-1.3B-MF-v5-Q8_0.gguf` (the file the name fetches) | the model in Q8_0, 4 MeanFlow steps by default, and the 48 kHz codec in F32 | 1.65 GB (1,647,491,296 bytes) | 0.16.0 | `4f490910588f6ca63165a397c822f7435d438830bbcbb68b36682c96b163d507` |
| `Irodori-TTS-1.3B-MF-v5-F16.gguf` | the model in F16, 4 MeanFlow steps by default, and the 48 kHz codec in F32 | 2.73 GB (2,727,357,792 bytes) | 0.16.0 | `9e4bff4595942fd2ac24fbeb05aeb98a421fd46cafe9ec95dd7c20dbee298b9d` |
| `Irodori-TTS-1.3B-MF-v5-Q6_K.gguf` | the model in Q6_K, 4 MeanFlow steps by default, and the 48 kHz codec in F32 | 1.39 GB (1,386,549,216 bytes) | 0.16.0 | `a95716b6645f68eaa3ddf41e8bdb85f4545f04b3af9fab1ad748e19d430b21e0` |
| `Irodori-TTS-1.3B-MF-v5-Q5_K.gguf` | the model in Q5_K, 4 MeanFlow steps by default, and the 48 kHz codec in F32 | 1.24 GB (1,243,450,720 bytes) | 0.16.0 | `ffec2bbcafd96da287a52aa12925ab77a218fe2dd7fa51d5670598f2f28a291e` |
| `Irodori-TTS-1.3B-MF-v5-Q4_K.gguf` | the model in Q4_K, 4 MeanFlow steps by default, and the 48 kHz codec in F32 | 1.11 GB (1,108,770,528 bytes) | 0.16.0 | `04279db8bf205dbc6a5f03c682c947ff10bf4d21ef78a0654ec7528c3c55d929` |
| `Irodori-TTS-1.3B-MF-v5-Q8_0.gguf.json` | the output of `speech info --json` for the Q8_0 file | 2,107 bytes | | `43f6eca296f46224d0870cc5d258e074c577607fae33a2c08c3deb07f058ba87` |
| `Irodori-TTS-1.3B-MF-v5-F16.gguf.json` | the output of `speech info --json` for the F16 file | 2,106 bytes | | `bdb5ca1cf1453524ebe785eb583723514dfa7a5b21bca8670c7ba7b6b0e89af3` |
| `Irodori-TTS-1.3B-MF-v5-Q6_K.gguf.json` | the output of `speech info --json` for the Q6_K file | 2,107 bytes | | `3a29ef3196fab95f56b84cabc754c69f89779281ac2bb4e9a71b7f2baf8514db` |
| `Irodori-TTS-1.3B-MF-v5-Q5_K.gguf.json` | the output of `speech info --json` for the Q5_K file | 2,107 bytes | | `7a3f11fa7a0f26dd1f773d7fa3aa9bd444e52beef8bf23b4d394dca69a712193` |
| `Irodori-TTS-1.3B-MF-v5-Q4_K.gguf.json` | the output of `speech info --json` for the Q4_K file | 2,107 bytes | | `39d1839401364b0a3d6ff9710a80fe225449cc4d7d863482850a3d8fcce6e21f` |
| `LICENSE-MIT` | the MIT License of the model and the codec | | | |
| `LICENSE-APACHE-2.0` | the Apache License 2.0 of the codec's base model | | | |

In the Q6_K, Q5_K and Q4_K files the matrices whose rows are not whole blocks of 256 values are Q8_0, and the FFN down
projections of the speaker and prefix encoders, whose rows are not whole blocks of 32 either, are F16.

## Voices

- **A reference WAVE file** of at most 120 s, encoded each time it is added.
- **A voice file**, which `speech voice` writes once from one or more references. It carries the codec's hash
  (`67cb1a241c3b75d7…`), so a voice file made for Irodori-TTS v4.1 or v5-Small works with this model too, and one made
  here works with them.
- **`none`**: the model chooses the voice.

`instructions` describes the way of speaking with any of them. `voice_caption` is refused: to speak in a voice described
in words, make a recording of it with `irodori-tts-v5` and its `voice_caption`, and use that recording as the reference.

## Accuracy

Every stage is checked against the official implementation's tensors, dumped on the CPU in float32: the text and style
encoders, the speaker and prefix encoders, each MeanFlow step, the codec and the whole synthesis.

| Check | CPU, F32 | Metal, F32 | RTX 2080, Vulkan |
|---|---|---|---|
| Text and style caption | 110 dB SNR | 64 dB | 62 dB in F32, 64 dB with F16 |
| Each MeanFlow step | 98 dB or more | 53 dB or more | 50 dB or more in F32 |
| Whole synthesis from the official noise | 50 to 108 dB, the official length | 11 to 51 dB, the same length | 11 to 48 dB with F16, the same length |

On a GPU the audio is the same speech rather than the same waveform, since the GPU's matrix kernels round differently.

Each type, measured by speech-bench on an Apple M5 with Metal, on the 20 sentences of speech-bench's
`prompts/speak-ja-JP.json` spoken with seed 1 in a voice file of one reference, and heard by Qwen3-ASR 1.7B. The memory
is the peak memory footprint of `speech`. The CER of one type moves by a point or two from seed to seed, so only a
larger difference tells two types apart. Most of Q4_K's is one long sentence, whose end the recognizer heard as one
word repeated.

| Type | Size | Memory | CER as heard |
|---|---|---|---|
| F16 | 2.73 GB | 2.69 GiB | 3.15% |
| Q8_0 | 1.65 GB | 1.68 GiB | 3.15% |
| Q6_K | 1.39 GB | 1.44 GiB | 1.82% |
| Q5_K | 1.24 GB | 1.31 GiB | 3.15% |
| Q4_K | 1.11 GB | 1.18 GiB | 15.59% |

## Speed

The 20 sentences of speech-bench's `prompts/speak-ja-JP.json` through `speech worker`, in a voice file, one request at a time, with the Q8_0 file at 4 steps and seeds 1 and 2:

| Device | Time to first audio, p50 | Time to first audio, p90 | RTFx |
|---|---|---|---|
| Apple M5, Metal | 0.139 s | 0.224 s | 7.6 |
| RTX 2080, Vulkan | 0.125 s | 0.264 s | 12 |

RTFx is the seconds of audio over the seconds they took, so larger is faster. A paragraph's first audio waits only for
its first sentence.

## Source

Converted by speech.cpp's `reference/irodori-tts-v5/convert.py small-mf`, whose environment pins the official runtime at
[Aratako/Irodori-TTS@2cb61fb](https://github.com/Aratako/Irodori-TTS/tree/2cb61fbec0594815809cb59ed01487b1c7157060),
from [Aratako/Irodori-TTS-v5-Small-MF](https://huggingface.co/Aratako/Irodori-TTS-v5-Small-MF) at `add78d8687cf8b99808ca79adf2212e1c3ee2aa6` and
[Aratako/Semantic-DACVAE-Japanese-32dim](https://huggingface.co/Aratako/Semantic-DACVAE-Japanese-32dim) at
`47376ee24834d7a05a48ebabfe3cde29b3c5e214`, to F32, from which `speech quantize --type <type>` wrote each file. The codec stays F32 in every type.
The checkpoint's weights of the voice description, which the distillation never trained, are left out.

The model it was distilled from is `irodori-tts-v5`, which samples in 40 steps with the guidance's settings and takes a
description of the voice, in [sakasegawa/Irodori-TTS-v5-Small-GGUF](https://huggingface.co/sakasegawa/Irodori-TTS-v5-Small-GGUF).

## License and ethical restrictions

Irodori-TTS v5-Small-MF is Aratako's, released under the MIT License ([LICENSE-MIT](LICENSE-MIT)), with these
ethical restrictions from its model card:

1. **No Impersonation:** Do not use this model to clone or impersonate the voice of any individual (e.g., voice actors,
   celebrities, public figures) without their explicit consent.
2. **No Misinformation:** Do not use this model to generate deepfakes or synthetic speech intended to mislead others or
   spread misinformation.
3. **Voice Generation Disclaimer:** When generating speech without using reference audio, it is possible that the
   generated voice may coincidentally resemble that of a real person. This is strictly a probabilistic artifact within
   the latent space. The model was not trained with the intent of reproducing specific individuals.
4. **Liability Disclaimer:** The developers assume no liability for any misuse of this model. Users are solely
   responsible for ensuring their use of the generated content complies with applicable laws and regulations in their
   jurisdiction.

Semantic-DACVAE-Japanese-32dim is Aratako's, MIT on its model card. It is fine-tuned from Meta's
[facebook/dacvae-watermarked](https://huggingface.co/facebook/dacvae-watermarked), which is under the Apache
License 2.0 ([LICENSE-APACHE-2.0](LICENSE-APACHE-2.0)). The SAM License that a sentence of that card's text names was
corrected to Apache-2.0 in [facebookresearch/dacvae](https://github.com/facebookresearch/dacvae) on 2025-12-19.
