DATA=../data

annotator:
	.venv/bin/python scripts/transcribe/annotator.py --browser safari

viewer:
	.venv/bin/python scripts/performance/score_viewer.py --browser safari
