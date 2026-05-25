import argparse
import random
import os
import json
from datetime import datetime, timedelta

# List of typical paths
PATHS = [
    "/api/users", "/api/users/12", "/api/users/45", "/api/login",
    "/api/logout", "/api/products", "/api/products/search",
    "/api/checkout", "/api/cart", "/index.html", "/static/css/main.css",
    "/static/js/bundle.js", "/api/v2/items", "/api/health", "/api/metrics"
]

IP_ADDRESSES = [
    "192.168.1.42", "10.0.0.7", "172.16.254.1", "8.8.8.8", "127.0.0.1",
    "85.24.120.9", "203.0.113.195", "198.51.100.12", "192.0.2.1", "10.0.0.15"
]

METHODS = ["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD"]

STATUS_CODES = [200, 200, 200, 200, 201, 204, 301, 302, 400, 401, 403, 404, 500, 502, 503]

USER_AGENTS = [
    '"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"',
    '"Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 Safari/605.1.15"',
    '"Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"',
    '"curl/7.81.0"',
    '"Go-http-client/1.1"'
]

REFERRERS = [
    '"https://google.com"',
    '"https://github.com/trending"',
    '"https://news.ycombinator.com"',
    '"-"',
    '"https://stackoverflow.com/questions"'
]

STACK_TRACES = [
    "java.lang.NullPointerException: Cannot invoke \"String.length()\" because \"str\" is null\n\tat com.example.service.UserService.getUserDetails(UserService.java:45)\n\tat com.example.controller.UserController.getUser(UserController.java:23)",
    "Traceback (most recent call last):\n  File \"app.py\", line 12, in index\n    return db.query(\"SELECT * FROM users\")\n  File \"db.py\", line 45, in query\n    raise ConnectionError(\"Database offline\")\nConnectionError: Database offline",
    "TypeError: Cannot read properties of undefined (reading 'map')\n    at UserController.getUsers (/app/dist/controllers/user.js:14:32)\n    at Layer.handle [as handle_request] (/app/node_modules/express/lib/router/layer.js:95:5)"
]

def generate_random_timestamp(base_time, offset_seconds):
    dt = base_time + timedelta(seconds=offset_seconds)
    # 90% default format, 10% variations
    choice = random.random()
    if choice < 0.85:
        # Standard: 2024-03-15T14:23:01Z
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ"), "standard"
    elif choice < 0.90:
        # Slash format: 2024/03/15 14:23:01
        return dt.strftime("%Y/%m/%d %H:%M:%S"), "slash"
    elif choice < 0.95:
        # Month name format: 15-Mar-2024 14:23:01
        return dt.strftime("%d-%b-%Y %H:%M:%S"), "month_name"
    else:
        # Unix epoch
        return str(int(dt.timestamp())), "epoch"

def generate_duration():
    base_ms = random.choice([
        random.randint(5, 50),     # Fast requests (50%)
        random.randint(50, 200),   # Medium requests (30%)
        random.randint(200, 1000), # Slow requests (15%)
        random.randint(1000, 5000) # Extremely slow requests (5%)
    ])
    choice = random.random()
    if choice < 0.80:
        # Standard: 142ms
        return f"{base_ms}ms", "ms"
    elif choice < 0.90:
        # Seconds: 0.142s
        return f"{base_ms / 1000.0:.3f}s", "s"
    else:
        # Unitless: 142
        return f"{base_ms}", "unitless"

def main():
    parser = argparse.ArgumentParser(description="Generate representative server logs for testing.")
    parser.add_argument("-o", "--output", default="test_logs.log", help="Output file path")
    parser.add_argument("-n", "--lines", type=int, default=10000, help="Number of lines to generate")
    parser.add_argument("-a", "--anomaly-rate", type=float, default=0.08, help="Fraction of lines that are anomalies (0.0 to 1.0)")
    args = parser.parse_args()

    print(f"Generating {args.lines} lines of log data to '{args.output}'...")
    print(f"Target anomaly rate: {args.anomaly_rate * 100:.1f}%")

    base_time = datetime(2024, 3, 15, 12, 0, 0)
    
    with open(args.output, "w", encoding="utf-8") as f:
        for idx in range(args.lines):
            offset = idx * random.randint(1, 5) # average ~3s request interval
            
            # Decide if this line is standard or anomalous
            is_anomaly = random.random() < args.anomaly_rate
            
            if not is_anomaly:
                # Write standard line
                ts, _ = generate_random_timestamp(base_time, offset)
                ip = random.choice(IP_ADDRESSES)
                method = random.choice(METHODS)
                path = random.choice(PATHS)
                status = random.choice(STATUS_CODES)
                duration, _ = generate_duration()
                f.write(f"{ts} {ip} {method} {path} {status} {duration}\n")
            else:
                # Decide what type of anomaly
                anomaly_type = random.choice([
                    "missing_status", 
                    "extra_fields", 
                    "json_format", 
                    "blank_line", 
                    "stack_trace", 
                    "partial_write",
                    "extreme_timestamp_variation",
                    "extreme_duration_variation"
                ])
                
                if anomaly_type == "missing_status":
                    ts, _ = generate_random_timestamp(base_time, offset)
                    ip = random.choice(IP_ADDRESSES)
                    method = random.choice(METHODS)
                    path = random.choice(PATHS)
                    status_repr = random.choice(["-", ""])
                    duration, _ = generate_duration()
                    if status_repr:
                        f.write(f"{ts} {ip} {method} {path} {status_repr} {duration}\n")
                    else:
                        # status completely omitted
                        f.write(f"{ts} {ip} {method} {path} {duration}\n")
                        
                elif anomaly_type == "extra_fields":
                    ts, _ = generate_random_timestamp(base_time, offset)
                    ip = random.choice(IP_ADDRESSES)
                    method = random.choice(METHODS)
                    path = random.choice(PATHS)
                    status = random.choice(STATUS_CODES)
                    duration, _ = generate_duration()
                    ua = random.choice(USER_AGENTS)
                    ref = random.choice(REFERRERS)
                    # Mix of extra fields format
                    f.write(f"{ts} {ip} {method} {path} {status} {duration} {ref} {ua}\n")
                    
                elif anomaly_type == "json_format":
                    ts, _ = generate_random_timestamp(base_time, offset)
                    ip = random.choice(IP_ADDRESSES)
                    method = random.choice(METHODS)
                    path = random.choice(PATHS)
                    status = random.choice(STATUS_CODES)
                    duration_val = random.randint(1, 2000)
                    
                    # Sometimes structure JSON slightly differently
                    if random.random() < 0.5:
                        record = {
                            "timestamp": ts,
                            "ip_addr": ip,
                            "http_method": method,
                            "url_path": path,
                            "http_status": status,
                            "response_time_ms": duration_val
                        }
                    else:
                        record = {
                            "time": ts,
                            "ip": ip,
                            "method": method,
                            "path": path,
                            "status": status,
                            "duration": f"{duration_val}ms"
                        }
                    f.write(json.dumps(record) + "\n")
                    
                elif anomaly_type == "blank_line":
                    f.write("\n")
                    
                elif anomaly_type == "stack_trace":
                    trace = random.choice(STACK_TRACES)
                    # Multi-line stack trace
                    f.write(trace + "\n")
                    
                elif anomaly_type == "partial_write":
                    # Random truncated line
                    ts, _ = generate_random_timestamp(base_time, offset)
                    ip = random.choice(IP_ADDRESSES)
                    f.write(f"{ts} {ip} GET /api/users (connection broken mid-write...)\n")
                    
                elif anomaly_type == "extreme_timestamp_variation":
                    # E.g. unix timestamp or strange string
                    ts_repr = random.choice(["20240315-142301", "15/03/24 14:23:01", "InvalidDateString"])
                    ip = random.choice(IP_ADDRESSES)
                    method = random.choice(METHODS)
                    path = random.choice(PATHS)
                    status = random.choice(STATUS_CODES)
                    duration, _ = generate_duration()
                    f.write(f"{ts_repr} {ip} {method} {path} {status} {duration}\n")
                    
                elif anomaly_type == "extreme_duration_variation":
                    ts, _ = generate_random_timestamp(base_time, offset)
                    ip = random.choice(IP_ADDRESSES)
                    method = random.choice(METHODS)
                    path = random.choice(PATHS)
                    status = random.choice(STATUS_CODES)
                    duration_repr = random.choice(["-10ms", "infinite", "slow", "0.00002hours"])
                    f.write(f"{ts} {ip} {method} {path} {status} {duration_repr}\n")
                    
    print(f"Successfully generated {args.lines} lines.")

if __name__ == "__main__":
    main()
