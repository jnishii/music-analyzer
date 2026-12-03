DATA=../data

annotator:
	.venv/bin/python scripts/transcribe/annotator.py --browser safari --port 8090 --dir ./data

viewer:
	.venv/bin/python scripts/performance/score_viewer.py --browser safari

performance:
	.venv/bin/python scripts/performance/performance_app.py --browser safari
