"""Start the AI Delivery Estimator.

    python run_estimator.py            only this machine:        http://127.0.0.1:8100
    python run_estimator.py --share    colleagues on the network: http://<this-machine>:8100
    python run_estimator.py --port 9000

HOST and PORT environment variables also work.
"""
import argparse
import os
import socket

import uvicorn

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Start the AI Delivery Estimator.")
    ap.add_argument("--share", action="store_true", help="accept connections from other machines on the network")
    ap.add_argument("--port", type=int, default=int(os.getenv("PORT", "8100")))
    args = ap.parse_args()
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    os.environ.pop("ESTIMATOR_OPEN_SIGNIN", None)   # password-free sign-in is for automated test runs only, never for the served application
    host = "0.0.0.0" if args.share else os.getenv("HOST", "127.0.0.1")
    print(f"\n  AI Delivery Estimator\n  On this machine:   http://127.0.0.1:{args.port}")
    if host == "0.0.0.0":
        name = socket.gethostname()
        try:
            ip = socket.gethostbyname(name)
        except OSError:
            ip = "<this machine's IP address>"
        print(f"  For colleagues:    http://{name}:{args.port}   or   http://{ip}:{args.port}")
    else:
        print("  Only this machine can open it. Start with --share to let colleagues in.")
    print("  Stop with Ctrl+C.\n")
    uvicorn.run("estimator.api:app", host=host, port=args.port)
