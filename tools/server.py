"""Start or stop the local project-owned agent process."""
import argparse
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / ".run"
PID = RUN / "agent.pid"
PORT = os.getenv("NIMBUS_AGENT_PORT","58002")


def owned():
    if not PID.exists():
        return None
    pid = int(PID.read_text())
    command = subprocess.run(["ps","-p",str(pid),"-o","command="],capture_output=True,text=True).stdout
    return pid if "uvicorn agent_api:app" in command and str(ROOT) in command else None


def stop():
    pid = owned()
    if pid:
        os.kill(pid, signal.SIGTERM)
        for _ in range(120):
            if owned() is None: break
            time.sleep(.25)
        else: raise RuntimeError("Agent is still serving requests")
    PID.unlink(missing_ok=True)


def start():
    if owned(): return
    RUN.mkdir(exist_ok=True)
    env = dict(os.environ, NIMBUS_CONFIG=os.getenv("CONFIG","baseline"))
    with (RUN/"agent.log").open("a") as log:
        proc=subprocess.Popen([sys.executable,"-m","uvicorn","agent_api:app","--app-dir",str(ROOT),
                               "--host","127.0.0.1","--port",PORT],cwd=ROOT,
                              stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True,env=env)
    PID.write_text(str(proc.pid))
    for _ in range(100):
        if proc.poll() is not None: raise RuntimeError("Agent exited; see .run/agent.log")
        try:
            with urlopen(f"http://127.0.0.1:{PORT}/health",timeout=1):
                return
        except OSError:
            time.sleep(.2)
    raise RuntimeError("Agent startup timed out; see .run/agent.log")


if __name__=="__main__":
    action=sys.argv[1]
    if action in ("stop","restart"): stop()
    if action in ("start","restart"): start()
