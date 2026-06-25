"""Web front end — a FastAPI app exposing the bbapp core as a JSON API and
serving a single-page UI. Run:  python -m bbapp.web

Stack choice: FastAPI + vanilla HTML/CSS/JS. It reuses the Python core with zero
porting and needs no JS build toolchain — the lowest-friction path to a real,
runnable UI on this headless core.
"""
