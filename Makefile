DATA=../data

editor:
	.venv/bin/python scripts/transcribe/editor.py --browser safari

viewer:
	.venv/bin/python scripts/performance/score_viewer.py --browser safari
