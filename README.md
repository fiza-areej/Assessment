# Server Log Analyzer

A robust, high-performance, and visually stunning server log analyzer built in pure Python 3. It streams log data chunk-by-chunk to consume minimal, constant memory, and parses highly anomalous and corrupted logs gracefully without crashing.

It features:
1. **Interactive Dark Web Dashboard**: Displays real-time charts (latency distribution, error rates, top endpoints, anomalies) and an interactive logs browser with search/filtering capabilities.
2. **Beautiful ANSI Console Dashboard**: Displays colored summaries, latency statistics (avg, p50, p90, p99), slowest endpoints, and malformed samples directly in the shell.
3. **No External Dependencies**: Zero packages to install (`pip-free`). Uses only Python's standard library.

---

## Submission Requirements & How to Run

### Prerequisite
Any machine with **Python 3.8+** installed. No extra dependencies are required.

### 1. Analyze logs using the CLI Dashboard (ANSI Console)
Run the script passing the path to the log file as the first argument:
```bash
python log_analyzer.py <path_to_log_file>
```
*Example:*
```bash
python log_analyzer.py test_logs.log
```

### 2. Launch the Interactive Web Dashboard
Add the `-d` or `--dashboard` flag to start a local web server and automatically open the interactive dashboard in your default browser:
```bash
python log_analyzer.py test_logs.log --dashboard
```
*Note: The server runs on port `8000`. If `8000` is occupied, it will automatically probe up to `8050` to find an open port, preventing execution failures.*

### 3. CLI Command Options
- `-d, --dashboard`: Start a local HTTP server to launch the visual dashboard page.
- `--port <number>`: Force a specific port for the dashboard server (default: `8000`).
- `--format <json|cli>`: Output format for the console. Specify `--format json` to pipe structured metrics data directly into other command line tools (like `jq` or database dumpers).

---

## Test Data Generator

Since the evaluation dataset is private, we include a mock log stream generator in `scripts/generate_logs.py` to create dirty test log files of arbitrary size and corruption rates.

### Generate a test log file
Run the generator using:
```bash
python scripts/generate_logs.py -o test_logs.log -n 10000 -a 0.08
```
### Generator Options
- `-o, --output`: Output path for the mock log file (default: `test_logs.log`).
- `-n, --lines`: Number of log entries to generate (default: `10000`).
- `-a, --anomaly-rate`: Fractional rate (0.0 to 1.0) of entries that should deviate from standard shape (default: `0.08` or 8%).

---

## Log Anomalies Handled Correctly
This analyzer gracefully categorizes and processes the following variations:
- **Timestamp Formats**: ISO 8601, slash-delimited `YYYY/MM/DD`, month names `DD-Mmm-YYYY`, Unix epoch seconds, compact forms `YYYYMMDD-HHMMSS`.
- **Latency Units**: Milliseconds (`ms`), seconds (`s` - automatically multiplied by 1000 to normalize), and unitless values (normalized as ms).
- **Missing Status Codes**: Omitted status codes or represented as `-` are captured as `Missing` (or `None`) without parsing failure.
- **Extra Fields**: Additional parameters like User Agents and Referrers appended at the end of logs are parsed correctly.
- **Format Mixtures**: Standard text-delimited logs mixed with raw JSON-serialized records are parsed on a line-by-line basis.
- **Gross Malformations**: Truncated partial writes, blank lines, and multi-line Java/Python stack traces are aggregated as skipped anomalies instead of crashing the process.
