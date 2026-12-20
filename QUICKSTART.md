# Run the three-way match in two minutes

1. Unzip the project and open the project folder in Terminal.
2. Run `python3 server.py`, then open `http://localhost:8000` in your browser.
3. Click **Run built-in sample**, or choose the three CSV files from `data/sample` and click **Run three-way match**. Never select `expected_results.csv` as an input.
4. Expect **12 invoice lines · 4 matches · 8 for review**.
5. Click **View INV-010** to inspect both flags. Add a review note and select **Record decision**. That does not pay an invoice.
