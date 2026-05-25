from http.server import BaseHTTPRequestHandler
import json
import re
import time
import collections
from datetime import datetime, timezone

def parse_duration(dur_str):
    if not dur_str:
        return None
    dur_str = dur_str.strip().lower()
    try:
        if dur_str.endswith("ms"):
            return float(dur_str[:-2])
        elif dur_str.endswith("s"):
            return float(dur_str[:-1]) * 1000.0
        else:
            return float(dur_str)
    except ValueError:
        return None

def parse_timestamp(ts_str):
    ts_str = ts_str.strip()
    if re.match(r'^\d{10}(\.\d+)?$', ts_str):
        try:
            return datetime.fromtimestamp(float(ts_str), tz=timezone.utc), "unix_epoch"
        except Exception:
            pass
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(ts_str, fmt).replace(tzinfo=timezone.utc), "iso8601"
        except ValueError:
            pass
    try:
        return datetime.strptime(ts_str, "%Y/%m/%d %H:%M:%S").replace(tzinfo=timezone.utc), "slash"
    except ValueError:
        pass
    try:
        return datetime.strptime(ts_str, "%d-%b-%Y %H:%M:%S").replace(tzinfo=timezone.utc), "month_name"
    except ValueError:
        pass
    for fmt in ("%d/%m/%y %H:%M:%S", "%d/%m/%Y %H:%M:%S"):
        try:
            return datetime.strptime(ts_str, fmt).replace(tzinfo=timezone.utc), "slash_alt"
        except ValueError:
            pass
    try:
        return datetime.strptime(ts_str, "%Y%m%d-%H%M%S").replace(tzinfo=timezone.utc), "compact"
    except ValueError:
        pass
    return None, None

def parse_json_line(line):
    try:
        data = json.loads(line)
    except json.JSONDecodeError:
        return None, "JSON syntax error"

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

    ip = "unknown"
    for k in ("ip", "ip_addr", "client_ip", "host", "remote_addr"):
        if k in data:
            ip = str(data[k])
            break

    method = None
    path = None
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
    line_clean = line.strip()
    if not line_clean:
        return None, "Empty line"

    timestamp_regexes = [
        r'^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d{2}:?\d{2})?)',
        r'^(\d{4}/\d{2}/\d{2}\s+\d{2}:\d{2}:\d{2})',
        r'^(\d{1,2}-[A-Za-z]{3}-\d{4}\s+\d{2}:\d{2}:\d{2})',
        r'^(\d{8}-\d{6})',
        r'^(\d{1,2}/\d{1,2}/\d{2,4}\s+\d{2}:\d{2}:\d{2})',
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
        if line.startswith(("\tat ", "Traceback ", "  File ", "Exception ", "\t")) or "Exception" in line or "Error" in line:
            return None, "Stack trace segment"
        return None, "Unknown log shape (timestamp missing)"

    dt, ts_fmt = parse_timestamp(ts_str)
    if not dt:
        return None, f"Unparseable timestamp value: '{ts_str}'"

    toks = remainder.split()
    if len(toks) < 3:
        return None, f"Truncated record (IP, Method, or Path missing). Remainder: '{remainder}'"

    ip = toks[0]
    method = toks[1].upper()
    path = toks[2]

    if not re.match(r'^[A-Z]{3,10}$', method):
        return None, f"Invalid HTTP Method name: '{method}'"

    status = None
    duration = None
    has_extra = len(toks) > 5

    if len(toks) >= 4:
        t3 = toks[3]
        is_t3_status = re.match(r'^\d{3}$', t3) or t3 == "-"
        is_t3_duration = t3.lower().endswith(("ms", "s")) or "." in t3 or (not is_t3_status and re.match(r'^\d+$', t3))

        if is_t3_duration:
            status = None
            duration = parse_duration(t3)
        elif is_t3_status:
            status = int(t3) if t3 != "-" else None
            if len(toks) >= 5:
                t4 = toks[4]
                duration = parse_duration(t4)
        else:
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

def analyze_log_lines(lines_list):
    summary = {
        "total_lines": 0,
        "successful_lines": 0,
        "malformed_lines_count": 0,
        "blank_lines_count": 0,
        "stack_traces_count": 0
    }

    method_counter = collections.Counter()
    status_class_counter = collections.Counter()
    status_counter = collections.Counter()
    path_counter = collections.Counter()
    ip_counter = collections.Counter()
    
    all_durations = []
    path_latencies = collections.defaultdict(list)
    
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
    parsed_logs_sample = []
    
    current_stack_trace = []
    start_time = time.time()
    
    for line in lines_list:
        summary["total_lines"] += 1
        line_str = line.strip()
        
        if not line_str:
            summary["blank_lines_count"] += 1
            if current_stack_trace:
                summary["stack_traces_count"] += 1
                if len(stack_trace_samples) < 5:
                    stack_trace_samples.append("\n".join(current_stack_trace))
                current_stack_trace = []
            continue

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
                    summary["stack_traces_count"] += 1
                    if len(stack_trace_samples) < 5:
                        stack_trace_samples.append("\n".join(current_stack_trace))
                    current_stack_trace = []
                    
                summary["malformed_lines_count"] += 1
                if len(malformed_samples) < 20:
                    malformed_samples.append({"raw": line_str, "reason": err})
        else:
            if current_stack_trace:
                summary["stack_traces_count"] += 1
                if len(stack_trace_samples) < 5:
                    stack_trace_samples.append("\n".join(current_stack_trace))
                current_stack_trace = []
                
            summary["successful_lines"] += 1
            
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
                
            raw_duration_str = ""
            if record["format"] == "standard":
                toks = record["raw"].split()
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

    if current_stack_trace:
        summary["stack_traces_count"] += 1
        if len(stack_trace_samples) < 5:
            stack_trace_samples.append("\n".join(current_stack_trace))

    elapsed = time.time() - start_time
    summary["elapsed_time_seconds"] = elapsed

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
    slow_endpoints.sort(key=lambda x: x["avg"], reverse=True)

    return {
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

class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        content_length = int(self.headers.get('Content-Length', 0))
        post_data = self.rfile.read(content_length)
        
        try:
            lines = post_data.decode('utf-8', errors='ignore').splitlines()
            results = analyze_log_lines(lines)
            
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(json.dumps(results).encode("utf-8"))
        except Exception as e:
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            err_res = {"error": str(e)}
            self.wfile.write(json.dumps(err_res).encode("utf-8"))

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
