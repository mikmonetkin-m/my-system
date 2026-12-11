---
name: transcribe
description: Transcribe audio or video files (voice messages .ogg/.opus, .m4a, .mp3, .wav, .mp4, etc.) to text locally with whisper.cpp. Use when the user gives an audio/video file or asks to transcribe, "расшифровать", "перевести голосовое в текст", or work with the contents of a recording.
---

# Transcribe audio with local Whisper

Local, free whisper.cpp install lives in `D:\Claude\whisper` (model `ggml-small-q5_1`, CPU only).

## Run

```powershell
& 'D:\Claude\whisper\transcribe.ps1' '<path to file>'
```

Options:
- several files: pass several paths
- `-Lang auto` — autodetect language (default `ru`); or `-Lang en` etc.
- `-Timestamps` — output with `[00:00:00.000 --> ...]` timestamps
- `-Model 'D:\Claude\whisper\models\<file>.bin'` — another model, if downloaded

The transcript is printed to stdout and saved as `<name>.txt` next to the source file. Lines like `read_audio_data: ...` on stderr are normal progress output.

Speed: roughly real-time on this laptop (1 min audio ≈ 1 min). For long recordings (>10 min) run in background and tell the user.

## After transcribing

Do what the user asked with the text (summary, tasks, reply, etc.). Whisper may misspell names and terms (e.g. "уиспер" instead of "Whisper") — fix obvious ones silently in summaries, but quote the raw transcript as-is if the user asks for the exact text.
