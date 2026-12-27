# Live electricity demand forecaster

Forecasts tomorrow's hourly electricity demand for the California grid (CISO), saves each forecast before the outcome is known, and scores it against actual demand.

The current model is a baseline: demand will match the same hour last week. The 90% range comes from that baseline's recent errors.

## Run it

Requires Python 3.9 or newer. There are no packages to install on Mac or Linux. On Windows, first run `pip install tzdata`.

1. Get a free API key at https://www.eia.gov/opendata/
2. Set the key:
   - Mac or Linux: `export EIA_API_KEY="your-key"`
   - Windows PowerShell: `$env:EIA_API_KEY="your-key"`
3. Run `python forecast.py run` to save tomorrow's forecast.
4. From the next day on, run `python forecast.py score`.

## Run it automatically

1. Create an empty public GitHub repository.
2. In this folder, run:

   ```
   git init -b main
   git add .
   git commit -m "Start demand forecaster"
   git remote add origin YOUR_REPOSITORY_URL
   git push -u origin main
   ```

3. In the repository, open Settings > Secrets and variables > Actions. Add a secret named `EIA_API_KEY`.
4. Open Actions > Daily forecast > Run workflow to test it.

It then runs every day and commits the new forecast. Never put the API key in a file.

## Limitations

- The baseline ignores weather and holidays.
- EIA can revise recent demand figures, so scores may change slightly.
