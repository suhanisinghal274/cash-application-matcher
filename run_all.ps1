# Rebuild everything from scratch (about 5 minutes on a laptop).
python -m cashapp.generate_data
python -m cashapp.evaluate
python -m cashapp.build_db
python analysis/apple_working_capital.py   # needs $env:SEC_USER_AGENT on first run
# Optional, needs Claude credentials (ant auth login, or ANTHROPIC_API_KEY):
# python -m cashapp.review_assistant --limit 60
# Dashboard:
# streamlit run app/streamlit_app.py
