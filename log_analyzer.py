#!/usr/bin/env python3
import sys
import os
import re
import json
import time
import ctypes
import collections
from datetime import datetime, timezone
import http.server
import socketserver
import webbrowser
import threading

# ANSI Escape Colors for Premium CLI output
CLR_RESET = "\033[0m"
CLR_BOLD = "\033[1m"
CLR_RED = "\033[31m"
CLR_GREEN = "\033[32m"
CLR_YELLOW = "\033[33m"
CLR_BLUE = "\033[34m"
CLR_MAGENTA = "\033[35m"
CLR_CYAN = "\033[36m"
CLR_WHITE = "\033[37m"

def init_ansi():
    """Enable virtual terminal processing in Windows Command Prompt/PowerShell to support colors."""
    if os.name == 'nt':
        try:
            kernel32 = ctypes.windll.kernel32
            hStdout = kernel32.GetStdHandle(-11) # STD_OUTPUT_HANDLE
            mode = ctypes.c_ulong()
            if kernel32.GetConsoleMode(hStdout, ctypes.byref(mode)):
                kernel32.SetConsoleMode(hStdout, mode.value | 0x0004) # ENABLE_VIRTUAL_TERMINAL_PROCESSING
        except Exception:
            # Fallback silently if ctypes calls fail (e.g. in some environments)
            pass

# ==============================================================================
# PARSING ENGINE
# ==============================================================================

def parse_duration(dur_str):
    """Standardize duration representations to float milliseconds."""
    if not dur_str:
        return None
    dur_str = dur_str.strip().lower()
    try:
        if dur_str.endswith("ms"):
            return float(dur_str[:-2])
        elif dur_str.endswith("s"):
            return float(dur_str[:-1]) * 1000.0
        else:
            # Unitless values are assumed to be in milliseconds
            return float(dur_str)
    except ValueError:
        return None

def parse_timestamp(ts_str):
    """Parse various timestamp strings and standardize to timezone-aware UTC datetime."""
    ts_str = ts_str.strip()
    
    # 1. Unix Epoch Format (10 digits, optional decimal point)
    if re.match(r'^\d{10}(\.\d+)?$', ts_str):
        try:
            return datetime.fromtimestamp(float(ts_str), tz=timezone.utc), "unix_epoch"
        except Exception:
            pass

    # 2. ISO 8601 Formats (e.g., 2024-03-15T14:23:01Z, 2024-03-15T14:23:01)
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(ts_str, fmt).replace(tzinfo=timezone.utc), "iso8601"
        except ValueError:
            pass

    # 3. Slash Format (e.g., 2024/03/15 14:23:01)
    try:
        return datetime.strptime(ts_str, "%Y/%m/%d %H:%M:%S").replace(tzinfo=timezone.utc), "slash"
    except ValueError:
        pass

    # 4. Month Name Format (e.g., 15-Mar-2024 14:23:01)
    try:
        return datetime.strptime(ts_str, "%d-%b-%Y %H:%M:%S").replace(tzinfo=timezone.utc), "month_name"
    except ValueError:
        pass

    # 5. Alternative Slashes (e.g., 15/03/24 14:23:01 or 15/03/2024 14:23:01)
    for fmt in ("%d/%m/%y %H:%M:%S", "%d/%m/%Y %H:%M:%S"):
        try:
            return datetime.strptime(ts_str, fmt).replace(tzinfo=timezone.utc), "slash_alt"
        except ValueError:
            pass

    # 6. Compact Alternative (e.g., 20240315-142301)
    try:
        return datetime.strptime(ts_str, "%Y%m%d-%H%M%S").replace(tzinfo=timezone.utc), "compact"
    except ValueError:
        pass

    return None, None

def parse_json_line(line):
    """Attempt to parse a line as a JSON record and extract fields."""
    try:
        data = json.loads(line)
    except json.JSONDecodeError:
        return None, "JSON syntax error"

    # Extract Timestamp
    ts_val = None
    for k in ("timestamp", "time", "time_local", "datetime", "created_at"):
        if k in data:
            ts_val = str(data[k])
            break
    if not ts_val:
        return None, "JSON missing timestamp"
    dt, ts_fmt = parse_timestamp(ts_val)
    if not dt:
        return None, f"JSON invalid timestamp: {ts_val}"

    # Extract IP
    ip = "unknown"
    for k in ("ip", "ip_addr", "client_ip", "host", "remote_addr"):
        if k in data:
            ip = str(data[k])
            break

    # Extract HTTP Method & Path
    method = None
    path = None
    
    # Try finding composite request string e.g. "GET /api/users HTTP/1.1"
    request_str = None
    for k in ("request", "request_uri", "url", "path", "url_path"):
        if k in data:
            request_str = str(data[k])
            if k in ("path", "url_path"):
                path = request_str
            break

    if request_str and not path:
        parts = request_str.split()
        if len(parts) >= 2:
            method = parts[0]
            path = parts[1]
        else:
            path = request_str

    if not method:
        for k in ("method", "http_method", "request_method"):
            if k in data:
                method = str(data[k])
                break

    if not path:
        return None, "JSON missing URL path"
    
    if not method:
        method = "GET"

    # Extract Status Code
    status = None
    for k in ("status", "http_status", "status_code", "code"):
        if k in data:
            val = data[k]
            if val != "-" and val is not None:
                try:
                    status = int(val)
                except ValueError:
                    status = None
            break

    # Extract Duration
    duration = None
    for k in ("duration", "duration_ms", "response_time_ms", "response_time", "latency", "time_taken"):
        if k in data:
            duration = parse_duration(str(data[k]))
            break

    record = {
        "timestamp": dt.isoformat() + "Z" if not dt.isoformat().endswith("Z") else dt.isoformat(),
        "ts_format": "json_timestamp",
        "ip": ip,
        "method": method.upper(),
        "path": path,
        "status": status,
        "duration": duration,
        "format": "json",
        "raw": line.strip()
    }
    return record, None

def parse_standard_line(line):
    """Parse traditional space-delimited log formats, accounting for anomalies."""
    line_clean = line.strip()
    if not line_clean:
        return None, "Empty line"

    # Regex patterns for timestamp extraction at start of line
    timestamp_regexes = [
        # ISO 8601: 2024-03-15T14:23:01Z or 2024-03-15T14:23:01
        r'^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d{2}:?\d{2})?)',
        # Slash syntax: 2024/03/15 14:23:01
        r'^(\d{4}/\d{2}/\d{2}\s+\d{2}:\d{2}:\d{2})',
        # Month name syntax: 15-Mar-2024 14:23:01
        r'^(\d{1,2}-[A-Za-z]{3}-\d{4}\s+\d{2}:\d{2}:\d{2})',
        # Compact syntax: 20240315-142301
        r'^(\d{8}-\d{6})',
        # Alt slash syntax: 15/03/24 14:23:01
        r'^(\d{1,2}/\d{1,2}/\d{2,4}\s+\d{2}:\d{2}:\d{2})',
        # Unix timestamp epoch
        r'^(\d{10}(?:\.\d+)?)'
    ]

    ts_str = None
    remainder = None
    for pattern in timestamp_regexes:
        m = re.match(pattern, line_clean)
        if m:
            ts_str = m.group(1)
            remainder = line_clean[m.end():].strip()
            break

    if not ts_str:
        # Detect multiline traces as a pattern of malformation
        if line.startswith(("\tat ", "Traceback ", "  File ", "Exception ", "\t")) or "Exception" in line or "Error" in line:
            return None, "Stack trace segment"
        return None, "Unknown log shape (timestamp missing)"

    dt, ts_fmt = parse_timestamp(ts_str)
    if not dt:
        return None, f"Unparseable timestamp value: '{ts_str}'"

    # Core log values (IP, Method, Path, Status, Duration)
    # Using whitespace split but extracting the first few tokens safely
    toks = remainder.split()
    if len(toks) < 3:
        return None, f"Truncated record (IP, Method, or Path missing). Remainder: '{remainder}'"

    ip = toks[0]
    method = toks[1].upper()
    path = toks[2]

    # Validate HTTP Method representation
    if not re.match(r'^[A-Z]{3,10}$', method):
        return None, f"Invalid HTTP Method name: '{method}'"

    status = None
    duration = None
    has_extra = len(toks) > 5

    # Identify status and duration positions
    if len(toks) >= 4:
        t3 = toks[3]
        
        # Check if t3 looks like a status code (3-digit or '-')
        is_t3_status = re.match(r'^\d{3}$', t3) or t3 == "-"
        
        # Check if t3 is clearly a duration (has units or floating dot)
        is_t3_duration = t3.lower().endswith(("ms", "s")) or "." in t3 or (not is_t3_status and re.match(r'^\d+$', t3))

        if is_t3_duration:
            # Status omitted, t3 is duration
            status = None
            duration = parse_duration(t3)
        elif is_t3_status:
            status = int(t3) if t3 != "-" else None
            if len(toks) >= 5:
                t4 = toks[4]
                duration = parse_duration(t4)
        else:
            # Fallback if t3 is some other text (partial write)
            status = None
            duration = None

    record = {
        "timestamp": dt.isoformat() + "Z" if not dt.isoformat().endswith("Z") else dt.isoformat(),
        "ts_format": ts_fmt,
        "ip": ip,
        "method": method,
        "path": path,
        "status": status,
        "duration": duration,
        "format": "standard",
        "has_extra": has_extra,
        "raw": line_clean
    }
    return record, None

# ==============================================================================
# LOG ANALYSIS ENGINE
# ==============================================================================

def analyze_log_file(filepath):
    """Stream-process the log file line by line and aggregate metrics."""
    summary = {
        "total_lines": 0,
        "successful_lines": 0,
        "malformed_lines_count": 0,
        "blank_lines_count": 0,
        "stack_traces_count": 0
    }

    # Aggregate metric structures
    method_counter = collections.Counter()
    status_class_counter = collections.Counter()
    status_counter = collections.Counter()
    path_counter = collections.Counter()
    ip_counter = collections.Counter()
    
    # Latency lists
    all_durations = []
    path_latencies = collections.defaultdict(list)
    
    # Anomaly counters
    anomaly_counts = {
        "json_format": 0,
        "timestamp_slash": 0,
        "timestamp_month_name": 0,
        "timestamp_epoch": 0,
        "timestamp_slash_alt": 0,
        "timestamp_compact": 0,
        "duration_seconds": 0,
        "duration_unitless": 0,
        "missing_status": 0,
        "extra_fields": 0,
        "invalid_duration_value": 0
    }

    malformed_samples = []
    stack_trace_samples = []
    parsed_logs_sample = [] # Capped sample of records to render in the UI
    
    current_stack_trace = []
    
    start_time = time.time()
    
    with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            summary["total_lines"] += 1
            line_str = line.strip()
            
            # Check for blank lines
            if not line_str:
                summary["blank_lines_count"] += 1
                if current_stack_trace:
                    # Flush accumulated stack trace
                    summary["stack_traces_count"] += 1
                    if len(stack_trace_samples) < 5:
                        stack_trace_samples.append("\n".join(current_stack_trace))
                    current_stack_trace = []
                continue

            # Determine parsing pathway (JSON vs Standard)
            record = None
            err = None
            is_json = line_str.startswith("{") and line_str.endswith("}")
            
            if is_json:
                record, err = parse_json_line(line_str)
            else:
                record, err = parse_standard_line(line)
                
            if err:
                if err == "Stack trace segment":
                    current_stack_trace.append(line_str)
                else:
                    if current_stack_trace:
                        # Flush accumulated stack trace
                        summary["stack_traces_count"] += 1
                        if len(stack_trace_samples) < 5:
                            stack_trace_samples.append("\n".join(current_stack_trace))
                        current_stack_trace = []
                        
                    summary["malformed_lines_count"] += 1
                    if len(malformed_samples) < 20:
                        malformed_samples.append({"raw": line_str, "reason": err})
            else:
                if current_stack_trace:
                    # Flush accumulated stack trace
                    summary["stack_traces_count"] += 1
                    if len(stack_trace_samples) < 5:
                        stack_trace_samples.append("\n".join(current_stack_trace))
                    current_stack_trace = []
                    
                summary["successful_lines"] += 1
                
                # Check for formatting anomalies
                is_anomalous = False
                
                if record["format"] == "json":
                    anomaly_counts["json_format"] += 1
                    is_anomalous = True
                    
                if record["ts_format"] == "slash":
                    anomaly_counts["timestamp_slash"] += 1
                    is_anomalous = True
                elif record["ts_format"] == "month_name":
                    anomaly_counts["timestamp_month_name"] += 1
                    is_anomalous = True
                elif record["ts_format"] == "unix_epoch":
                    anomaly_counts["timestamp_epoch"] += 1
                    is_anomalous = True
                elif record["ts_format"] == "slash_alt":
                    anomaly_counts["timestamp_slash_alt"] += 1
                    is_anomalous = True
                elif record["ts_format"] == "compact":
                    anomaly_counts["timestamp_compact"] += 1
                    is_anomalous = True
                    
                # Inspect duration representations
                raw_duration_str = ""
                # Parse raw string tokens to verify duration formatting anomalies
                if record["format"] == "standard":
                    toks = record["raw"].split()
                    # Find token matching duration representation
                    for tok in toks[3:]:
                        if tok.lower().endswith(("ms", "s")) or re.match(r'^\d+(\.\d+)?$', tok):
                            raw_duration_str = tok.lower()
                            break
                
                if raw_duration_str:
                    if raw_duration_str.endswith("s") and not raw_duration_str.endswith("ms"):
                        anomaly_counts["duration_seconds"] += 1
                        is_anomalous = True
                    elif re.match(r'^\d+(\.\d+)?$', raw_duration_str):
                        anomaly_counts["duration_unitless"] += 1
                        is_anomalous = True

                if record["status"] is None:
                    anomaly_counts["missing_status"] += 1
                    is_anomalous = True
                    
                if record.get("has_extra"):
                    anomaly_counts["extra_fields"] += 1
                    is_anomalous = True

                if record["duration"] is None and (record["raw"] if "raw" in record else ""):
                    anomaly_counts["invalid_duration_value"] += 1
                    is_anomalous = True

                # Record statistics
                method_counter[record["method"]] += 1
                path_counter[record["path"]] += 1
                ip_counter[record["ip"]] += 1
                
                status = record["status"]
                if status is not None:
                    status_counter[str(status)] += 1
                    status_class = f"{str(status)[0]}xx"
                    status_class_counter[status_class] += 1
                else:
                    status_counter["Missing"] += 1
                    status_class_counter["Missing"] += 1
                    
                duration = record["duration"]
                if duration is not None:
                    all_durations.append(duration)
                    path_latencies[record["path"]].append(duration)
                    
                # Append to parsed logs sample for the web visualizer (capping to prevent memory/HTML issues)
                if len(parsed_logs_sample) < 5000:
                    parsed_logs_sample.append({
                        "timestamp": record["timestamp"],
                        "ip": record["ip"],
                        "method": record["method"],
                        "path": record["path"],
                        "status": "Missing" if status is None else status,
                        "duration": "None" if duration is None else round(duration, 2),
                        "is_anomaly": is_anomalous,
                        "format": record["format"]
                    })

    # Flush final stack trace block if file ends
    if current_stack_trace:
        summary["stack_traces_count"] += 1
        if len(stack_trace_samples) < 5:
            stack_trace_samples.append("\n".join(current_stack_trace))

    elapsed = time.time() - start_time
    summary["elapsed_time_seconds"] = elapsed

    # Latency percentiles
    avg_latency = 0.0
    p50_latency = 0.0
    p90_latency = 0.0
    p99_latency = 0.0
    if all_durations:
        avg_latency = sum(all_durations) / len(all_durations)
        sorted_durs = sorted(all_durations)
        n = len(sorted_durs)
        p50_latency = sorted_durs[int(n * 0.50)]
        p90_latency = sorted_durs[int(n * 0.90)]
        p99_latency = sorted_durs[int(n * 0.99)]

    # Slow endpoints calculation
    slow_endpoints = []
    for path, latencies in path_latencies.items():
        avg_path = sum(latencies) / len(latencies)
        max_path = max(latencies)
        slow_endpoints.append({
            "path": path,
            "count": len(latencies),
            "avg": avg_path,
            "max": max_path
        })
    # Sort slow endpoints by avg latency descending
    slow_endpoints.sort(key=lambda x: x["avg"], reverse=True)

    analysis_results = {
        "summary": summary,
        "traffic": {
            "methods": dict(method_counter),
            "status_classes": dict(status_class_counter),
            "status_codes": dict(status_counter),
            "top_paths": path_counter.most_common(10),
            "top_ips": ip_counter.most_common(10)
        },
        "performance": {
            "avg_latency": avg_latency,
            "p50_latency": p50_latency,
            "p90_latency": p90_latency,
            "p99_latency": p99_latency,
            "slow_endpoints": slow_endpoints[:10]
        },
        "anomalies": {
            "counts": anomaly_counts
        },
        "samples": {
            "malformed": malformed_samples,
            "stack_traces": stack_trace_samples
        },
        "parsed_logs": parsed_logs_sample
    }

    return analysis_results

# ==============================================================================
# CLI FORMATTING
# ==============================================================================

def print_cli_report(results, filepath):
    """Outputs a beautiful, colored terminal dashboard of the analysis results."""
    summary = results["summary"]
    traffic = results["traffic"]
    perf = results["performance"]
    anomalies = results["anomalies"]["counts"]
    
    file_size_mb = os.path.getsize(filepath) / (1024 * 1024)
    
    print(f"\n{CLR_BOLD}{CLR_CYAN}{'='*80}")
    print(f" LOG ANALYSIS REPORT: {os.path.basename(filepath)}")
    print(f"{'='*80}{CLR_RESET}")
    
    # 1. Summary Card
    print(f"\n{CLR_BOLD}{CLR_WHITE}=== System Info & Volume ==={CLR_RESET}")
    print(f"File Path:          {filepath}")
    print(f"File Size:          {file_size_mb:.2f} MB")
    print(f"Total Lines:        {summary['total_lines']:,}")
    success_rate = (summary['successful_lines'] / summary['total_lines'] * 100) if summary['total_lines'] > 0 else 0
    print(f"Successful Lines:   {CLR_GREEN}{summary['successful_lines']:,} ({success_rate:.2f}%){CLR_RESET}")
    
    mal_rate = (summary['malformed_lines_count'] / summary['total_lines'] * 100) if summary['total_lines'] > 0 else 0
    mal_color = CLR_RED if summary['malformed_lines_count'] > 0 else CLR_GREEN
    print(f"Malformed Lines:    {mal_color}{summary['malformed_lines_count']:,} ({mal_rate:.2f}%){CLR_RESET}")
    
    blank_rate = (summary['blank_lines_count'] / summary['total_lines'] * 100) if summary['total_lines'] > 0 else 0
    print(f"Blank Lines:        {summary['blank_lines_count']:,} ({blank_rate:.2f}%)")
    
    trace_color = CLR_YELLOW if summary['stack_traces_count'] > 0 else CLR_GREEN
    print(f"Stack Traces:       {trace_color}{summary['stack_traces_count']:,} blocks{CLR_RESET}")
    print(f"Analysis Time:      {summary['elapsed_time_seconds']:.3f} seconds")

    # 2. Performance Card
    print(f"\n{CLR_BOLD}{CLR_WHITE}=== Latency Summary (ms) ==={CLR_RESET}")
    print(f"Average Latency:    {perf['avg_latency']:.2f} ms")
    print(f"p50 (Median):       {perf['p50_latency']:.2f} ms")
    print(f"p90 Latency:        {perf['p90_latency']:.2f} ms")
    print(f"p99 Latency:        {perf['p99_latency']:.2f} ms")

    # 3. Status Classes
    print(f"\n{CLR_BOLD}{CLR_WHITE}=== Status Code Distribution ==={CLR_RESET}")
    for s_class, cnt in traffic["status_classes"].items():
        color = CLR_GREEN if s_class.startswith("2") else (CLR_YELLOW if s_class.startswith("3") else CLR_RED)
        pct = (cnt / summary['successful_lines'] * 100) if summary['successful_lines'] > 0 else 0
        print(f"  {color}{s_class}: {cnt:,} ({pct:.2f}%){CLR_RESET}")

    # 4. Slow Endpoints Table
    print(f"\n{CLR_BOLD}{CLR_WHITE}=== Top 5 Slowest Endpoints (by Avg Latency) ==={CLR_RESET}")
    if perf["slow_endpoints"]:
        col_widths = [35, 10, 15, 15]
        sep = "+" + "+".join(["-" * (w + 2) for w in col_widths]) + "+"
        print(sep)
        print(f"| {'Endpoint'.ljust(col_widths[0])} | {'Calls'.rjust(col_widths[1])} | {'Avg Latency'.rjust(col_widths[2])} | {'Max Latency'.rjust(col_widths[3])} |")
        print(sep)
        for endp in perf["slow_endpoints"][:5]:
            path_trunc = endp['path'] if len(endp['path']) <= col_widths[0] else endp['path'][:col_widths[0]-3] + "..."
            avg_str = f"{endp['avg']:.2f} ms"
            max_str = f"{endp['max']:.2f} ms"
            print(f"| {path_trunc.ljust(col_widths[0])} | {str(endp['count']).rjust(col_widths[1])} | {avg_str.rjust(col_widths[2])} | {max_str.rjust(col_widths[3])} |")
        print(sep)
    else:
        print("  No latency data recorded.")

    # 5. Anomalies Summary
    total_anoms = sum(anomalies.values())
    anom_color = CLR_YELLOW if total_anoms > 0 else CLR_GREEN
    print(f"\n{CLR_BOLD}{CLR_WHITE}=== Formatting Drift & Anomalies ({anom_color}{total_anoms:,}{CLR_WHITE} detected) ==={CLR_RESET}")
    print(f"  JSON line logs:              {anomalies['json_format']:,}")
    print(f"  Slash timestamps (YYYY/MM):  {anomalies['timestamp_slash']:,}")
    print(f"  Month-name timestamps:       {anomalies['timestamp_month_name']:,}")
    print(f"  Unix Epoch timestamps:       {anomalies['timestamp_epoch']:,}")
    print(f"  Duration in seconds (e.g. s):{anomalies['duration_seconds']:,}")
    print(f"  Unitless response times:     {anomalies['duration_unitless']:,}")
    print(f"  Status code missing/'-':     {anomalies['missing_status']:,}")
    print(f"  Appended extra fields:       {anomalies['extra_fields']:,}")

    # 6. Malformed Line Samples
    if results["samples"]["malformed"]:
        print(f"\n{CLR_BOLD}{CLR_RED}=== Malformed Lines Samples (Skipped) ==={CLR_RESET}")
        for idx, sample in enumerate(results["samples"]["malformed"][:3]):
            raw_trunc = sample['raw'] if len(sample['raw']) <= 60 else sample['raw'][:57] + "..."
            print(f"  {idx+1}. {CLR_RED}[{sample['reason']}]{CLR_RESET} Line: '{raw_trunc}'")
            
    # 7. Stack Trace Samples
    if results["samples"]["stack_traces"]:
        print(f"\n{CLR_BOLD}{CLR_YELLOW}=== Multi-line Stack Trace Sample ==={CLR_RESET}")
        sample = results["samples"]["stack_traces"][0]
        # Print first 5 lines of stack trace
        lines = sample.splitlines()
        for l in lines[:5]:
            print(f"  {CLR_YELLOW}{l}{CLR_RESET}")
        if len(lines) > 5:
            print(f"  {CLR_YELLOW}  ... ({len(lines)-5} more lines of trace){CLR_RESET}")
            
    print(f"\n{CLR_BOLD}{CLR_CYAN}{'='*80}{CLR_RESET}")

# ==============================================================================
# WEB SERVER FOR INTERACTIVE DASHBOARD
# ==============================================================================

class DashboardHandler(http.server.BaseHTTPRequestHandler):
    """Custom HTTP handler serving dashboard files and JSON metrics api."""
    stats_data = None
    dashboard_html_path = None

    def log_message(self, format, *args):
        # Silence console log spam for web asset serving
        pass

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            try:
                with open(self.dashboard_html_path, "r", encoding="utf-8") as f:
                    html_content = f.read()
                self.wfile.write(html_content.encode("utf-8"))
            except Exception as e:
                err_msg = f"<html><body><h1>Dashboard Template Error</h1><pre>{str(e)}</pre></body></html>"
                self.wfile.write(err_msg.encode("utf-8"))
        elif self.path == "/api/data":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(json.dumps(self.stats_data).encode("utf-8"))
        else:
            self.send_response(404)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"404 Not Found")

def start_server(stats, html_path, port=8000):
    """Start HTTP Server and launch dashboard in browser."""
    DashboardHandler.stats_data = stats
    DashboardHandler.dashboard_html_path = html_path
    
    while port < 8050:
        try:
            socketserver.TCPServer.allow_reuse_address = True
            with socketserver.TCPServer(("", port), DashboardHandler) as httpd:
                print(f"\n{CLR_GREEN}{CLR_BOLD} Dashboard Server started at http://localhost:{port}/{CLR_RESET}")
                print(f"Press Ctrl+C to stop the server.")
                
                # Auto-open browser
                def trigger_browser():
                    time.sleep(0.6)
                    webbrowser.open(f"http://localhost:{port}")
                threading.Thread(target=trigger_browser, daemon=True).start()
                
                httpd.serve_forever()
                break
        except OSError:
            # Try next port if occupied
            port += 1

# ==============================================================================
# MAIN ENTRYPOINT
# ==============================================================================

def main():
    init_ansi()
    
    # Simple manual argument parsing to bypass external dependency installations
    args = sys.argv[1:]
    
    if not args or "--help" in args or "-h" in args:
        print(f"Usage: python log_analyzer.py <path_to_log_file> [options]")
        print(f"Options:")
        print(f"  -d, --dashboard      Start local HTTP server to launch visual dashboard")
        print(f"  --port <number>      Specify dashboard HTTP port (default: 8000)")
        print(f"  --format <json|cli>  Output format for the stdout (default: cli)")
        return

    filepath = args[0]
    if not os.path.exists(filepath):
        print(f"{CLR_RED}Error: File '{filepath}' does not exist.{CLR_RESET}")
        sys.exit(1)

    # Determine command options
    launch_dashboard = False
    port = 8000
    out_format = "cli"
    
    idx = 1
    while idx < len(args):
        arg = args[idx]
        if arg in ("-d", "--dashboard"):
            launch_dashboard = True
        elif arg == "--port" and idx + 1 < len(args):
            try:
                port = int(args[idx+1])
                idx += 1
            except ValueError:
                pass
        elif arg == "--format" and idx + 1 < len(args):
            out_format = args[idx+1].lower()
            idx += 1
        idx += 1

    try:
        # Perform Log Analysis
        results = analyze_log_file(filepath)
    except Exception as e:
        print(f"{CLR_RED}Fatal Error during log analysis: {str(e)}{CLR_RESET}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

    # Output requested stdout format
    if out_format == "json":
        # Print JSON representation of results
        print(json.dumps(results, indent=2))
    else:
        # Print beautiful CLI layout
        print_cli_report(results, filepath)

    # Trigger local dashboard server if requested
    if launch_dashboard:
        script_dir = os.path.dirname(os.path.abspath(__file__))
        html_path = os.path.join(script_dir, "dashboard.html")
        if not os.path.exists(html_path):
            print(f"{CLR_RED}Warning: 'dashboard.html' not found in script directory. Cannot launch web dashboard.{CLR_RESET}")
            sys.exit(1)
        start_server(results, html_path, port)

if __name__ == "__main__":
    main()
