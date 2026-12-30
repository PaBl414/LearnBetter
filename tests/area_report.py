"""Local/CI report for a completed area. Contains only task names, statuses and durations."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import re
import subprocess
import shutil
import sys
from time import monotonic
from uuid import uuid4

def execute(name,command):
    start=monotonic()
    reason=None; skipped=0; total=None; measurements=None
    try:
        process=subprocess.run(command,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                               text=True,encoding="utf-8",errors="replace")
        output=process.stdout
        print(output, end="", flush=True)
        code=process.returncode
        match=re.search(r"Ran (\d+) tests?",output)
        if match:total=int(match.group(1))
        match=re.search(r"OK \(skipped=(\d+)\)",output)
        if match:skipped=int(match.group(1))
        if code==0 and (metric:=re.search(r"^[VWXY]_METRICS (\{.*\})$",output,re.MULTILINE)):
            measurements=json.loads(metric.group(1))
        status="passed" if code==0 else "failed"
        if name.startswith("browser-") and code==2:
            status="environment-blocked";reason="Browser executable or driver unavailable"
        elif name.startswith("browser-firefox") and (("Browsing context has been discarded" in output and "choose_window" in output) or ("Timed out waiting for the browser" in output and "in driver" in output)):
            status="environment-blocked";reason="Firefox failed during driver initialization or window selection"
        elif code==0 and total is not None and total==skipped:
            status="platform-skipped";reason="All tests skipped"
        elif code!=0:reason="Nonzero exit code; see command output"
    except FileNotFoundError:
        code=None;status="environment-blocked";reason="Command not found"
    return {"id":name,"status":status,"exit_code":code,"seconds":round(monotonic()-start,2),
            "total":total,"skipped":skipped,"reason":reason} | ({"measurements":measurements} if measurements else {})

def main():
    if hasattr(sys.stdout,"reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser",action="store_true")
    parser.add_argument("--chromium-executable",type=Path)
    parser.add_argument("--firefox-executable",type=Path)
    parser.add_argument("--area",choices=("S","T","U","V","W","X","Y"),default="S")
    parser.add_argument("--output",type=Path,default=Path("build/qa/report.json"))
    args=parser.parse_args()
    python=sys.executable
    npm=shutil.which("npm.cmd" if sys.platform=="win32" else "npm") or "npm"
    checks=[("python-fast",[python,"-m","tests.fast_suite"]),
            ("documentation",[python,"-m","tests.check_doc_links"]),
            ("javascript",[npm,"--prefix","web","test"]),
            ("build",[npm,"--prefix","web","run","build"])]
    if args.area=="V":
        checks.append(("benchmark-v",[python,"-m","tests.area_v_benchmark","--baseline","c81b50e"]))
    if args.area=="X":
        checks.append(("benchmark-x",[python,"-m","tests.area_x_benchmark"]))
    if args.browser:
        checks += [("browser-chromium-smoke",[python,"-m","tests.stage_62_browser","chromium","--smoke"]),
                   ("browser-chromium",[python,"-m","tests.stage_62_browser","chromium"]),
                   ("browser-firefox",[python,"-m","tests.stage_62_browser","firefox"])]
    if args.browser and args.area=="U":
        checks.append(("browser-workshop",[python,"-m","tests.stage_62_browser","chromium","--workshop"]))
    if args.browser and args.area in ("V","W","X","Y"):
        checks.extend(("browser-"+engine+"-area-"+args.area.lower(),[python,"-m","tests.stage_62_browser",engine,"--area",args.area])
                      for engine in ("chromium","firefox"))
    if args.chromium_executable:
        for name, command in checks:
            if name.startswith("browser-chromium"):
                command.extend(("--executable", str(args.chromium_executable.resolve())))
    if args.firefox_executable:
        for name, command in checks:
            if name.startswith("browser-firefox"):
                command.extend(("--executable", str(args.firefox_executable.resolve())))
    results=[execute(name,command) for name,command in checks]
    results += [{"id":key,"status":"manual-pending"} for key in ("physical-touch","keyboard-200-percent","sound","cross-device-visual")]
    if args.area=="Y":
        results += [{"id":"physical-orientation-with-keyboard","status":"manual-pending"}]
    report={"area":args.area,"run_id":str(uuid4()),"system":platform.system(),"python":platform.python_version(),
            "at":datetime.now(timezone.utc).isoformat(),"results":results}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,indent=2),encoding="utf-8")
    args.output.with_suffix(".md").write_text(f"# Area {args.area} checks\n\n"+"\n".join(f"- {row['id']}: {row['status']}" for row in results)+"\n",encoding="utf-8")
    return int(any(row["status"]=="failed" for row in results))
if __name__=="__main__":raise SystemExit(main())
