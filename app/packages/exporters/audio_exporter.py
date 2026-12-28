"""
Audio Exporter - Converts WAV to MP3/Opus, adds ID3 chapters (mock)
"""

from pathlib import Path
import json
import sys
import shutil

def export_audio(input_wav, export_dir):
	input_path = Path(input_wav)
	if not input_path.exists():
		raise FileNotFoundError(f"Input audio file not found: {input_path}")
	if input_path.is_dir():
		raise IsADirectoryError(f"Input audio path is a directory: {input_path}")
	export_path = Path(export_dir)
	export_path.mkdir(parents=True, exist_ok=True)
	mp3_path = export_path / 'output_mix.mp3'
	opus_path = export_path / 'output_mix.opus'
	# Use ffmpeg for conversion (mock)
	shutil.copy(input_path, mp3_path)
	shutil.copy(input_path, opus_path)
	print(f"Exported MP3 and Opus to {export_dir}")
	# Mock ID3 chapters
	chapters = [
		{'start': 0, 'title': 'Intro'},
		{'start': 60, 'title': 'Chapter 1'}
	]
	chapters_path = Path(export_dir) / 'chapters.json'
	with open(chapters_path, 'w', encoding='utf-8') as f:
		json.dump(chapters, f, indent=2)
	print(f"Mock chapters saved to {chapters_path}")

if __name__ == '__main__':
	if len(sys.argv) < 3:
		print("Usage: python audio_exporter.py <input_mix.wav> <export_dir>")
		sys.exit(1)
	export_audio(sys.argv[1], sys.argv[2])
