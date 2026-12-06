"""Run Spin in three search modes and retain actual results."""
import argparse
import csv
import platform
import re
import shlex
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from check_graph import EXPECTED, MODES

ROOT = Path(__file__).resolve().parent
LOGS = ROOT / "logs"
NAMES = ("s1_no_error", "s2_pending", "s3_matching_id", "l1_response",
         "l2_recurrence")
FLAGS = ("allow_stall", "allow_bad_reply", "allow_unsolicited")
SPIN_VARIANTS = {"POR": [], "noPOR": ["-DNOREDUCE"], "bitstate": ["-DBITSTATE"]}
FIELDS = ("tool", "options", "mode", "property", "result", "expected",
          "wall_ms", "peak_rss_mib", "trace", "log")


def execute(command, cwd, log, measure=False):
    command = [str(x) for x in command]
    actual = command
    if measure and Path("/usr/bin/time").exists():
        if sys.platform == "darwin":
            actual = ["/usr/bin/time", "-l"] + command
        elif sys.platform.startswith("linux"):
            actual = ["/usr/bin/time", "-f", "HW05_RSS_KIB=%M"] + command
    start = time.perf_counter()
    try:
        proc = subprocess.run(actual, cwd=cwd, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, errors="replace",
                              timeout=120)
        output, status = proc.stdout, proc.returncode
    except (OSError, subprocess.TimeoutExpired) as exc:
        output, status = str(exc), -1
    elapsed = (time.perf_counter() - start) * 1000
    rss = None
    if measure:
        linux = re.search(r"HW05_RSS_KIB=(\d+)", output)
        mac = re.search(r"(\d+)\s+maximum resident set size", output)
        if linux:
            rss = int(linux.group(1)) / 1024
        elif mac:
            rss = int(mac.group(1)) / (1024 * 1024)
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("$ " + shlex.join(actual) + "\n" + output +
                   f"\n[exit={status}; wall_ms={elapsed:.3f}; peak_rss_mib={rss}]\n")
    return status, output, elapsed, rss


def row(tool, options, mode, name, actual, expected, log, elapsed=None, rss=None, trace=""):
    expected = str(expected).lower()
    print(f"{tool:5} {options:8} {mode:6} {name:19} {actual:5} (expected {expected})")
    return dict(tool=tool, options=options, mode=mode, property=name,
                result=actual, expected=expected,
                wall_ms="" if elapsed is None else f"{elapsed:.3f}",
                peak_rss_mib="" if rss is None else f"{rss:.3f}",
                trace=trace, log=str(log.relative_to(LOGS)))


def run_spin(spin, cc, rows):
    template = (ROOT / "model.pml").read_text()
    names = tuple(re.findall(r"^ltl\s+(\w+)\s*\{", template, re.MULTILINE))
    if names != NAMES:
        raise RuntimeError("Unexpected Promela specification names")
    for mode, flags in MODES.items():
        model = template
        for flag, enabled in zip(FLAGS, flags):
            model = model.replace(f"#define {flag.upper()} 0", f"#define {flag.upper()} {int(enabled)}")
        (LOGS / "models" / f"{mode}.pml").write_text(model)
        with tempfile.TemporaryDirectory(prefix="hw05_spin_") as tmp:
            work = Path(tmp)
            path = work / "model.pml"
            path.write_text(model)
            base = LOGS / "spin" / mode
            gen_log = base / "generate.txt"
            gen_status, _, _, _ = execute([spin, "-a", path.name], work, gen_log)
            for variant, definitions in SPIN_VARIANTS.items():
                dest = base / variant
                compile_log = dest / "compile.txt"
                pan = work / "pan"
                compile_status = -1
                if gen_status == 0:
                    compile_status, _, _, _ = execute(
                        [cc, "-O2", *definitions, "-o", pan, "pan.c"], work, compile_log)
                for name, expected in zip(names, EXPECTED[mode]):
                    if gen_status != 0 or compile_status != 0:
                        rows.append(row("Spin", variant, mode, name, "ERROR", expected,
                                        gen_log if gen_status != 0 else compile_log))
                        continue
                    for old in work.glob("*.trail"):
                        old.unlink()
                    log = dest / f"{name}.txt"
                    status, out, elapsed, rss = execute(
                        [pan, "-a", "-N", name, "-c1", "-m10000", "-w20"], work, log, True)
                    match = re.search(r"\berrors:\s*(\d+)", out)
                    # A zero-error run that hit a depth/resource limit is not a proof.
                    incomplete = re.search(r"max search depth too small|out of memory|VECTORSZ is too small|search not completed", out, re.I)
                    actual = "ERROR"
                    if status == 0 and match:
                        if int(match.group(1)) > 0:
                            actual = "false"
                        elif not incomplete:
                            actual = "true"
                    trace = ""
                    if actual == "false":
                        trails = sorted(work.glob("*.trail"))
                        if trails:
                            saved = dest / f"{name}.trail"
                            shutil.copyfile(trails[0], saved)
                            replay = dest / f"{name}_trace.txt"
                            replay_status, _, _, _ = execute(
                                [spin, "-t", "-p", "-g", "-k", trails[0].name, path.name], work, replay)
                            trace = str(replay.relative_to(LOGS)) if replay_status == 0 else str(saved.relative_to(LOGS))
                    rows.append(row("Spin", variant, mode, name, actual, expected, log, elapsed, rss, trace))


def write_report(rows):
    with (LOGS / "summary.csv").open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    report = ["# Результаты Spin", "", "Платформа: `" + platform.platform() + "`.", "",
              "Время — медиана пяти запусков pan, без генерации и компиляции; память — максимальный peak RSS (MiB).",
              "В bitstate отсутствие найденной ошибки не является доказательством истинности.", "",
              "| Модель | Режим | Совпало с графом | Медиана, мс | Peak RSS, MiB | Трассы |",
              "|---|---|---:|---:|---:|---:|"]
    for mode in MODES:
        for variant in SPIN_VARIANTS:
            group = [r for r in rows if r["mode"] == mode and r["options"] == variant]
            matches = sum(r["result"] == r["expected"] for r in group)
            complete = len(group) == 5 and all(r["result"] in ("true", "false") for r in group)
            times = [float(r["wall_ms"]) for r in group if r["wall_ms"]]
            memory = [float(r["peak_rss_mib"]) for r in group if r["peak_rss_mib"]]
            t = f"{statistics.median(times):.3f}" if complete and len(times) == 5 else "—"
            m = f"{max(memory):.3f}" if complete and len(memory) == 5 else "—"
            traces = sum(bool(r["trace"]) for r in group)
            report.append(f"| {mode} | {variant} | {matches}/5 | {t} | {m} | {traces} |")
    total = sum(r["result"] == r["expected"] for r in rows)
    report += ["", f"Совпадений: {total}/45.", "",
               "На малой однопроцессной модели накладные расходы запуска могут доминировать над поиском; POR не обязан ускорять проверку. Число состояний pan включает автомат свойства и служебное управление.", "",
               "Подробности: [summary.csv](summary.csv), [spin/](spin/), [environment.txt](environment.txt)."]
    (LOGS / "RESULTS.md").write_text("\n".join(report) + "\n")


def main():
    parser = argparse.ArgumentParser(description="Check HW05 using Spin only")
    parser.add_argument("--spin", default="spin")
    parser.add_argument("--cc", default="cc")
    args = parser.parse_args()
    spin, cc = (shutil.which(x) for x in (args.spin, args.cc))
    if not spin or not cc:
        parser.error("Spin and a C compiler must be available in PATH")
    LOGS.mkdir(exist_ok=True)
    for name in ("models", "spin"):
        directory = LOGS / name
        if directory.exists():
            shutil.rmtree(directory)
        directory.mkdir()
    for name in ("summary.csv", "RESULTS.md", "environment.txt", "Spin_version.txt", "C_compiler_version.txt"):
        (LOGS / name).unlink(missing_ok=True)
    graph = subprocess.check_output([sys.executable, str(ROOT / "check_graph.py")], text=True)
    (LOGS / "graph.txt").write_text(graph)
    env = [platform.platform(), f"Python {platform.python_version()}"]
    for name, executable, flags in [("Spin", spin, ["-V"]), ("C compiler", cc, ["--version"])]:
        _, out, _, _ = execute([executable, *flags], ROOT, LOGS / (name.replace(" ", "_") + "_version.txt"))
        env.append(f"{name}: {out.strip()}")
    (LOGS / "environment.txt").write_text("\n".join(env) + "\n")
    rows = []
    run_spin(spin, cc, rows)
    write_report(rows)
    print("See logs/RESULTS.md and logs/summary.csv")
    return int(len(rows) != 45 or any(r["result"] != r["expected"] for r in rows))


if __name__ == "__main__":
    sys.exit(main())
