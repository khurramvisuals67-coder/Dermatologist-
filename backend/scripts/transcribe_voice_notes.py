"""Transcribe the clinic voice notes LOCALLY with faster-whisper and write drafts for clinic review.
Nothing here is shown to patients: the output is a draft text file that the clinic must review first.

    pip install faster-whisper
    python scripts/transcribe_voice_notes.py /path/to/voice_notes_folder  [--model small]

Output: docs/voice_note_transcripts/<name>.txt  (status: NEEDS_REVIEW, languages Urdu/English mixed)
"""
import sys
from pathlib import Path

from faster_whisper import WhisperModel

src = Path(sys.argv[1])
model_name = sys.argv[sys.argv.index("--model") + 1] if "--model" in sys.argv else "small"
out = Path(__file__).resolve().parents[2] / "docs" / "voice_note_transcripts"
out.mkdir(parents=True, exist_ok=True)
model = WhisperModel(model_name, compute_type="int8")
for f in sorted(list(src.glob("*.ogg")) + list(src.glob("*.opus")) + list(src.glob("*.mp3")) + list(src.glob("*.m4a"))):
    segs, info = model.transcribe(str(f), task="transcribe")
    text = " ".join(s.text.strip() for s in segs)
    (out / f"{f.stem}.txt").write_text(f"STATUS: NEEDS_REVIEW (machine transcript, detected language: {info.language})\nSOURCE: {f.name}\n\n{text}\n", encoding="utf-8")
    print("wrote", f.stem)
